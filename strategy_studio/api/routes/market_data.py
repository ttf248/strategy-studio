"""市场行情 / 指标 / 信号 / 同步 / 标的池 路由。

子任务 0 从原 ``app.py`` 拆分而来；只搬路由装饰器，业务函数原样留在
``domains/*``。新增端点请走 ``@router.get`` / ``@router.post``，并在
``app.py`` 的 ``create_app`` 里 ``include_router``。
"""

from __future__ import annotations

from datetime import date
import json
import logging
import threading

from fastapi import APIRouter, HTTPException, Query
from pydantic import TypeAdapter
from starlette.responses import JSONResponse, Response, StreamingResponse
from starlette.types import Receive, Scope, Send

from strategy_studio.api._http_errors import raise_http_from_exception
from strategy_studio.api._response_cache import serialize_cached_response_bytes
from strategy_studio.api.deps import principal_key_or_default
from strategy_studio.api.schemas import (
    DcaComparisonRequestModel,
    DcaDetailsRequestModel,
    DcaRollingContextModel,
    DcaRollingRunModel,
    DcaScenarioContextModel,
    DcaScenarioRequestModel,
    DcaScenarioDetailsModel,
    DerivativeRecalculateModel,
    IndicatorBatchRequestModel,
    IndicatorRecalculateModel,
    MacroDataBatchPointsModel,
    MacroDataBatchSyncModel,
    MacroDataSyncModel,
    MarketDataBulkDeleteModel,
    MarketDataInstrumentBulkDeleteModel,
    MarketUniverseRefreshRequestModel,
    SignalBatchRequestModel,
    SymbolPoolCreateModel,
    SymbolPoolMemberCreateModel,
    SymbolPoolMemberUpdateModel,
    SymbolPoolUpdateModel,
    SyncRequestModel,
)
from strategy_studio.core.cache import TTLCache
from strategy_studio.application.use_cases import macro_data as macro_data_use_cases
from strategy_studio.application.use_cases import market_data as market_data_use_cases
from strategy_studio.application.use_cases import symbols as symbols_use_cases
from strategy_studio.application.use_cases.smart_dca import get_dca_comparison, get_dca_details, get_dca_mode_comparison
from strategy_studio.application.use_cases.dca_rolling import get_dca_rolling_context, stream_dca_rolling
from strategy_studio.application.use_cases.dca_scenarios import get_dca_scenario_context, get_dca_scenarios, stream_dca_scenarios
from strategy_studio.application.use_cases.period_comparison import get_period_comparison
from strategy_studio.domains.dca.engine import DcaSettings
from strategy_studio.domains.indicators.service import (
    fetch_indicator_batch,
    fetch_indicator_catalog,
    fetch_indicator_points,
    recalculate_indicators_for_symbol,
)
from strategy_studio.domains.market_data.service import (
    delete_market_data_symbols,
    delete_symbol_market_data,
    fetch_ingestion_job_detail,
    fetch_market_data_chart_summary,
    fetch_market_data_overview,
    fetch_market_tickers,
    fetch_price_bars,
    fetch_provider_series,
    fetch_symbol_diagnostics,
    fetch_sync_runs,
    fetch_yahoo_symbol_lookup,
)
from strategy_studio.domains.signals.recent_events import fetch_recent_signal_events
from strategy_studio.domains.signals.service import fetch_signal_batch
from strategy_studio.domains.signals.query_cache import list_signal_definitions
from strategy_studio.domains.market_data.derivatives import enqueue_derivative_recalculation


