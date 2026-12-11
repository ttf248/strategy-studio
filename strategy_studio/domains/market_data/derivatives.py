from __future__ import annotations

"""行情领域的派生服务：统一计算、来源版本校验与原子持久化。"""

from datetime import UTC, datetime
from dataclasses import dataclass
from time import perf_counter
from typing import Callable

import pandas as pd
from sqlalchemy import and_, func, inspect, or_, select, union_all, update
from sqlalchemy.orm import Session

from strategy_studio.persistence.models import (
    DataIngestionJob,
    DataIngestionJobItem,
    MarketDataBar,
    MarketDataIndicator,
    MarketDataSeries,
    MarketDataSignalSegment,
    SignalSegmentReadModel,
    SignalSegmentDailyPnl,
)
from strategy_studio.persistence.session import open_session
from strategy_studio.core.dataframes import normalize_ohlcv_frame_for_calculation
from strategy_studio.domains.indicators.catalog import get_indicator_definition, list_persisted_indicator_parameters, parameter_hash
from strategy_studio.persistence.repositories.market_data import (
    create_data_ingestion_job,
    create_data_ingestion_job_item,
    ensure_data_provider,
    get_active_market_data_series_for_symbol,
)
from strategy_studio.persistence.repositories.indicators import load_market_data_frame_for_indicators
from strategy_studio.persistence.repositories.indicators import (
    create_indicator_calculation_run,
    mark_indicator_run_failed,
    mark_indicator_run_succeeded,
    upsert_indicator_payloads,
)
from strategy_studio.persistence.repositories.signals import (
    create_signal_calculation_run,
    mark_signal_run_failed,
    mark_signal_run_succeeded,
    purge_default_signal_history,
    upsert_signal_payload,
)
from strategy_studio.persistence.repositories.signal_read_models import (
    rebuild_signal_read_models_for_series,
)
from strategy_studio.domains.watermarks.service import (
    mark_entity_processed,
)
from strategy_studio.persistence.repositories.processing_watermarks import list_processing_watermarks
from strategy_studio.domains.market_data.source_guard import DerivativeSourceConflict, DerivativeSourceGuard, lock_derivative_sources
from strategy_studio.persistence.repositories.job_leases import LeaseLostError
from strategy_studio.modules import is_module_enabled


# data_ingestion_jobs.job_type 当前是 varchar(32)，任务类型必须控制在字段长度内。
DERIVATIVE_RECALCULATION_JOB_TYPE = "market_data_derivative_recalc"
DERIVATIVE_FRESHNESS_PROCESS_KEY = "market_data_derivatives_fingerprint"
INCREMENTAL_INDICATOR_KEYS = frozenset({"ema"})
INCREMENTAL_SIGNAL_KEYS = frozenset(
    {
        "ema_cross_20_100",
        "ema_cross_20_100_trend_filtered",
        "ema_cross_20_100_oscillation_filtered",
        "ema_cross_20_100_filtered",
        "ema_cross_20_100_fast_rising_filtered",
    }
)
_REQUIRED_DERIVATIVE_TABLES = {
    "indicator_calculation_runs",
    "market_data_indicators",
    "signal_calculation_runs",
    "market_data_signal_points",
    "market_data_signal_events",
    "market_data_signal_segments",
}


def validate_incremental_derivative_capabilities(runtime_config) -> None:
    """Reject algorithms without an exact incremental contract before task I/O."""
    signal_keys = runtime_config.signal_keys if is_module_enabled("signals") else ()
    if signal_keys:
        from strategy_studio.domains.signals.calculation import normalize_signal_parameters

    unsupported_indicators = sorted(set(runtime_config.indicator_keys) - INCREMENTAL_INDICATOR_KEYS)
    unsupported_signals = sorted(set(signal_keys) - INCREMENTAL_SIGNAL_KEYS)
    invalid_ema_signals: list[str] = []
    for signal_key in signal_keys:
        if signal_key not in INCREMENTAL_SIGNAL_KEYS:
            continue
        parameters = normalize_signal_parameters(
            signal_key,
            runtime_config.signal_parameters_for(signal_key),
        )
        if {int(parameters["fast_span"]), int(parameters["slow_span"])} != {20, 100}:
            invalid_ema_signals.append(
                f"{signal_key}(fast_span={parameters['fast_span']}, slow_span={parameters['slow_span']})"
            )
    if not unsupported_indicators and not unsupported_signals and not invalid_ema_signals:
        return
    parts: list[str] = []
    if unsupported_indicators:
        parts.append(f"指标 {', '.join(unsupported_indicators)}")
    if unsupported_signals:
        parts.append(f"信号 {', '.join(unsupported_signals)}")
    if invalid_ema_signals:
        parts.append(f"EMA 种子列未覆盖 {', '.join(invalid_ema_signals)}")
    raise ValueError(
        "market_signal_pipeline 仅允许已声明精确增量能力的算法；暂不支持："
        + "；".join(parts)
    )


