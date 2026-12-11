from __future__ import annotations

"""行情导入、统计与读取服务。"""

from concurrent.futures import Future
import threading

from strategy_studio.core.cache import TTLCache
from strategy_studio.modules import is_module_enabled, is_worker_queue_enabled
from strategy_studio.domains.market_data.adapters.yahoo import search_symbols
from strategy_studio.persistence.session import open_session
from strategy_studio.persistence.repositories.market_data import (
    delete_market_data_for_symbol,
    get_ingestion_job_detail,
    get_market_data_chart_summary,
    get_market_data_overview,
    get_market_data_page_summary,
    get_market_data_stats,
    list_instrument_coverages,
    list_market_data_summary_coverages,
    list_market_data_symbols,
    list_market_tickers,
    list_recent_ingestion_jobs,
    list_provider_series,
    list_instruments,
    search_instruments,
    list_price_bars,
    list_sync_runs,
)
from strategy_studio.persistence.repositories.market_universe import (
    list_market_universe_counts,
)
from strategy_studio.domains.market_data.summary import (
    summarize_market_data_header,
    summarize_market_data_management_overview,
)
from strategy_studio.domains.market_data.job_lifecycle import reconcile_stale_market_data_runtime


# 子任务 3：行情首屏 / 数据管理页都会反复拉 ``/api/market-data/page-summary``，
# 内含 30 条 ingestion jobs、全部 coverage 行、市场全集合计。
# 缓存 15s 吸收高频轮询；写操作（删除 / 同步）完成后通过
# ``invalidate_market_data_page_summary_cache`` 主动失效。
_market_data_page_summary_cache = TTLCache(default_ttl_seconds=15.0)
_market_data_overview_cache = TTLCache(default_ttl_seconds=10.0)
_market_data_stats_cache = TTLCache(default_ttl_seconds=10.0)
_instrument_coverages_cache = TTLCache(default_ttl_seconds=15.0)
_instruments_cache = TTLCache(default_ttl_seconds=15.0, max_entries=1)
_instruments_cache_lock = threading.Lock()
_price_bars_cache = TTLCache(default_ttl_seconds=10.0, max_entries=2)
_price_bars_inflight: dict[str, Future[list[dict[str, object]]]] = {}
_price_bars_inflight_lock = threading.Lock()
_price_bars_cache_generation = 0
_market_tickers_cache = TTLCache(default_ttl_seconds=15.0)
_market_data_runtime_reconcile_cache = TTLCache(default_ttl_seconds=60.0)


def _reconcile_market_data_runtime_if_due() -> None:
    """对账 SQL 只需要低频执行，避免每次首屏缓存失效都同步跑一遍。"""

    if not is_worker_queue_enabled("market_data"):
        return
    if _market_data_runtime_reconcile_cache.get("market_data_runtime_reconciled") is not None:
        return
    reconcile_stale_market_data_runtime()
    _market_data_runtime_reconcile_cache.set("market_data_runtime_reconciled", True)


def fetch_market_data_stats() -> dict[str, object]:
    cached = _market_data_stats_cache.get("market_data_stats")
    if cached is not None:
        return cached  # type: ignore[return-value]
    with open_session() as session:
        result = get_market_data_stats(session)
    _market_data_stats_cache.set("market_data_stats", result)
    return result


def fetch_market_data_overview() -> dict[str, object]:
    cached = _market_data_overview_cache.get("market_data_overview")
    if cached is not None:
        return cached  # type: ignore[return-value]
    with open_session() as session:
        result = get_market_data_overview(session)
    _market_data_overview_cache.set("market_data_overview", result)
    return result


def fetch_market_data_page_summary() -> dict[str, object]:
    return _fetch_market_data_page_summary(include_coverages=True)


def fetch_dashboard_market_data_summary() -> dict[str, object]:
    """构造首页快照所需摘要，跳过响应不会返回的完整覆盖列表。"""

    return _fetch_market_data_page_summary(include_coverages=False)