router = APIRouter(tags=["market-data"])
_BARS_RESPONSE_ADAPTER = TypeAdapter(list[dict[str, object]])
_BARS_RESPONSE_BYTES_CACHE = TTLCache(default_ttl_seconds=10.0, max_entries=2)
_BARS_RESPONSE_BYTES_LOCK = threading.Lock()
_INSTRUMENTS_RESPONSE_ADAPTER = TypeAdapter(list[dict[str, object]])
_COVERAGES_RESPONSE_ADAPTER = TypeAdapter(list[dict[str, object]])
_PAGE_SUMMARY_RESPONSE_ADAPTER = TypeAdapter(dict[str, object])
_INSTRUMENTS_RESPONSE_BYTES_CACHE = TTLCache(default_ttl_seconds=15.0, max_entries=1)
_INSTRUMENTS_RESPONSE_BYTES_LOCK = threading.Lock()
_COVERAGES_RESPONSE_BYTES_CACHE = TTLCache(default_ttl_seconds=15.0, max_entries=1)
_COVERAGES_RESPONSE_BYTES_LOCK = threading.Lock()
_PAGE_SUMMARY_RESPONSE_BYTES_CACHE = TTLCache(default_ttl_seconds=15.0, max_entries=1)
_PAGE_SUMMARY_RESPONSE_BYTES_LOCK = threading.Lock()


def _serialize_bars_response(
    payload: list[dict[str, object]],
    *,
    symbol: str,
    interval: str,
    start: str | None,
    end: str | None,
    limit: int,
) -> bytes:
    return serialize_cached_response_bytes(
        payload,
        cache=_BARS_RESPONSE_BYTES_CACHE,
        lock=_BARS_RESPONSE_BYTES_LOCK,
        adapter=_BARS_RESPONSE_ADAPTER,
        cache_key=repr((symbol, interval, start, end, limit)),
    )


def _serialize_coverages_response(payload: list[dict[str, object]]) -> bytes:
    return serialize_cached_response_bytes(
        payload,
        cache=_COVERAGES_RESPONSE_BYTES_CACHE,
        lock=_COVERAGES_RESPONSE_BYTES_LOCK,
        adapter=_COVERAGES_RESPONSE_ADAPTER,
        cache_key="market_data_coverages",
    )


def _serialize_instruments_response(payload: list[dict[str, object]]) -> bytes:
    return serialize_cached_response_bytes(
        payload,
        cache=_INSTRUMENTS_RESPONSE_BYTES_CACHE,
        lock=_INSTRUMENTS_RESPONSE_BYTES_LOCK,
        adapter=_INSTRUMENTS_RESPONSE_ADAPTER,
        cache_key="market_data_instruments",
    )


def _serialize_page_summary_response(payload: dict[str, object]) -> bytes:
    return serialize_cached_response_bytes(
        payload,
        cache=_PAGE_SUMMARY_RESPONSE_BYTES_CACHE,
        lock=_PAGE_SUMMARY_RESPONSE_BYTES_LOCK,
        adapter=_PAGE_SUMMARY_RESPONSE_ADAPTER,
        cache_key="market_data_page_summary",
    )


@router.post("/api/market-data/dca-rolling-context")
def post_dca_rolling_context(request: DcaRollingContextModel) -> dict[str, object]:
    try:
        return get_dca_rolling_context(**request.model_dump())
    except ValueError as exc:
        raise_http_from_exception(exc)


@router.post("/api/market-data/dca-rolling")
def post_dca_rolling(request: DcaRollingRunModel) -> StreamingResponse:
    try:
        events = stream_dca_rolling(**request.model_dump())
    except ValueError as exc:
        raise_http_from_exception(exc)

    def chunks():
        try:
            for event in events:
                yield json.dumps(event, ensure_ascii=False, allow_nan=False) + "\n"
        except ValueError as exc:
            yield json.dumps({"type": "error", "message": str(exc)}, ensure_ascii=False) + "\n"
        except Exception:
            logging.exception("定投滚动研究失败")
            yield json.dumps({"type": "error", "message": "研究计算失败，请重试或检查服务日志。"}, ensure_ascii=False) + "\n"
        finally:
            events.close()

    class RollingResponse(StreamingResponse):
        async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
            try:
                await super().__call__(scope, receive, send)
            finally:
                events.close()

    return RollingResponse(chunks(), media_type="application/x-ndjson",
        headers={"Cache-Control": "no-store, no-transform", "X-Accel-Buffering": "no"})