def _incremental_signal_context_bars(runtime_config) -> int:
    """Return the exact look-behind required by the supported EMA signals."""
    if not is_module_enabled("signals") or not runtime_config.signal_keys:
        return 2
    from strategy_studio.domains.signals.calculation import normalize_signal_parameters

    bars = 2
    for signal_key in runtime_config.signal_keys:
        parameters = normalize_signal_parameters(
            signal_key,
            runtime_config.signal_parameters_for(signal_key),
        )
        bars = max(
            bars,
            int(parameters.get("slow_slope_lookback") or 0) + 1,
            int(parameters.get("min_bearish_bars_before_cross") or 0) + 1,
        )
    return bars


def build_incremental_derivative_plan(
    session: Session,
    *,
    series: MarketDataSeries,
    runtime_config,
    force_full: bool = False,
) -> dict[str, object]:
    """Resolve an exact suffix plan from raw-data dirtiness and persisted EMA seeds.

    A correction can change the currently open signal segment.  The rewind boundary
    therefore includes the segment overlapping the first dirty bar, plus enough bars
    before it for all supported filters.  Missing seeds deliberately fall back to a
    full per-series rebuild; no approximation is allowed.
    """

    return build_incremental_derivative_plans(
        session, series=[series], runtime_config=runtime_config, force_full=force_full,
    )[int(series.id)]


def build_incremental_derivative_plans(
    session: Session, *, series: list[MarketDataSeries], runtime_config,
    force_full: bool = False,
) -> dict[int, dict[str, object]]:
    """分片内最多四次查询；每个序列仍按索引读取有界上下文及最近种子。"""
    plans = {
        int(item.id): {"mode": "full", "affected_start": None, "load_start": None, "ema_seed_by_span": {}}
        for item in series
    }
    if not series or force_full or runtime_config is None:
        return plans
    signal_keys = runtime_config.signal_keys if is_module_enabled("signals") else ()
    if signal_keys:
        from strategy_studio.domains.signals.calculation import normalize_signal_parameters

    if (set(runtime_config.indicator_keys) - INCREMENTAL_INDICATOR_KEYS
            or set(signal_keys) - INCREMENTAL_SIGNAL_KEYS):
        return plans
    for key in signal_keys:
        parameters = normalize_signal_parameters(key, runtime_config.signal_parameters_for(key))
        if {int(parameters["fast_span"]), int(parameters["slow_span"])} != {20, 100}:
            return plans
    rewind = {
        int(item.id): item.content_dirty_from for item in series
        if getattr(item, "content_dirty_from", None) is not None
        and str(getattr(item, "content_change_kind", "") or "") not in {"", "bootstrap"}
    }
    if not rewind:
        return plans
    # 行情变脏与配置变化可能同时发生。旧配置的历史事件/闭环不能被后缀
    # 计算复用；缺少成功水位也必须全量重建。
    watermarks = list_processing_watermarks(
        session, domain="market_data", process_key=DERIVATIVE_FRESHNESS_PROCESS_KEY,
        entity_keys=[str(sid) for sid in rewind],
    )
    runtime_hash = runtime_config.fingerprint()
    rewind = {
        sid: dirty for sid, dirty in rewind.items()
        if str(dict(getattr(watermarks.get(str(sid)), "summary_json", None) or {}).get("runtime_config_hash") or "") == runtime_hash
    }
    if not rewind:
        return plans
    if signal_keys:
        scopes = [and_(
            MarketDataSignalSegment.series_id == sid,
            MarketDataSignalSegment.start_time <= dirty,
            or_(MarketDataSignalSegment.end_time.is_(None), MarketDataSignalSegment.end_time >= dirty),
        ) for sid, dirty in rewind.items()]
        overlaps = session.execute(
            select(MarketDataSignalSegment.series_id, func.min(MarketDataSignalSegment.start_time))
            .where(MarketDataSignalSegment.signal_key.in_(signal_keys), or_(*scopes))
            .group_by(MarketDataSignalSegment.series_id)
        )
        for sid, start in overlaps:
            rewind[int(sid)] = min(rewind[int(sid)], start)
    context_bars = _incremental_signal_context_bars(runtime_config)
    # 每个分支 LIMIT 后再 UNION，避免窗口函数扫描每条序列的全历史。
    context_queries = [select(select(MarketDataBar.series_id, MarketDataBar.bar_time)
        .where(MarketDataBar.series_id == sid, MarketDataBar.bar_time < start)
        .order_by(MarketDataBar.bar_time.desc()).limit(context_bars).subquery())
        for sid, start in rewind.items()]
    prior_times: dict[int, list[datetime]] = {}
    for sid, bar_time in session.execute(union_all(*context_queries)):
        prior_times.setdefault(int(sid), []).append(bar_time)
    load_starts = {sid: min(times) for sid, times in prior_times.items() if len(times) == context_bars}
    if not load_starts:
        return plans
    seed_queries = [select(select(
        MarketDataIndicator.series_id, MarketDataIndicator.ema20, MarketDataIndicator.ema100,
    ).where(MarketDataIndicator.series_id == sid, MarketDataIndicator.bar_time < start)
      .order_by(MarketDataIndicator.bar_time.desc()).limit(1).subquery())
        for sid, start in load_starts.items()]
    for sid, ema20, ema100 in session.execute(union_all(*seed_queries)):
        if ema20 is not None and ema100 is not None:
            plans[int(sid)] = {
                "mode": "incremental", "affected_start": rewind[int(sid)],
                "load_start": load_starts[int(sid)],
                "ema_seed_by_span": {20: float(ema20), 100: float(ema100)},
            }
    return plans


