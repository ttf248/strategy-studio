"""按市场维护 Yahoo screener 合约代码表的服务层。

调用方（API、CLI、worker 走 market 模式时）都通过这里读 / 写市场码表，绕开
直接操作 yfinance + 数据库的细节：

- ``refresh_market_universe``：CN / HK 从东方财富拉取普通 A 股 + 港股主板，其他
  市场从 Yahoo screener 拉取，然后全量替换码表；不会删除不在新码表中的历史
  行情；提交后返回 ``{count, exchanges, refreshed_at, duration_ms}``。
- ``list_market_universe``：仅读，不拉网络。
- ``get_market_universe_freshness``：仅读，返回码表更新时间与行数供前端轮询。
"""

from __future__ import annotations

import time
from datetime import UTC, datetime

from loguru import logger

from strategy_studio.domains.market_data.adapters.eastmoney_universe import (
    fetch_cn_a_share_universe,
    fetch_hk_main_board_universe,
)
from strategy_studio.domains.market_data.adapters.market_universe import (
    MAX_SYMBOLS_PER_MARKET,
    fetch_market_universe,
    list_supported_markets,
)
from strategy_studio.persistence.models import utc_now
from strategy_studio.persistence.session import open_session
from strategy_studio.persistence.repositories.market_universe import (
    DEFAULT_FRESHNESS_TTL_DAYS,
    bulk_insert_market_universe,
    count_market_universe,
    delete_market_universe_by_market,
    get_market_universe_freshness as _get_market_universe_freshness,
    list_market_universe_freshness as _list_market_universe_freshness,
    list_market_universe,
    list_market_universe_as_specs,
)
from strategy_studio.persistence.repositories.market_data import (
    propagate_market_universe_instrument_names,
)


# 由东方财富维护的市场集合（数据源与 Yahoo screener 不同，名字几乎全中文）。
_EASTMONEY_MARKET_CODES = frozenset({"CN", "HK"})


def _source_label(normalized_market: str) -> str:
    if normalized_market == "CN":
        return "东方财富 A 股普通股清单"
    if normalized_market == "HK":
        return "东方财富 港股主板"
    return "Yahoo screener"


def _normalize_market_code(market_code: str) -> str:
    normalized = str(market_code or "").strip().upper()
    supported = list_supported_markets()
    if normalized not in supported:
        raise ValueError(f"暂不支持的市场代码：{market_code}，支持 {list(supported)}")
    return normalized


def _aggregate_exchanges(entries: list[dict[str, object]]) -> list[dict[str, object]]:
    bucket: dict[str, int] = {}
    for entry in entries:
        exchange = str(entry.get("exchange") or "").strip() or "(unknown)"
        bucket[exchange] = bucket.get(exchange, 0) + 1
    return [
        {"exchange": exchange, "count": count}
        for exchange, count in sorted(bucket.items(), key=lambda item: item[0])
    ]


def _aggregate_listing_statuses(entries: list[dict[str, object]]) -> dict[str, int]:
    """汇总刷新快照的可下载状态，缺省状态兼容旧发现源。"""

    counts = {"active": 0, "delisted": 0}
    for entry in entries:
        status = str(entry.get("listing_status") or "active").strip().lower()
        counts[status if status in counts else "active"] += 1
    return counts