@router.get("/api/market-data/period-comparison")
def get_visible_period_comparison(
    start_date: date, end_date: date, symbol: str = Query(min_length=1),
    benchmark_symbol: str = Query(default="510300.SS", min_length=1),
) -> dict[str, object]:
    try:
        return get_period_comparison(symbol=symbol, benchmark_symbol=benchmark_symbol, start_date=start_date, end_date=end_date)
    except ValueError as exc:
        raise_http_from_exception(exc)


@router.post("/api/market-data/dca-comparison")
def post_dca_comparison(request: DcaComparisonRequestModel) -> dict[str, object]:
    try:
        settings = DcaSettings(**request.model_dump(exclude={"symbol", "include_curves"}))
        return get_dca_comparison(symbol=request.symbol, settings=settings, include_curves=request.include_curves)
    except ValueError as exc:
        raise_http_from_exception(exc)


@router.post("/api/market-data/dca-mode-comparison")
def post_dca_mode_comparison(request: DcaComparisonRequestModel) -> dict[str, object]:
    try:
        settings = DcaSettings(**{**request.model_dump(exclude={"symbol", "include_curves"}), "investment_mode": "amount"})
        return get_dca_mode_comparison(symbol=request.symbol, settings=settings)
    except ValueError as exc:
        raise_http_from_exception(exc)


@router.post("/api/market-data/dca-details")
def post_dca_details(request: DcaDetailsRequestModel) -> dict[str, object]:
    try:
        settings = DcaSettings(**request.model_dump(exclude={"symbol", "strategy", "include_curves"}))
        return get_dca_details(symbol=request.symbol, settings=settings, strategy=request.strategy)
    except ValueError as exc:
        raise_http_from_exception(exc)


@router.post("/api/market-data/dca-scenario-context")
def post_dca_scenario_context(request: DcaScenarioContextModel) -> dict[str, object]:
    try:
        return get_dca_scenario_context(**request.model_dump())
    except ValueError as exc:
        raise_http_from_exception(exc)


@router.post("/api/market-data/dca-scenarios")
def post_dca_scenarios(request: DcaScenarioRequestModel) -> StreamingResponse:
    try:
        events = stream_dca_scenarios(**request.model_dump())
    except ValueError as exc:
        raise_http_from_exception(exc)

    def chunks():
        try:
            for event in events:
                yield json.dumps(event, ensure_ascii=False, allow_nan=False) + "\n"
        except ValueError as exc:
            yield json.dumps({"type": "error", "message": str(exc)}, ensure_ascii=False) + "\n"
        except Exception:
            logging.getLogger(__name__).exception("情景模拟流计算失败")
            yield json.dumps({"type": "error", "message": "情景计算失败，请重试或检查后台日志。"}, ensure_ascii=False) + "\n"
        finally:
            events.close()

    class ScenarioResponse(StreamingResponse):
        async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
            try:
                await super().__call__(scope, receive, send)
            finally:
                # 断开连接时框架不保证关闭同步迭代器，主动释放已计算路径占用的内存。
                events.close()

    return ScenarioResponse(chunks(), media_type="application/x-ndjson",
        headers={"Cache-Control": "no-store, no-transform", "X-Accel-Buffering": "no"})


@router.post("/api/market-data/dca-scenario-details")
def post_dca_scenario_details(request: DcaScenarioDetailsModel) -> dict[str, object]:
    try:
        return get_dca_scenarios(**request.model_dump())
    except ValueError as exc:
        raise_http_from_exception(exc)


@router.get("/api/market-data/instruments", response_model=list[dict[str, object]])
def get_instruments() -> Response:
    payload = market_data_use_cases.list_instruments()
    return Response(
        content=_serialize_instruments_response(payload),
        media_type="application/json",
    )