def _calculate_seeded_ema_frame(
    price_frame: pd.DataFrame,
    *,
    span: int,
    seed: float,
    prepared_frame: pd.DataFrame,
) -> pd.DataFrame:
    """Continue pandas ``ewm(adjust=False)`` exactly from a persisted EMA seed."""

    alpha = 2.0 / (float(span) + 1.0)
    current = float(seed)
    values: list[float] = []
    for close in pd.to_numeric(prepared_frame["close"], errors="coerce"):
        if pd.notna(close):
            current = alpha * float(close) + (1.0 - alpha) * current
        values.append(current)
    return pd.DataFrame({"ema": values}, index=prepared_frame.index)


def _derivative_freshness_summary(
    *,
    series: MarketDataSeries,
    frame: pd.DataFrame | None = None,
    runtime_config,
) -> dict[str, object]:
    return {
        "series_id": int(series.id),
        "runtime_config_hash": runtime_config.fingerprint(),
        "source_revision": max(1, int(getattr(series, "content_revision", 1) or 1)),
    }


def _is_derivative_fresh(
    session: Session,
    *,
    series: MarketDataSeries,
    summary: dict[str, object],
) -> bool:
    rows = list_processing_watermarks(
        session,
        domain="market_data",
        process_key=DERIVATIVE_FRESHNESS_PROCESS_KEY,
        entity_keys=[str(series.id)],
    )
    row = rows.get(str(series.id))
    stored = dict(row.summary_json or {}) if row is not None else {}
    return bool(stored) and all(stored.get(name) == value for name, value in summary.items())


def list_fresh_derivative_series_ids(
    session: Session,
    *,
    series: list[MarketDataSeries],
    runtime_config,
) -> set[int]:
    """Resolve derivative freshness in one watermark query without loading bars."""

    if not series:
        return set()
    entity_keys = [str(int(item.id)) for item in series]
    rows = list_processing_watermarks(
        session,
        domain="market_data",
        process_key=DERIVATIVE_FRESHNESS_PROCESS_KEY,
        entity_keys=entity_keys,
    )
    runtime_hash = runtime_config.fingerprint()
    fresh: set[int] = set()
    for item in series:
        row = rows.get(str(int(item.id)))
        summary = dict(row.summary_json or {}) if row is not None else {}
        if (
            int(summary.get("series_id") or 0) == int(item.id)
            and str(summary.get("runtime_config_hash") or "") == runtime_hash
            and int(summary.get("source_revision") or 0)
            == max(1, int(getattr(item, "content_revision", 1) or 1))
        ):
            fresh.add(int(item.id))
    return fresh


def _mark_derivative_fresh(
    session: Session,
    *,
    series: MarketDataSeries,
    summary: dict[str, object],
) -> None:
    mark_entity_processed(
        session,
        domain="market_data",
        process_key=DERIVATIVE_FRESHNESS_PROCESS_KEY,
        entity_key=str(series.id),
        entity_label=str(getattr(series, "symbol", "") or series.id),
        provider_key=str(getattr(series, "provider_key", "") or "yahoo"),
        source_key=str(getattr(series, "interval", "") or ""),
        market=str(getattr(series, "market_code", "") or ""),
        summary_json=summary,
    )
    revision = int(summary.get("source_revision") or 0)
    if revision > 0:
        session.execute(
            update(MarketDataSeries)
            .where(MarketDataSeries.id == int(series.id))
            .where(MarketDataSeries.content_revision == revision)
            .values(content_dirty_from=None, content_change_kind="clean")
        )


def _ensure_yahoo_provider(session: Session):
    return ensure_data_provider(
        session,
        provider_key="yahoo",
        provider_name="Yahoo Finance",
        provider_type="market_data",
        transport="api",
        timezone="UTC",
        config_json={"supports_intervals": ["1d", "15m", "1m"]},
        status="active",
    )


def _resolve_single_series(
    session: Session,
    *,
    symbol: str,
    interval: str,
    provider_key: str = "yahoo",
    adjustment_kind: str = "raw",
) -> MarketDataSeries:
    series = get_active_market_data_series_for_symbol(
        session,
        symbol=symbol,
        interval=interval,
        provider_key=provider_key,
        adjustment_kind=adjustment_kind,
    )
    if series is None:
        raise ValueError(f"无法唯一定位派生计算序列：symbol={symbol} interval={interval} provider={provider_key} adjustment={adjustment_kind}")
    return series