def _fetch_market_data_page_summary(*, include_coverages: bool) -> dict[str, object]:
    cache_key = "market_data_page_summary" if include_coverages else "dashboard_market_data_summary"
    cache_key += f":{is_module_enabled('macro_data')}"
    cached = _market_data_page_summary_cache.get(cache_key)
    if cached is not None:
        return cached  # type: ignore[return-value]
    _reconcile_market_data_runtime_if_due()
    # 延迟导入避免 market_data <-> macro_data 循环（dashboard 反向依赖 market_data）
    macro_summary = fetch_optional_macro_chart_summary()
    with open_session() as session:
        summary = get_market_data_page_summary(session)
        summary_coverages = (
            list_instrument_coverages(session)
            if include_coverages
            else list_market_data_summary_coverages(session)
        )
        market_universe_counts = list_market_universe_counts(session)
        # 仅做状态 / 类型 / 市场分桶聚合，足够 200 条覆盖父任务 + 近 30 分钟子任务，
        # 避免缓存失效瞬间把整张 ingestion_jobs 全表加载到内存。
        all_ingestion_jobs = list_recent_ingestion_jobs(session, limit=200)
        payload = {
            **summary,
            "coverages": summary_coverages if include_coverages else [],
            "header_summary": summarize_market_data_header(
                overview=summary,
                provider_summaries=summary.get("provider_summaries") or [],
                ingestion_jobs=all_ingestion_jobs,
                coverages=summary_coverages,
                macro_summary=macro_summary,
            ),
            "management_overview": summarize_market_data_management_overview(
                coverages=summary_coverages,
                market_universe_counts=market_universe_counts,
                macro_summary=macro_summary,
            ),
        }
    _market_data_page_summary_cache.set(cache_key, payload)
    return payload


def invalidate_market_data_page_summary_cache() -> None:
    """行情数据写入后清除相关读缓存，并废弃进行中的 K 线加载。"""

    global _price_bars_cache_generation

    _market_data_page_summary_cache.invalidate()
    _market_data_overview_cache.invalidate()
    _market_data_stats_cache.invalidate()
    _instrument_coverages_cache.invalidate()
    with _instruments_cache_lock:
        _instruments_cache.invalidate()
    with _price_bars_inflight_lock:
        _price_bars_cache.invalidate()
        _price_bars_cache_generation += 1
        _price_bars_inflight.clear()
    _market_tickers_cache.invalidate()
    _market_data_runtime_reconcile_cache.invalidate()


def fetch_provider_series(
    provider_key: str | None = None,
    symbol: str | None = None,
    limit: int = 100,
) -> list[dict[str, object]]:
    with open_session() as session:
        return list_provider_series(session, provider_key=provider_key, symbol=symbol, limit=limit)


def fetch_symbol_diagnostics(symbol: str, limit: int = 20) -> dict[str, object]:
    with open_session() as session:
        from strategy_studio.persistence.repositories.market_data import get_symbol_diagnostics

        return get_symbol_diagnostics(session, symbol=symbol, limit=limit)


def fetch_ingestion_job_detail(job_id: int) -> dict[str, object] | None:
    with open_session() as session:
        return get_ingestion_job_detail(session, job_id)


def fetch_instrument_coverages() -> list[dict[str, object]]:
    cached = _instrument_coverages_cache.get("instrument_coverages")
    if cached is not None:
        return cached  # type: ignore[return-value]
    with open_session() as session:
        rows = list_instrument_coverages(session)
    _instrument_coverages_cache.set("instrument_coverages", rows)
    return rows


def fetch_instrument_search(*, query: str = "", limit: int = 8) -> list[dict[str, object]]:
    with open_session() as session:
        return search_instruments(session, query=query, limit=limit)


def fetch_instruments() -> list[dict[str, object]]:
    cache_key = "market_data_instruments"
    cached = _instruments_cache.get(cache_key)
    if cached is not None:
        return cached  # type: ignore[return-value]
    with _instruments_cache_lock:
        cached = _instruments_cache.get(cache_key)
        if cached is not None:
            return cached  # type: ignore[return-value]
        with open_session() as session:
            payload = list_instruments(session)
        _instruments_cache.set(cache_key, payload)
        return payload


def fetch_market_tickers(
    market: str,
    interval: str = "1d",
    lookback: int = 20,
    page: int = 1,
    page_size: int = 10,
) -> dict[str, object]:
    cache_key = f"{str(market or '').upper()}:{interval}:{int(lookback or 20)}:{int(page or 1)}:{int(page_size or 10)}"
    cached = _market_tickers_cache.get(cache_key)
    if cached is not None:
        return cached  # type: ignore[return-value]
    with open_session() as session:
        payload = list_market_tickers(
            session,
            market=market,
            interval=interval,
            lookback=lookback,
            page=page,
            page_size=page_size,
        )
    _market_tickers_cache.set(cache_key, payload)
    return payload


def fetch_sync_runs(limit: int = 50) -> list[dict[str, object]]:
    with open_session() as session:
        return list_sync_runs(session, limit=limit)


def fetch_market_data_chart_summary(symbol: str) -> dict[str, object] | None:
    with open_session() as session:
        return get_market_data_chart_summary(session, symbol)