def refresh_market_universe(
    market: str,
    *,
    proxy: str | None = None,
    max_symbols: int = 0,
    force: bool = False,
    ttl_days: int = DEFAULT_FRESHNESS_TTL_DAYS,
    create_job_record: bool = True,
) -> dict[str, object]:
    """同步拉取一次市场合约代码。

    ``create_job_record=True`` 时（默认），在拉取完成后写入一条
    DataIngestionJob 记录，使同步历史面板能展示本次操作。
    Worker 路径由外层统一管理 job 生命周期，应传 ``False`` 避免重复创建。

    ``max_symbols=0`` 表示不限制，拉取市场发现源的全部结果。
    ``force`` / ``ttl_days`` 仅为兼容旧调用方保留，不再影响是否发起网络拉取。
    """

    normalized = _normalize_market_code(market)

    started = time.perf_counter()
    effective_max_symbols = max(0, int(max_symbols or 0))
    logger.info(
        "码表更新开始: market={} max_symbols={} force={} ttl_days={} create_job_record={}",
        normalized,
        effective_max_symbols if effective_max_symbols > 0 else "不限制",
        force,
        ttl_days,
        create_job_record,
    )

    try:
        if normalized == "CN":
            entries = fetch_cn_a_share_universe(
                max_symbols=effective_max_symbols, proxy=proxy
            )
        elif normalized == "HK":
            entries = fetch_hk_main_board_universe(
                max_symbols=effective_max_symbols, proxy=proxy
            )
        else:
            entries = fetch_market_universe(
                normalized, proxy=proxy, max_symbols=effective_max_symbols
            )
    except RuntimeError as exc:
        logger.warning(
            "码表更新失败: market={} err={} elapsed={:.1f}s",
            normalized,
            exc,
            time.perf_counter() - started,
        )
        raise

    # 拉取结果为空时给出详细诊断，帮助用户定位代理、限流或交易所配置问题。
    if not entries:
        source = _source_label(normalized)
        raise RuntimeError(
            f"{normalized} 市场合约代码拉取结果为空（source={source}）。"
            "请检查网络连通性、上游接口状态与市场板块筛选配置后重试。"
        )

    with open_session() as session:
        delete_market_universe_by_market(session, normalized)
        inserted = bulk_insert_market_universe(session, normalized, entries)
        session.commit()

    # 名字回写：仅把快照里的非空名写到已存在 instruments.name 的占位名上，
    # 独立事务、失败不破坏码表（保留上一次成功快照，行为与刷新失败回滚一致）。
    propagated = 0
    try:
        with open_session() as session:
            propagated = propagate_market_universe_instrument_names(session, normalized)
            session.commit()
    except Exception as exc:  # noqa: BLE001 - 名字回写失败仅记录，不影响码表任务整体成功
        logger.warning(
            "码表名称回写 instruments 失败：market={} err={}",
            normalized,
            exc,
            exc_info=True,
        )

    duration_ms = int((time.perf_counter() - started) * 1000)
    listing_status_counts = _aggregate_listing_statuses(entries)
    source_label = "eastmoney" if normalized in _EASTMONEY_MARKET_CODES else "yahoo_screener"
    logger.info(
        "码表更新结束: market={} source={} fetched={} inserted={} active={} delisted={} propagated={} duration_ms={}",
        normalized,
        source_label,
        len(entries),
        inserted,
        listing_status_counts["active"],
        listing_status_counts["delisted"],
        propagated,
        duration_ms,
    )

    # 写入同步任务记录，使同步历史面板能展示本次拉取。
    # CLI / 同步 API 路径创建 job 记录；Worker 路径由外层管理，跳过。
    if create_job_record:
        try:
            from strategy_studio.persistence.repositories.market_data import (
                create_data_ingestion_job,
                ensure_data_provider,
            )
            from strategy_studio.domains.market_data.sync import MARKET_UNIVERSE_REFRESH_JOB_TYPE

            with open_session() as session:
                provider_name = "东方财富" if normalized in _EASTMONEY_MARKET_CODES else "Yahoo Finance"
                provider_row = ensure_data_provider(
                    session,
                    provider_key=source_label,
                    provider_name=provider_name,
                    provider_type="price",
                    transport="api",
                    timezone="UTC",
                    status="active",
                )
                job = create_data_ingestion_job(
                    session,
                    provider=provider_row,
                    job_type=MARKET_UNIVERSE_REFRESH_JOB_TYPE,
                    requested_via="cli",
                    requested_by="market_universe_refresh",
                    target_scope_json={"provider": source_label, "market": normalized, "mode": "refresh"},
                    options_json={"max_symbols": max_symbols or 0},
                    initial_status="succeeded",
                )
                job.workflow_type = "single"
                job.targets_total = 1
                job.targets_completed = 1
                job.rows_inserted = inserted
                job.completed_at = utc_now()
                job.summary_json = {
                    "requested_market": normalized,
                    "fetched": len(entries),
                    "inserted": inserted,
                    "exchanges": _aggregate_exchanges(entries),
                    "listing_status_counts": listing_status_counts,
                    "source": source_label,
                    "duration_ms": duration_ms,
                }
                session.commit()
        except Exception:
            logger.warning("写入同步历史记录失败（不影响码表更新本身）", exc_info=True)

    return {
        "market_code": normalized,
        "fetched": len(entries),
        "inserted": inserted,
        "exchanges": _aggregate_exchanges(entries),
        "listing_status_counts": listing_status_counts,
        "source": source_label,
        "refreshed_at": utc_now().isoformat(),
        "duration_ms": duration_ms,
        "propagated": propagated,
    }


def refresh_all_market_universes(
    *,
    proxy: str | None = None,
    max_symbols: int = 0,
    force: bool = False,
) -> list[dict[str, object]]:
    """串行拉取全部支持市场的合约代码，给 CLI / 夜间任务用。"""

    results: list[dict[str, object]] = []
    for market in list_supported_markets():
        try:
            results.append(
                refresh_market_universe(
                    market, proxy=proxy, max_symbols=max_symbols, force=force
                )
            )
        except RuntimeError as exc:
            results.append(
                {
                    "market_code": market,
                    "status": "failed",
                    "error": str(exc),
                }
            )
    return results


def get_market_universe_freshness(
    market_code: str,
    *,
    ttl_days: int = DEFAULT_FRESHNESS_TTL_DAYS,
    now: datetime | None = None,
) -> dict[str, object]:
    """轻量读：仅返回 freshness + count，不做 refresh。"""

    normalized = _normalize_market_code(market_code) if market_code else ""
    with open_session() as session:
        return _get_market_universe_freshness(
            session, normalized, now=now, ttl_days=ttl_days
        )


def list_market_universe_entries(
    market_code: str,
    *,
    limit: int = 20,
    offset: int = 0,
) -> list[dict[str, object]]:
    """只读：返回单市场缓存行。"""

    normalized = _normalize_market_code(market_code)
    with open_session() as session:
        return list_market_universe(session, normalized, limit=limit, offset=offset)


def count_market_universe_entries(market_code: str) -> int:
    normalized = _normalize_market_code(market_code)
    with open_session() as session:
        return count_market_universe(session, normalized)


def resolve_market_universe_as_specs(
    market_code: str,
    *,
    limit: int | None = None,
) -> list:
    """把缓存行转成 SymbolSpec；供 _resolve_yahoo_targets 走 cache 路径。"""

    normalized = _normalize_market_code(market_code)
    with open_session() as session:
        return list_market_universe_as_specs(session, normalized, limit=limit)


def list_all_market_freshness() -> list[dict[str, object]]:
    """返回全部支持市场的 freshness；供前端在"按市场"tab 一次性渲染。"""

    market_codes = list_supported_markets()
    with open_session() as session:
        return _list_market_universe_freshness(session, market_codes)