def _ensure_derivative_storage_ready(session: Session) -> None:
    """确认指标和信号落库结构已经迁移完成。"""

    signals_enabled = is_module_enabled("signals")
    cache_key = ("derivative_storage_checked", signals_enabled)
    if session.info.get(cache_key):
        return
    existing_tables = set(inspect(session.get_bind()).get_table_names())
    required_tables = _REQUIRED_DERIVATIVE_TABLES if signals_enabled else {
        "indicator_calculation_runs", "market_data_indicators",
    }
    missing_tables = sorted(required_tables - existing_tables)
    if missing_tables:
        raise RuntimeError(
            "数据库迁移未完成，缺少派生数据表："
            f"{', '.join(missing_tables)}。请先执行 python strategy_studio_cli.py --action init-db。"
        )
    session.info[cache_key] = True


def ensure_derivative_storage_ready(session: Session) -> None:
    """供 CLI / API 在批量任务开始前检查派生数据表是否齐备。"""

    _ensure_derivative_storage_ready(session)


def calculate_derivative_payload_for_series(
    *,
    series: MarketDataSeries,
    runtime_config,
    market_data_frame: pd.DataFrame,
    on_progress: Callable[[dict[str, object]], None] | None = None,
    ema_seed_by_span: dict[int, float] | None = None,
) -> dict[str, object]:
    """纯计算单条 K 线序列的指标与信号，不触碰数据库。"""

    calculation_frame = normalize_ohlcv_frame_for_calculation(market_data_frame)
    indicator_payloads: list[dict[str, object]] = []
    signal_payloads: list[dict[str, object]] = []
    # 按 key 维度累计耗时，便于在 CLI 日志中识别哪个指标/信号最慢。
    # 跨多 parameters 的同一 indicator_key 合并到同一桶，与外层日志展示口径一致。
    indicator_seconds_by_key: dict[str, float] = {}
    signal_seconds_by_key: dict[str, float] = {}
    indicator_started_at = perf_counter()
    price_frame = None
    indicator_keys = runtime_config.indicator_keys if is_module_enabled("indicators") else ()
    signal_keys = runtime_config.signal_keys if is_module_enabled("signals") else ()
    if indicator_keys:
        from strategy_studio.domains.indicators.calculator import _prepare_price_frame, calculate_indicator_frame
        from strategy_studio.domains.indicators.service import _inject_indicator_columns

        price_frame = _prepare_price_frame(calculation_frame)
    normalized_indicator_keys = [get_indicator_definition(key).key for key in indicator_keys]
    total_indicators = len(normalized_indicator_keys)
    for index, indicator_key in enumerate(normalized_indicator_keys, start=1):
        definition = get_indicator_definition(indicator_key)
        if on_progress is not None:
            on_progress(
                {
                    "kind": "indicator",
                    "key": indicator_key,
                    "display_name": definition.display_name,
                    "index": index,
                    "total": total_indicators,
                }
            )
        # 单 indicator_key 内可能有多组历史 parameters，全部累加到该 key 桶。
        key_started_at = perf_counter()
        for parameters in list_persisted_indicator_parameters(indicator_key):
            span = int(parameters.get("span") or 0)
            seed = dict(ema_seed_by_span or {}).get(span)
            if indicator_key == "ema" and seed is not None and price_frame is not None:
                values = _calculate_seeded_ema_frame(
                    calculation_frame,
                    span=span,
                    seed=seed,
                    prepared_frame=price_frame,
                )
            else:
                values = calculate_indicator_frame(
                    calculation_frame,
                    indicator_key,
                    parameters,
                    _prepared_frame=price_frame,
                )
            _inject_indicator_columns(calculation_frame, values, indicator_key, parameters)
            indicator_payloads.append(
                {
                    "indicator_key": indicator_key,
                    "parameters": dict(parameters),
                    "formula_version": definition.formula_version,
                    "values": values,
                }
            )
        indicator_seconds_by_key[indicator_key] = indicator_seconds_by_key.get(indicator_key, 0.0) + (
            perf_counter() - key_started_at
        )
    indicator_seconds = perf_counter() - indicator_started_at

    signal_started_at = perf_counter()
    if signal_keys:
        from strategy_studio.domains.signals.calculation import (
            calculate_signal_payload, get_signal_definition, normalize_signal_parameters,
        )

    normalized_signal_keys = [get_signal_definition(key).key for key in signal_keys]
    normalized_parameters_by_key = {
        signal_key: normalize_signal_parameters(
            signal_key,
            runtime_config.signal_parameters_for(signal_key),
        )
        for signal_key in normalized_signal_keys
    }
    total_signals = len(normalized_signal_keys)
    for index, signal_key in enumerate(normalized_signal_keys, start=1):
        definition = get_signal_definition(signal_key)
        if on_progress is not None:
            on_progress(
                {
                    "kind": "signal",
                    "key": signal_key,
                    "display_name": definition.display_name,
                    "index": index,
                    "total": total_signals,
                }
            )
        if series.interval not in definition.supported_intervals:
            continue
        parameters = dict(normalized_parameters_by_key[signal_key])
        key_started_at = perf_counter()
        payload = calculate_signal_payload(
            signal_key,
            calculation_frame,
            parameters=parameters,
            limit=max(int(len(calculation_frame)), 1),
            include_short_segments=runtime_config.include_short_segments,
        )
        signal_seconds_by_key[signal_key] = signal_seconds_by_key.get(signal_key, 0.0) + (
            perf_counter() - key_started_at
        )
        signal_payloads.append(
            {
                "signal_key": signal_key,
                "parameters": parameters,
                "payload": payload,
            }
        )
    signal_seconds = perf_counter() - signal_started_at
    return {
        "series_id": int(series.id),
        "indicator_keys": normalized_indicator_keys,
        "signal_keys": normalized_signal_keys,
        "signal_parameters_by_key": normalized_parameters_by_key,
        "include_short_segments": bool(runtime_config.include_short_segments),
        "indicator_payloads": indicator_payloads,
        "signal_payloads": signal_payloads,
        "frame_rows": int(len(calculation_frame)),
        "timing": {
            "indicator_seconds": round(indicator_seconds, 3),
            "signal_seconds": round(signal_seconds, 3),
            # 按 key 维度的耗时明细，供上层 CLI 日志拆分展示。
            "indicator_seconds_by_key": {
                key: round(value, 3) for key, value in indicator_seconds_by_key.items()
            },
            "signal_seconds_by_key": {
                key: round(value, 3) for key, value in signal_seconds_by_key.items()
            },
        },
    }