@router.delete("/api/market-data/instruments/{symbol}")
def delete_instrument_market_data(symbol: str) -> dict[str, object]:
    result = delete_symbol_market_data(symbol)
    if result["status"] == "not_found":
        raise HTTPException(status_code=404, detail="标的不存在。")
    return result


@router.post("/api/market-data/instruments/bulk-delete")
def post_bulk_delete_instrument_market_data(request: MarketDataInstrumentBulkDeleteModel) -> dict[str, object]:
    return delete_market_data_symbols(request.symbols, delete_all=request.delete_all)


@router.get("/api/market-data/coverages", response_model=list[dict[str, object]])
def get_coverages() -> Response:
    # Coverage rows are JSON-safe; Pydantic Core writes the large array without
    # building the intermediate string produced by JSONResponse's stdlib encoder.
    payload = market_data_use_cases.list_coverages()
    return Response(
        content=_serialize_coverages_response(payload),
        media_type="application/json",
    )


@router.get("/api/market-data/market-tickers")
def get_market_tickers(
    market: str = "US",
    interval: str = "1d",
    lookback: int = 20,
    page: int = 1,
    page_size: int = 10,
) -> dict[str, object]:
    return fetch_market_tickers(
        market=market,
        interval=interval,
        lookback=lookback,
        page=page,
        page_size=page_size,
    )


@router.get("/api/market-data/stats", response_model=dict[str, object])
def get_market_stats() -> JSONResponse:
    # The stats response contains thousands of already JSON-safe dictionaries.
    # Encoding it here avoids FastAPI's recursive jsonable_encoder pass before
    # JSONResponse serializes the same values a second time.
    return JSONResponse(content=market_data_use_cases.get_market_data_stats())


@router.get("/api/market-data/overview")
def get_market_overview() -> dict[str, object]:
    return fetch_market_data_overview()


@router.get("/api/market-data/page-summary", response_model=dict[str, object])
def get_market_page_summary() -> Response:
    # The cached page summary is JSON-safe; Pydantic Core writes its large nested
    # payload without allocating an intermediate JSON string.
    payload = market_data_use_cases.get_market_data_page_summary()
    return Response(
        content=_serialize_page_summary_response(payload),
        media_type="application/json",
    )


@router.post("/api/market-data/coverage-rebuild/enqueue")
def post_coverage_rebuild_enqueue() -> dict[str, object]:
    """投递覆盖摘要全量重建任务到队列，Worker 后台执行。"""
    try:
        return market_data_use_cases.enqueue_coverage_rebuild()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.get("/api/market-data/provider-series")
def get_provider_series(provider: str | None = None, symbol: str | None = None, limit: int = 100) -> list[dict[str, object]]:
    return fetch_provider_series(provider_key=provider, symbol=symbol, limit=limit)


@router.get("/api/market-data/symbol-diagnostics")
def get_symbol_diagnostics(symbol: str, limit: int = 20) -> dict[str, object]:
    return fetch_symbol_diagnostics(symbol=symbol, limit=limit)


@router.get("/api/market-data/symbol-lookup")
def get_symbol_lookup(q: str, limit: int = 8) -> list[dict[str, object]]:
    """根据用户输入返回 Yahoo Finance 搜索候选清单，供前端自动补全使用。

    - 支持中文/英文名/部分 ticker；
    - 不写库，仅做透传；
    - Yahoo 限流/网络异常会抛出 RuntimeError，由 FastAPI 转 502。
    """
    try:
        return fetch_yahoo_symbol_lookup(query=q, limit=limit)
    except RuntimeError as exc:
        raise_http_from_exception(exc)