def fetch_price_bars(
    symbol: str,
    interval: str,
    start: str | None = None,
    end: str | None = None,
    limit: int = 2000,
) -> list[dict[str, object]]:
    cache_key = repr((symbol, interval, start, end, limit))
    with _price_bars_inflight_lock:
        cached = _price_bars_cache.get(cache_key)
        if cached is not None:
            return cached  # type: ignore[return-value]
        future = _price_bars_inflight.get(cache_key)
        if future is None:
            future = Future()
            _price_bars_inflight[cache_key] = future
            generation = _price_bars_cache_generation
            is_loader = True
        else:
            generation = _price_bars_cache_generation
            is_loader = False

    if not is_loader:
        return future.result()

    try:
        with open_session() as session:
            payload = list_price_bars(session, symbol=symbol, interval=interval, start=start, end=end, limit=limit)
        with _price_bars_inflight_lock:
            if generation == _price_bars_cache_generation:
                _price_bars_cache.set(cache_key, payload)
        future.set_result(payload)
        return payload
    except BaseException as exc:
        future.set_exception(exc)
        raise
    finally:
        with _price_bars_inflight_lock:
            if _price_bars_inflight.get(cache_key) is future:
                _price_bars_inflight.pop(cache_key, None)


def fetch_yahoo_symbol_lookup(query: str, limit: int = 8) -> list[dict[str, object]]:
    """把 yahoo 搜索结果直接透传给前端，不写库。

    设计意图：让用户在「数据」页可以一边输入一边看到候选清单，确认是新合约
    也能立刻在页面上提示「将创建一个新标的」，再决定是否提交同步任务。
    """
    return search_symbols(query=query, max_results=limit)


def delete_symbol_market_data(symbol: str) -> dict[str, object]:
    with open_session() as session:
        result = delete_market_data_for_symbol(session, symbol)
        session.commit()
    if bool(result.get("deleted")):
        # 子任务 3：行情数据有变更时主动失效首屏 / 概览 / 覆盖缓存。
        invalidate_market_data_page_summary_cache()
    return result


def delete_market_data_symbols(
    symbols: list[str],
    *,
    delete_all: bool = False,
) -> dict[str, object]:
    """批量删除合约数据；可按指定列表删除，也可一键清空全部已入库合约。"""

    with open_session() as session:
        normalized_symbols = []
        seen_symbols: set[str] = set()
        for symbol in symbols:
            current_symbol = str(symbol or "").strip().upper()
            if current_symbol and current_symbol not in seen_symbols:
                normalized_symbols.append(current_symbol)
            seen_symbols.add(current_symbol)
        target_symbols = list_market_data_symbols(session) if delete_all else normalized_symbols

        results: list[dict[str, object]] = []
        deleted_count = 0
        series_deleted = 0
        bars_deleted = 0
        coverage_deleted = 0
        aliases_deleted = 0
        instrument_deleted_count = 0

        for symbol in target_symbols:
            result = delete_market_data_for_symbol(session, symbol)
            results.append(result)
            if bool(result.get("deleted")):
                deleted_count += 1
                series_deleted += int(result.get("series_deleted") or 0)
                bars_deleted += int(result.get("bars_deleted") or 0)
                coverage_deleted += int(result.get("coverage_deleted") or 0)
                aliases_deleted += int(result.get("aliases_deleted") or 0)
                instrument_deleted_count += 1 if bool(result.get("instrument_deleted")) else 0

        if deleted_count > 0:
            session.commit()

        status = "deleted" if results and all(bool(item.get("deleted")) for item in results) else "partial"
        if not results:
            status = "empty"
        response = {
            "requested_count": len(target_symbols),
            "deleted_count": deleted_count,
            "series_deleted": series_deleted,
            "bars_deleted": bars_deleted,
            "coverage_deleted": coverage_deleted,
            "aliases_deleted": aliases_deleted,
            "instrument_deleted_count": instrument_deleted_count,
            "delete_all": delete_all,
            "status": status,
            "results": results,
        }
    if deleted_count > 0:
        # 子任务 3：批量删除后失效首屏 / 概览 / 覆盖缓存。
        invalidate_market_data_page_summary_cache()
    return response


def fetch_optional_macro_chart_summary() -> dict[str, object]:
    if not is_module_enabled("macro_data"):
        return {"series_count": 0, "ready_count": 0, "items": []}

    from strategy_studio.domains.macro_data.service import fetch_macro_chart_summary

    return fetch_macro_chart_summary()