def persist_calculated_derivatives_for_series(
    session: Session,
    *,
    series: MarketDataSeries,
    calculation_payload: dict[str, object],
    freshness_summary: dict[str, object],
    affected_start: datetime | None = None,
    skip_unchanged_read_model_rebuild: bool = False,
    source_guard: DerivativeSourceGuard | None = None,
) -> dict[str, object]:
    """把纯计算结果一次性持久化到指标宽表与信号事实表。"""

    revision = int(freshness_summary.get("source_revision") or 0)
    series_id = int(series.id)
    if int(freshness_summary.get("series_id") or 0) != series_id or revision < 1:
        raise ValueError("派生结果缺少匹配的 series_id / source_revision。")
    if source_guard is None:
        source_guard = lock_derivative_sources(session, {series_id: revision})
    elif (source_guard.session is not session
          or source_guard.transaction is not (session.get_nested_transaction() or session.get_transaction())
          or source_guard.revisions.get(series_id) != revision):
        raise ValueError("派生来源锁与当前事务或计算版本不匹配。")

    indicator_keys = [str(item) for item in calculation_payload.get("indicator_keys") or [] if str(item)]
    signal_keys = [str(item) for item in calculation_payload.get("signal_keys") or [] if str(item)]
    signal_parameters_by_key = {
        str(signal_key): dict(parameters or {})
        for signal_key, parameters in dict(calculation_payload.get("signal_parameters_by_key") or {}).items()
    }
    active_parameter_hashes = {
        signal_key: parameter_hash(parameters)
        for signal_key, parameters in signal_parameters_by_key.items()
    }
    deleted_history = dict.fromkeys(("deleted_points", "deleted_events", "deleted_segments", "deleted_runs"), 0)
    indicator_run = create_indicator_calculation_run(
        session,
        series=series,
        indicator_keys=indicator_keys,
        parameter_scope={"scope": "default", "mode": "incremental" if affected_start else "full"},
    )
    signal_run = None
    if is_module_enabled("signals"):
        deleted_history = purge_default_signal_history(
            session,
            series_id=int(series.id),
            active_parameter_hashes=active_parameter_hashes,
        )
        signal_run = create_signal_calculation_run(
            session,
            series=series,
            signal_keys=signal_keys,
            parameter_scope={
                "scope": "default",
                "mode": "incremental" if affected_start else "full",
                "include_short_segments": bool(calculation_payload.get("include_short_segments")),
                "signal_parameters_by_key": signal_parameters_by_key,
            },
        )
    rows_upserted = 0
    points_upserted = 0
    events_upserted = 0
    segments_upserted = 0
    read_model_rebuild_skipped = False
    first_bar_time = None
    last_bar_time = None
    frame_rows = int(calculation_payload.get("frame_rows") or 0)
    indicator_persist_started_at = perf_counter()
    try:
        indicator_payloads = [item for item in calculation_payload.get("indicator_payloads") or [] if isinstance(item, dict)]
        for item in indicator_payloads:
            values = item.get("values")
            if isinstance(values, pd.DataFrame) and not values.empty:
                index_values = pd.to_datetime(values.index)
                if len(index_values) > 0:
                    current_first = index_values.min().to_pydatetime()
                    current_last = index_values.max().to_pydatetime()
                    first_bar_time = current_first if first_bar_time is None else min(first_bar_time, current_first)
                    last_bar_time = current_last if last_bar_time is None else max(last_bar_time, current_last)
        rows_upserted += upsert_indicator_payloads(
            session,
            series=series,
            indicator_payloads=indicator_payloads,
            start=affected_start,
        )
        mark_indicator_run_succeeded(
            indicator_run,
            rows_upserted=rows_upserted,
            first_bar_time=first_bar_time,
            last_bar_time=last_bar_time,
        )
    except LeaseLostError:
        raise
    except Exception as exc:
        mark_indicator_run_failed(indicator_run, str(exc))
        raise
    indicator_persist_seconds = perf_counter() - indicator_persist_started_at

    signal_persist_started_at = perf_counter()
    read_model_rebuild_seconds = 0.0
    if signal_run is not None:
        try:
            for item in calculation_payload.get("signal_payloads") or []:
                if not isinstance(item, dict):
                    continue
                point_count, event_count, segment_count = upsert_signal_payload(
                    session,
                    series=series,
                    signal_key=str(item.get("signal_key") or ""),
                    parameters=dict(item.get("parameters") or {}),
                    payload=dict(item.get("payload") or {}),
                    start=affected_start,
                )
                points_upserted += point_count
                events_upserted += event_count
                segments_upserted += segment_count
            mark_signal_run_succeeded(
                signal_run,
                points_upserted=points_upserted,
                events_upserted=events_upserted,
                segments_upserted=segments_upserted,
                first_bar_time=first_bar_time,
                last_bar_time=last_bar_time,
            )
            # 新读模型属于可选的滚动迁移能力：表已存在时与信号结果同事务刷新；
            # 旧数据库尚未 upgrade 时保持原 pipeline 行为。
            if inspect(session.get_bind()).has_table("signal_segment_read_models"):
                can_reuse_read_models = (
                    skip_unchanged_read_model_rebuild
                    and affected_start is None
                    and not session.scalar(
                        select(MarketDataSignalSegment.id)
                        .where(MarketDataSignalSegment.series_id == int(series.id))
                        .where(or_(
                            ~select(SignalSegmentReadModel.segment_id).where(
                                SignalSegmentReadModel.segment_id == MarketDataSignalSegment.id
                            ).exists(),
                            ~select(SignalSegmentDailyPnl.segment_id).where(
                                SignalSegmentDailyPnl.segment_id == MarketDataSignalSegment.id
                            ).exists(),
                        ))
                        .limit(1)
                    )
                )
                if can_reuse_read_models:
                    read_model_rebuild_skipped = True
                else:
                    read_model_started_at = perf_counter()
                    rebuild_signal_read_models_for_series(
                        session,
                        series_id=int(series.id),
                        source_run_id=int(signal_run.id) if signal_run.id is not None else None,
                    )
                    read_model_rebuild_seconds = perf_counter() - read_model_started_at
        except LeaseLostError:
            raise
        except Exception as exc:
            mark_signal_run_failed(signal_run, str(exc))
            raise
    signal_persist_seconds = perf_counter() - signal_persist_started_at

    _mark_derivative_fresh(session, series=series, summary=freshness_summary)
    return {
        "indicator_calculation": {
            "run_id": indicator_run.id,
            "status": indicator_run.status,
            "series_id": series.id,
            "indicator_count": len(indicator_keys),
            "rows_upserted": rows_upserted,
        },
        "signal_calculation": {
            "run_id": signal_run.id if signal_run is not None else None,
            "status": signal_run.status if signal_run is not None else "skipped",
            "series_id": series.id,
            "signal_count": len(signal_keys),
            "points_upserted": points_upserted,
            "events_upserted": events_upserted,
            "segments_upserted": segments_upserted,
            "deleted_points": int(deleted_history["deleted_points"]),
            "deleted_events": int(deleted_history["deleted_events"]),
            "deleted_segments": int(deleted_history["deleted_segments"]),
            "deleted_runs": int(deleted_history["deleted_runs"]),
            "read_model_rebuild_skipped": read_model_rebuild_skipped,
        },
        "rows_upserted": rows_upserted + points_upserted + events_upserted,
        "indicator_rows_upserted": rows_upserted,
        "signal_points_upserted": points_upserted,
        "signal_events_upserted": events_upserted,
        "signal_segments_upserted": segments_upserted,
        "frame_rows": frame_rows,
        "timing": {
            "indicator_persist_seconds": round(indicator_persist_seconds, 3),
            "signal_persist_seconds": round(signal_persist_seconds, 3),
            "read_model_rebuild_seconds": round(read_model_rebuild_seconds, 3),
        },
    }