@router.get("/api/market-data/chart-summary")
def get_market_data_chart_summary_endpoint(symbol: str) -> dict[str, object]:
    payload = fetch_market_data_chart_summary(symbol)
    if payload is None:
        raise HTTPException(status_code=404, detail="标的不存在或暂无 K 线数据。")
    return payload


@router.get("/api/market-data/kline-context")
def get_kline_context(symbol: str = "") -> dict[str, object]:
    return {"chart_summary": fetch_market_data_chart_summary(symbol) if symbol else None}


@router.get("/api/market-data/instruments/search")
def search_local_instruments(q: str = Query(default="", max_length=128), limit: int = Query(default=8, ge=1, le=50)) -> list[dict[str, object]]:
    return market_data_use_cases.search_instruments(query=q, limit=limit)


@router.get("/api/market-data/ingestion-jobs/{job_id}")
def get_ingestion_job(job_id: int) -> dict[str, object]:
    payload = fetch_ingestion_job_detail(job_id)
    if payload is None:
        raise HTTPException(status_code=404, detail="导入任务不存在。")
    return payload


@router.get("/api/market-data/bars", response_model=list[dict[str, object]])
def get_bars(symbol: str, interval: str, start: str | None = None, end: str | None = None, limit: int = Query(default=2000, ge=1, le=12000)) -> Response:
    try:
        payload = fetch_price_bars(symbol=symbol, interval=interval, start=start, end=end, limit=limit)
    except ValueError as exc:
        raise_http_from_exception(exc)
    # Pydantic writes the large primitive payload in one pass and retains its
    # NaN/Infinity-to-null behavior; the explicit response model keeps OpenAPI intact.
    return Response(
        content=_serialize_bars_response(
            payload,
            symbol=symbol,
            interval=interval,
            start=start,
            end=end,
            limit=limit,
        ),
        media_type="application/json",
    )


@router.get("/api/market-data/indicators/catalog")
def get_indicator_catalog() -> list[dict[str, object]]:
    return fetch_indicator_catalog()


@router.get("/api/market-data/research-catalog")
def get_research_catalog() -> dict[str, object]:
    return {
        "indicators": fetch_indicator_catalog(),
        "signals": list_signal_definitions(),
    }


@router.get("/api/market-data/indicators")
def get_indicator_points(
    symbol: str,
    interval: str,
    indicator_key: str,
    start: str | None = None,
    end: str | None = None,
    limit: int = 2000,
) -> dict[str, object]:
    try:
        return fetch_indicator_points(
            symbol=symbol,
            interval=interval,
            indicator_key=indicator_key,
            start=start,
            end=end,
            limit=limit,
        )
    except ValueError as exc:
        raise_http_from_exception(exc)


@router.post("/api/market-data/indicators/batch")
def post_indicator_batch(request: IndicatorBatchRequestModel) -> dict[str, object]:
    try:
        return fetch_indicator_batch(
            symbol=request.symbol,
            interval=request.interval,
            indicator_requests=[item.model_dump() for item in request.indicators],
            provider_key=request.provider,
            adjustment_kind=request.adjustment_kind,
            start=request.start,
            end=request.end,
            limit=request.limit,
        )
    except ValueError as exc:
        raise_http_from_exception(exc)


@router.post("/api/market-data/indicators/recalculate")
def post_indicator_recalculate(request: IndicatorRecalculateModel) -> dict[str, object]:
    try:
        return recalculate_indicators_for_symbol(
            symbol=request.symbol,
            interval=request.interval,
            indicator_keys=request.indicator_keys,
            provider_key=request.provider,
            adjustment_kind=request.adjustment_kind,
        )
    except ValueError as exc:
        raise_http_from_exception(exc)


@router.post("/api/market-data/derivatives/recalculate")
def post_derivative_recalculate(request: DerivativeRecalculateModel) -> dict[str, object]:
    try:
        return enqueue_derivative_recalculation(
            symbol=request.symbol,
            interval=request.interval,
            provider_key=request.provider,
            adjustment_kind=request.adjustment_kind,
            requested_by=principal_key_or_default(),
        )
    except ValueError as exc:
        raise_http_from_exception(exc)


@router.get("/api/market-data/signals/catalog")
def get_signal_catalog() -> list[dict[str, object]]:
    return list_signal_definitions()


@router.get("/api/signals/recent-buys")
def get_recent_buy_signals(
    days: int = 20,
    signal_key: str | None = None,
    market: str | None = None,
    sort_by: str | None = "direction_return_pct",
    sort_order: str | None = "desc",
) -> dict[str, object]:
    """首页"近期信号"轻量回测收益预览；按合约 / 信号 / 参数哈希聚合。"""
    try:
        return fetch_recent_signal_events(
            days=days,
            signal_keys=[signal_key] if signal_key else None,
            market=market,
            sort_by=sort_by,
            sort_order=sort_order,
        )
    except ValueError as exc:
        raise_http_from_exception(exc)


@router.post("/api/market-data/signals/batch")
def post_signal_batch(request: SignalBatchRequestModel) -> dict[str, object]:
    try:
        return fetch_signal_batch(
            symbol=request.symbol,
            interval=request.interval,
            signal_requests=[item.model_dump() for item in request.signals],
            provider_key=request.provider,
            adjustment_kind=request.adjustment_kind,
            start=request.start,
            end=request.end,
            limit=request.limit,
        )
    except ValueError as exc:
        raise_http_from_exception(exc)


@router.get("/api/macro-data/series")
def get_macro_data_series() -> list[dict[str, object]]:
    return macro_data_use_cases.get_macro_series_catalog()


@router.get("/api/macro-data/workspace")
def get_macro_data_workspace() -> dict[str, object]:
    return macro_data_use_cases.get_macro_workspace()


@router.get("/api/macro-data/chart-summary")
def get_macro_data_chart_summary() -> dict[str, object]:
    return macro_data_use_cases.get_macro_chart_summary()


@router.get("/api/macro-data/points")
def get_macro_data_points(
    series_key: str,
    start: str | None = None,
    end: str | None = None,
    limit: int = 2000,
) -> dict[str, object]:
    return macro_data_use_cases.get_macro_points(
        series_key=series_key, start=start, end=end, limit=limit
    )


@router.post("/api/macro-data/points/batch")
def post_macro_data_points_batch(request: MacroDataBatchPointsModel) -> dict[str, object]:
    try:
        return macro_data_use_cases.fetch_macro_points_batch(
            series_keys=request.series_keys,
            start=request.start,
            end=request.end,
            limit=request.limit,
        )
    except ValueError as exc:
        raise_http_from_exception(exc)


@router.post("/api/macro-data/sync")
def post_macro_data_sync(request: MacroDataSyncModel) -> dict[str, object]:
    try:
        # ``sync_macro_series`` 接受 ``series_keys=[key]`` 形式入参
        return macro_data_use_cases.sync_macro_series_via_sync_batch(
            series_keys=[request.series_key]
        )
    except ValueError as exc:
        raise_http_from_exception(exc)
    except Exception as exc:
        raise_http_from_exception(exc)


@router.post("/api/macro-data/sync-batch")
def post_macro_data_sync_batch(request: MacroDataBatchSyncModel) -> dict[str, object]:
    """宏观全量同步：异步入队，Worker 后台逐序列执行。"""
    try:
        return macro_data_use_cases.enqueue_macro_sync(category=request.category)
    except ValueError as exc:
        raise_http_from_exception(exc)
    except Exception as exc:
        raise_http_from_exception(exc)


@router.get("/api/market-data/sync-runs")
def get_sync_runs(limit: int = 50) -> list[dict[str, object]]:
    return fetch_sync_runs(limit=limit)


@router.get("/api/market-data/sync-options")
def get_market_data_sync_options() -> dict[str, object]:
    return market_data_use_cases.fetch_market_data_sync_options()