def recalculate_all_derivatives_for_series(
    session: Session,
    *,
    series: MarketDataSeries,
    affected_start: datetime | None = None,
    market_data_frame: pd.DataFrame | None = None,
    expected_source_revision: int | None = None,
    on_progress: Callable[[dict[str, object]], None] | None = None,
    runtime_config=None,
) -> dict[str, object]:
    """计算单条 K 线序列的全部派生数据。"""

    _ensure_derivative_storage_ready(session)
    from strategy_studio.domains.market_data.runtime_config import load_market_data_runtime_config

    runtime_config = runtime_config or load_market_data_runtime_config()
    frame_started_at = perf_counter()
    freshness_summary = _derivative_freshness_summary(
        series=series,
        runtime_config=runtime_config,
    )
    if market_data_frame is not None:
        if expected_source_revision is None or int(expected_source_revision) < 1:
            raise ValueError("内存行情必须同时提供 expected_source_revision。")
        if int(freshness_summary["source_revision"]) != int(expected_source_revision):
            raise DerivativeSourceConflict(f"内存行情来源版本已变化：series_id={series.id}")
        freshness_summary["source_revision"] = int(expected_source_revision)
    if affected_start is None and _is_derivative_fresh(session, series=series, summary=freshness_summary):
        return {
            "status": "skipped",
            "series_id": series.id,
            "mode": "full",
            "affected_start": "",
            "skip_reason": "derivative_freshness_hit",
            "indicator_calculation": {"status": "skipped", "rows_upserted": 0},
            "signal_calculation": {"status": "skipped", "points_upserted": 0, "events_upserted": 0, "segments_upserted": 0},
            "rows_upserted": 0,
            "indicator_rows_upserted": 0,
            "signal_points_upserted": 0,
            "signal_events_upserted": 0,
            "timing": {"frame_seconds": 0.0, "indicator_seconds": 0.0, "signal_seconds": 0.0},
            "frame_source": "metadata",
            "frame_rows": 0,
            "freshness": freshness_summary,
        }
    full_memory_request = market_data_frame is not None
    if full_memory_request:
        first = getattr(series, "first_bar_time", None)
        last = getattr(series, "last_bar_time", None)
        dates = (pd.to_datetime(market_data_frame["Date"]).dt.tz_localize(None)
                 if "Date" in market_data_frame else pd.Series(dtype="datetime64[ns]"))
        if (dates.empty or first is None or last is None
                or dates.min().to_pydatetime() > first or dates.max().to_pydatetime() < last):
            # Yahoo 日常缓存只有尾部重叠窗口。它不能作为 full 模式的历史输入，
            # 否则 EMA 会重新起算，并且全量替换会删除窗口之前的信号。
            market_data_frame = None
    incremental_plan = build_incremental_derivative_plan(
        session,
        series=series,
        runtime_config=runtime_config,
        force_full=full_memory_request or affected_start is not None,
    )
    if market_data_frame is not None:
        calculation_frame = market_data_frame.copy()
        effective_affected_start = affected_start
    else:
        load_start = incremental_plan.get("load_start")
        calculation_frame = load_market_data_frame_for_indicators(
            session,
            series,
            start=load_start if isinstance(load_start, datetime) else None,
        )
        effective_affected_start = incremental_plan.get("affected_start")
        if not isinstance(effective_affected_start, datetime):
            effective_affected_start = None
    frame_seconds = perf_counter() - frame_started_at
    frame_source = "memory_cache" if market_data_frame is not None else "database"

    calculation_payload = calculate_derivative_payload_for_series(
        series=series,
        runtime_config=runtime_config,
        market_data_frame=calculation_frame,
        on_progress=on_progress,
        ema_seed_by_span=dict(incremental_plan.get("ema_seed_by_span") or {}),
    )
    indicator_seconds = float(dict(calculation_payload.get("timing") or {}).get("indicator_seconds") or 0.0)
    signal_seconds = float(dict(calculation_payload.get("timing") or {}).get("signal_seconds") or 0.0)
    persist_summary = persist_calculated_derivatives_for_series(
        session,
        series=series,
        calculation_payload=calculation_payload,
        affected_start=effective_affected_start,
        freshness_summary=freshness_summary,
    )
    indicator_summary = dict(persist_summary.get("indicator_calculation") or {})
    signal_summary = dict(persist_summary.get("signal_calculation") or {})
    rows_upserted = int(persist_summary.get("indicator_rows_upserted") or 0)
    signal_points = int(persist_summary.get("signal_points_upserted") or 0)
    signal_events = int(persist_summary.get("signal_events_upserted") or 0)
    return {
        "status": "succeeded",
        "series_id": series.id,
        "mode": "incremental" if effective_affected_start else "full",
        "affected_start": effective_affected_start.isoformat(sep=" ") if effective_affected_start else "",
        "indicator_calculation": indicator_summary,
        "signal_calculation": signal_summary,
        "rows_upserted": rows_upserted + signal_points + signal_events,
        "indicator_rows_upserted": rows_upserted,
        "signal_points_upserted": signal_points,
        "signal_events_upserted": signal_events,
        "timing": {
            "frame_seconds": round(frame_seconds, 3),
            "indicator_seconds": round(indicator_seconds, 3),
            "signal_seconds": round(signal_seconds, 3),
        },
        "frame_source": frame_source,
        "frame_rows": int(len(calculation_frame)),
        "freshness": freshness_summary,
    }