@router.get("/api/market-data/market-universe")
def get_market_data_market_universe(
    market: str,
    limit: int = 20,
    offset: int = 0,
) -> dict[str, object]:
    """读取已落库的市场合约代码表（用于前端按市场查看与同步）。"""

    normalized = market.strip().upper()
    if normalized not in {"US", "HK", "CN", "JP"}:
        raise HTTPException(status_code=400, detail="market 必须为 US / HK / CN / JP")
    try:
        entries = market_data_use_cases.list_market_universe_entries(
            normalized, limit=max(1, min(int(limit), 200)), offset=max(0, int(offset))
        )
        total_count = market_data_use_cases.count_market_universe_entries(normalized)
        freshness = market_data_use_cases.get_market_universe_freshness(normalized)
    except ValueError as exc:
        raise_http_from_exception(exc)
    return {
        "market": normalized,
        "total_count": total_count,
        "freshness": freshness,
        "entries": entries,
    }


@router.get("/api/market-data/market-universe/freshness")
def get_market_data_market_universe_freshness(market: str = "all") -> dict[str, object]:
    """轻量轮询：返回 freshness + count，不拉网络。``market=all`` 返回四个市场。"""

    normalized = market.strip().lower() or "all"
    if normalized == "all":
        return {"items": market_data_use_cases.list_all_market_freshness()}
    if normalized not in {"us", "hk", "cn", "jp"}:
        raise HTTPException(status_code=400, detail="market 必须为 all / US / HK / CN / JP")
    try:
        return market_data_use_cases.get_market_universe_freshness(normalized.upper())
    except ValueError as exc:
        raise_http_from_exception(exc)


@router.post("/api/market-data/market-universe/refresh")
def post_market_data_market_universe_refresh(
    request: MarketUniverseRefreshRequestModel,
) -> dict[str, object]:
    """同步阻塞执行一次市场合约代码拉取（前端低频操作入口，约 1-2 分钟）。"""

    try:
        kwargs: dict[str, object] = {"market": request.market, "force": request.force}
        if request.max_symbols:
            kwargs["max_symbols"] = request.max_symbols
        return market_data_use_cases.run_market_universe_refresh(**kwargs)
    except ValueError as exc:
        raise_http_from_exception(exc)
    except RuntimeError as exc:
        raise_http_from_exception(exc)


@router.post("/api/market-data/market-universe/refresh/enqueue")
def post_market_data_market_universe_refresh_enqueue(
    request: MarketUniverseRefreshRequestModel,
) -> dict[str, object]:
    """把市场合约代码拉取加入后台任务队列。"""

    try:
        return market_data_use_cases.enqueue_market_universe_refresh(
            market=request.market,
            force=request.force,
            max_symbols=request.max_symbols,
            requested_by=principal_key_or_default(),
        )
    except ValueError as exc:
        raise_http_from_exception(exc)


@router.post("/api/market-data/sync")
def post_sync(request: SyncRequestModel) -> dict[str, object]:
    try:
        return market_data_use_cases.enqueue_market_data_sync(
            symbol=request.symbol,
            symbol_set=request.symbol_set,
            market=request.market,
            interval=request.interval,
            proxy=request.proxy,
            period=request.period,
            provider=request.provider,
            mode=request.mode,
            vipdoc_path=request.vipdoc_path,
            force=request.force,
            limit=request.limit,
            batch_rounds=request.batch_rounds,
        )
    except ValueError as exc:
        raise_http_from_exception(exc)


@router.post("/api/market-data/ingestion-jobs/{job_id}/retry")
def post_market_data_retry(job_id: int) -> dict[str, object]:
    result = market_data_use_cases.retry_market_data_ingestion_job(job_id=job_id)
    if result["status"] == "not_found":
        raise HTTPException(status_code=404, detail="导入任务不存在。")
    return result


@router.post("/api/market-data/ingestion-jobs/{job_id}/cancel")
def post_market_data_cancel(job_id: int) -> dict[str, object]:
    result = market_data_use_cases.cancel_market_data_ingestion_job(job_id=job_id)
    if result["status"] == "not_found":
        raise HTTPException(status_code=404, detail="导入任务不存在。")
    return result


@router.post("/api/market-data/ingestion-jobs/bulk-delete")
def post_market_data_bulk_delete(request: MarketDataBulkDeleteModel) -> dict[str, object]:
    return market_data_use_cases.delete_market_data_ingestion_jobs(
        job_ids=request.job_ids,
        force=request.force,
        delete_all=request.delete_all,
    )


@router.delete("/api/market-data/ingestion-jobs/{job_id}")
def delete_market_data_job(job_id: int, force: bool = False) -> dict[str, object]:
    result = market_data_use_cases.delete_market_data_ingestion_job_record(
        job_id=job_id, force=force
    )
    if result["status"] == "not_found":
        raise HTTPException(status_code=404, detail="导入任务不存在。")
    if result["status"] == "active":
        raise HTTPException(status_code=409, detail="执行中或排队中的导入任务不能直接删除，请先取消。")
    return result


@router.get("/api/symbol-pools")
def get_symbol_pools(active_only: bool = True) -> dict[str, object]:
    """返回数据库维护的标的池选项。"""
    return symbols_use_cases.list_symbol_pool_options(active_only=active_only)


@router.get("/api/symbol-pools/{pool_key}")
def get_symbol_pool_detail_endpoint(pool_key: str, version_date: str | None = None) -> dict[str, object]:
    try:
        return symbols_use_cases.fetch_symbol_pool_detail(pool_key, version_date=version_date)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/api/symbol-pools", status_code=201)
def post_symbol_pool(request: SymbolPoolCreateModel) -> dict[str, object]:
    try:
        return symbols_use_cases.create_symbol_pool(payload=request.model_dump())
    except ValueError as exc:
        raise_http_from_exception(exc)


@router.put("/api/symbol-pools/{pool_key}")
def put_symbol_pool(pool_key: str, request: SymbolPoolUpdateModel) -> dict[str, object]:
    try:
        return symbols_use_cases.update_symbol_pool(
            pool_key, payload=request.model_dump(exclude_unset=True)
        )
    except ValueError as exc:
        raise_http_from_exception(exc)


@router.delete("/api/symbol-pools/{pool_key}")
def delete_symbol_pool(pool_key: str) -> dict[str, object]:
    try:
        return symbols_use_cases.delete_symbol_pool(pool_key)
    except ValueError as exc:
        raise_http_from_exception(exc)


@router.post("/api/symbol-pools/{pool_key}/members", status_code=201)
def post_symbol_pool_member(pool_key: str, request: SymbolPoolMemberCreateModel) -> dict[str, object]:
    try:
        return symbols_use_cases.add_symbol_pool_member(
            pool_key, payload=request.model_dump()
        )
    except ValueError as exc:
        raise_http_from_exception(exc)


@router.put("/api/symbol-pools/{pool_key}/members/{symbol}")
def put_symbol_pool_member(
    pool_key: str,
    symbol: str,
    request: SymbolPoolMemberUpdateModel,
) -> dict[str, object]:
    try:
        return symbols_use_cases.update_symbol_pool_member(
            pool_key,
            symbol,
            payload=request.model_dump(exclude_unset=True),
        )
    except ValueError as exc:
        raise_http_from_exception(exc)


@router.delete("/api/symbol-pools/{pool_key}/members/{symbol}")
def delete_symbol_pool_member(pool_key: str, symbol: str) -> dict[str, object]:
    try:
        return symbols_use_cases.delete_symbol_pool_member(pool_key, symbol)
    except ValueError as exc:
        raise_http_from_exception(exc)


__all__ = ["router"]