def recalculate_all_derivatives_for_series_id(
    series_id: int,
    *,
    affected_start: datetime | None = None,
    market_data_frame: pd.DataFrame | None = None,
    expected_source_revision: int | None = None,
    on_progress: Callable[[dict[str, object]], None] | None = None,
    runtime_config=None,
) -> dict[str, object]:
    """在独立事务中重算派生数据，避免污染 K 线事实入库事务。"""

    for attempt in range(2):
        with open_session() as session:
            try:
                series = session.get(MarketDataSeries, series_id)
                if series is None:
                    raise ValueError(f"行情序列不存在：series_id={series_id}")
                result = recalculate_all_derivatives_for_series(
                    session, series=series,
                    affected_start=affected_start if attempt == 0 else None,
                    market_data_frame=market_data_frame if attempt == 0 else None,
                    expected_source_revision=expected_source_revision if attempt == 0 else None,
                    on_progress=on_progress, runtime_config=runtime_config,
                )
                session.commit()
                return result
            except DerivativeSourceConflict:
                session.rollback()
                if attempt:
                    raise
            except BaseException:
                session.rollback()
                raise
    raise AssertionError("unreachable")


def recalculate_all_derivatives_for_symbol(
    *,
    symbol: str,
    interval: str,
    provider_key: str = "yahoo",
    adjustment_kind: str = "raw",
) -> dict[str, object]:
    normalized_symbol = symbol.strip().upper()
    with open_session() as session:
        series = _resolve_single_series(
            session,
            symbol=normalized_symbol,
            interval=interval,
            provider_key=provider_key,
            adjustment_kind=adjustment_kind,
        )
        series_id = int(series.id)
    result = recalculate_all_derivatives_for_series_id(series_id)
    return {
            "symbol": normalized_symbol,
            "interval": interval,
            "provider": provider_key,
            "adjustment_kind": adjustment_kind,
            **result,
        }


def enqueue_derivative_recalculation(
    *,
    symbol: str,
    interval: str,
    provider_key: str = "yahoo",
    adjustment_kind: str = "raw",
    requested_by: str = "system",
) -> dict[str, object]:
    normalized_symbol = symbol.strip().upper()
    if not normalized_symbol:
        raise ValueError("全量重算需要指定 symbol。")
    with open_session() as session:
        provider = _ensure_yahoo_provider(session)
        job = create_data_ingestion_job(
            session,
            provider=provider,
            job_type=DERIVATIVE_RECALCULATION_JOB_TYPE,
            requested_via="api",
            requested_by=requested_by,
            target_scope_json={
                "symbol": normalized_symbol,
                "interval": interval,
                "provider": provider_key,
                "adjustment_kind": adjustment_kind,
            },
            options_json={"mode": "full", "derivative_scope": "all"},
            initial_status="queued",
        )
        job.workflow_type = "single"
        job.targets_total = 1
        job.summary_json = {
            "queued_request": True,
            "worker_stage": "queued",
            "derivative_recalculation": True,
            "requested_symbol": normalized_symbol,
            "requested_interval": interval,
        }
        session.commit()
        return {
            "ingestion_job_id": job.id,
            "status": "queued",
            "symbol": normalized_symbol,
            "interval": interval,
            "provider": provider_key,
            "adjustment_kind": adjustment_kind,
        }


def execute_derivative_recalculation_job(job_id: int, *, worker_name: str | None = None) -> dict[str, object]:
    """执行已领取的派生全量重算任务。"""

    with open_session() as session:
        job = session.get(DataIngestionJob, job_id)
        if job is None:
            raise ValueError(f"派生重算任务不存在：job_id={job_id}")
        target = dict(job.target_scope_json or {})
        symbol = str(target.get("symbol") or "").strip().upper()
        interval = str(target.get("interval") or "1d").strip().lower() or "1d"
        provider_key = str(target.get("provider") or "yahoo")
        adjustment_kind = str(target.get("adjustment_kind") or "raw")
        series = _resolve_single_series(
            session,
            symbol=symbol,
            interval=interval,
            provider_key=provider_key,
            adjustment_kind=adjustment_kind,
        )
        provider = _ensure_yahoo_provider(session)
        item = create_data_ingestion_job_item(
            session,
            job,
            item_key=f"{symbol}:{interval}:derivatives",
            source_symbol=symbol,
            interval=interval,
            provider=provider,
        )
        item.stage = "derivatives"
        item.series_id = series.id
        item.instrument_id = series.instrument_id
        series_id = series.id
        item_id = item.id
        session.commit()

    try:
        for attempt in range(2):
            try:
                with open_session() as session:
                    job = session.get(DataIngestionJob, job_id)
                    if job is not None and job.status in {"cancel_requested", "cancelled"}:
                        return {"status": "cancelled", "error_message": "任务已取消。", "ingestion_job_id": job_id}
                    series = session.get(MarketDataSeries, series_id)
                    if series is None:
                        raise ValueError("派生重算序列在执行期间丢失。")
                    result = recalculate_all_derivatives_for_series(session, series=series)
                    item = session.get(DataIngestionJobItem, item_id)
                    if item is not None:
                        item.status = "succeeded"
                        item.stage = "completed"
                        item.rows_updated = int(result.get("rows_upserted") or 0)
                        item.details_json = {"worker_name": worker_name or "", **result}
                        item.completed_at = datetime.now(UTC)
                    session.commit()
                    return {
                        "status": "succeeded",
                        "ingestion_job_id": job_id,
                        "symbol": symbol,
                        "interval": interval,
                        "derivative_rows_upserted": int(result.get("rows_upserted") or 0),
                        "series_bars_inserted": 0,
                        "series_bars_updated": 0,
                        "derivative_calculation": result,
                    }
            except DerivativeSourceConflict:
                if attempt:
                    raise
    except LeaseLostError:
        raise
    except Exception as exc:
        with open_session() as session:
            item = session.get(DataIngestionJobItem, item_id)
            if item is not None:
                item.status = "failed"
                item.stage = "failed"
                item.error_message = str(exc)
                item.completed_at = datetime.now(UTC)
            session.commit()
        raise
