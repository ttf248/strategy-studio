"""Yahoo单标的下载、公司行动修复及原子写入。"""
from __future__ import annotations

from typing import Callable

from strategy_studio.domains.market_data.execution_context import (
    _OUTER_PARENT_JOB_ID,
    _current_enqueued_market_data_job_cancel_message,
    _emit_yahoo_sync_progress,
    _is_current_enqueued_market_data_job_cancel_requested,
    _mark_market_data_item_cancelled,
    _seconds_since,
    _update_yahoo_ingestion_job_progress,
)
from strategy_studio.domains.market_data.download_window import (
    YahooDownloadWindow,
    _build_yahoo_download_window,
    _parse_yahoo_audit_timestamp,
)
from strategy_studio.domains.market_data.targets import (
    _normalize_sync_market,
    _resolve_yahoo_targets,
    _symbol_market_code,
)
from datetime import UTC, datetime
from time import perf_counter
import pandas as pd
from loguru import logger
from sqlalchemy import select
from strategy_studio.domains.market_data.adapters.yahoo import (
    YAHOO_DAILY_SCHEMA_VERSION,
    YahooDownloadError,
    download_price_bars,
)
from strategy_studio.persistence.models import DataIngestionJobItem, MarketDataBar
from strategy_studio.persistence.session import managed_session
from strategy_studio.core.proxy import resolve_yahoo_proxy
from strategy_studio.persistence.repositories.market_data import (
    create_data_ingestion_job,
    create_data_ingestion_job_item,
    ensure_data_provider,
    get_latest_local_bar_time,
    get_active_market_data_series_for_symbol,
    get_or_create_instrument,
    get_or_create_instrument_alias,
    get_or_create_market_data_series,
    replace_market_data_frame_window,
    upsert_yahoo_corporate_actions,
    apply_yahoo_adj_close_factor_before,
)
from strategy_studio.domains.market_data.derivatives import recalculate_all_derivatives_for_series_id
from strategy_studio.persistence.repositories.job_leases import LeaseLostError
from strategy_studio.domains.market_data.runtime_config import (
    MarketDataRuntimeConfig,
    load_market_data_runtime_config,
)
from strategy_studio.domains.watermarks.service import (
    MARKET_DATA_PIPELINE_PROCESS_KEY,
    mark_entity_processed,
    processing_success_dates,
)
from strategy_studio.core.symbols import SymbolSpec

_ACTIVE_MARKET_DATA_ITEM_STATUSES = {"queued", "running", "cancel_requested"}

def _single_interval_pipeline_watermark_interval(
    runtime_config: MarketDataRuntimeConfig | None,
) -> str:
    """单 interval pipeline 才允许在原始行情落库后复用同日水位。"""

    effective_runtime_config = runtime_config or load_market_data_runtime_config()
    intervals = [
        str(item or "").strip().lower()
        for item in effective_runtime_config.download_intervals
        if str(item or "").strip()
    ]
    if len(intervals) != 1:
        return ""
    return intervals[0]

def _mark_pipeline_symbol_processed(
    session,
    *,
    provider_key: str,
    symbol: str,
    symbol_name: str,
    requested_interval: str,
    ingestion_job_id: int,
    workflow_type: str,
    runtime_config_hash: str = "",
) -> None:
    business_date, process_success_date = processing_success_dates()
    summary_json = {
        "workflow_type": workflow_type,
        "requested_interval": requested_interval,
        "business_date": business_date.isoformat(),
        "process_success_date": process_success_date.isoformat(),
        "ingestion_job_id": ingestion_job_id,
    }
    if runtime_config_hash:
        summary_json["runtime_config_hash"] = runtime_config_hash
    mark_entity_processed(
        session,
        domain="market_data",
        process_key=MARKET_DATA_PIPELINE_PROCESS_KEY,
        entity_key=symbol,
        entity_label=symbol_name,
        provider_key=provider_key,
        market=_symbol_market_code(symbol),
        summary_json=summary_json,
    )

def _compact_log_value(value: object) -> str:
    text = str(value or "").strip()
    if not text:
        return "-"
    return text.replace("\r", " ").replace("\n", " ")

def _log_yahoo_symbol_outcome(
    *,
    run_job_id: int,
    parent_job_id: int | None,
    symbol: str,
    interval: str,
    status: str,
    elapsed_seconds: float,
    download_window: "YahooDownloadWindow | None",
    series_inserted: int = 0,
    series_updated: int = 0,
    series_deleted: int = 0,
    derivative_summary: dict[str, object] | None = None,
    error_message: str = "",
    stage: str = "completed",
) -> None:
    derivative = dict(derivative_summary or {})
    logger.info(
        "行情子任务收尾: run_job={} parent_job={} symbol={} interval={} status={} stage={} "
        "download_mode={} bars_inserted={} bars_updated={} bars_deleted={} derivative_status={} "
        "derivative_rows={} elapsed={:.1f}s error={}",
        run_job_id,
        parent_job_id or 0,
        symbol,
        interval,
        status,
        stage,
        _compact_log_value(getattr(download_window, "mode", "")),
        series_inserted,
        series_updated,
        series_deleted,
        _compact_log_value(derivative.get("status")),
        int(derivative.get("rows_upserted") or 0),
        elapsed_seconds,
        _compact_log_value(error_message),
    )

def _allow_skip_yahoo_no_data(
    *,
    requested_symbol: str | None,
    requested_symbol_set: str | None,
    symbols_count: int,
    requested_via: str | None = None,
) -> bool:
    """只有显式手工单标的请求保留失败，其余批量入口允许跳过无数据标的。"""

    has_explicit_symbol = bool((requested_symbol or "").strip())
    has_symbol_set = bool((requested_symbol_set or "").strip())
    is_batch_child = _OUTER_PARENT_JOB_ID.get() is not None
    is_cli_task = str(requested_via or "").strip() == "cli-task"
    if is_batch_child or (is_cli_task and has_symbol_set):
        return True
    return not (has_explicit_symbol and not has_symbol_set and symbols_count == 1)

def _repair_yahoo_adj_close_history(
    session, *, series, bars: pd.DataFrame,
    last_local_bar_time: datetime, previous_anchor_adj_close: float | None,
) -> int:
    """下载窗口已经保存新复权价，只调整窗口之前的历史。"""
    if bars.empty or not previous_anchor_adj_close:
        return 0
    times = pd.to_datetime(bars["Date"])
    overlap = bars.loc[times == pd.Timestamp(last_local_bar_time)]
    if overlap.empty:
        return 0
    anchor_adj_close = float(overlap.iloc[-1].get("AdjClose") or 0.0)
    if anchor_adj_close <= 0:
        return 0
    return apply_yahoo_adj_close_factor_before(
        session, series=series, before=times.min().to_pydatetime(),
        factor=anchor_adj_close / float(previous_anchor_adj_close),
    )

def _sync_yahoo_market_data(
    *,
    symbol: str | None,
    interval: str,
    proxy: str | None,
    period: str | None,
    limit: int | None,
    symbol_set: str | None,
    market: str | None,
    force: bool = False,
    requested_via: str | None = None,
    on_progress: "Callable[..., None] | None" = None,
    target_specs_override: list[SymbolSpec] | None = None,
    runtime_config: MarketDataRuntimeConfig | None = None,
    skip_derivative_calculation: bool = False,
) -> dict[str, object]:
    """同步 Yahoo 行情数据。

    ``on_progress`` 回调在处理阶段变化或处理完 symbol 后调用，
    签名 ``(current_symbol, processed_count, total_count, details)``。
    Pipeline 用它把子任务进度同步到父任务的 summary_json。

    ``runtime_config`` 用于驱动下载后的指标/信号派生计算；未传入时按
    ``load_market_data_runtime_config()`` 兜底，保持与 `_run_yahoo_pipeline_workflow`
    和 `_execute_pool_derivative_recalculation_job` 使用的同一份运行时配置。
    """
    proxy_resolution = resolve_yahoo_proxy(proxy)
    effective_proxy = proxy_resolution.proxy
    normalized_interval = (interval or "1d").strip().lower() or "1d"
    effective_runtime_config = runtime_config or load_market_data_runtime_config()
    watermark_requested_interval = _single_interval_pipeline_watermark_interval(
        effective_runtime_config
    )
    with managed_session() as session:
        provider = ensure_data_provider(
            session,
            provider_key="yahoo",
            provider_name="Yahoo Finance",
            provider_type="market_data",
            transport="api",
            timezone="UTC",
            config_json={"supports_intervals": ["1d", "15m", "1m"]},
            status="active",
        )
        target_specs = (
            list(target_specs_override)
            if target_specs_override is not None
            else _resolve_yahoo_targets(session, symbol=symbol, symbol_set=symbol_set, market=market, limit=limit)
        )
        if not target_specs:
            raise ValueError("当前没有可同步的 Yahoo 标的。请显式传入 --symbol，或使用 --market / --symbol-set 载入批量目标。")
        symbols = [spec.symbol for spec in target_specs]
        allow_skip_no_data = _allow_skip_yahoo_no_data(
            requested_symbol=symbol,
            requested_symbol_set=symbol_set,
            symbols_count=len(symbols),
            requested_via=requested_via,
        )

        normalized_market = _normalize_sync_market(market)
        is_manual_request = bool(symbol) or bool(symbol_set) or bool(normalized_market)
        # 合约池 / 市场批量的子任务在 worker 中再展开时，孙/曾孙任务必须挂在
        # 顶层 batch 父任务下，详见 _OUTER_PARENT_JOB_ID 注释。
        outer_parent_job_id = _OUTER_PARENT_JOB_ID.get()
        ingestion_job = create_data_ingestion_job(
            session,
            provider=provider,
            job_type="yahoo_sync",
            requested_via=requested_via or ("manual" if is_manual_request else "api"),
            target_scope_json={"symbols": symbols, "interval": normalized_interval, "symbol_set": symbol_set or "", "market": normalized_market},
            options_json={
                "proxy_configured": bool(effective_proxy),
                "proxy_source": proxy_resolution.source,
                "period": period or "",
                "limit": limit or 0,
            },
        )
        if outer_parent_job_id is not None:
            ingestion_job.parent_job_id = outer_parent_job_id
        ingestion_job.targets_total = len(symbols)
        session.commit()

        total_inserted = 0
        total_updated = 0
        total_series_inserted = 0
        total_series_updated = 0
        total_series_deleted = 0
        processed_symbols = 0
        failed_symbols = 0
        skipped_symbols = 0
        derivative_failed_symbols = 0
        last_completed_symbol = ""
        first_error_message = ""
        first_skip_message = ""
        first_derivative_error_message = ""
        cancelled = False
        cancel_message = ""
        download_mode_counts: dict[str, int] = {}
        total_download_seconds = 0.0
        total_raw_sync_seconds = 0.0
        total_derivative_seconds = 0.0
        symbol_timings: list[dict[str, object]] = []
        active_ingestion_item: DataIngestionJobItem | None = None
        _update_yahoo_ingestion_job_progress(
            ingestion_job,
            symbols_total=len(symbols),
            symbols_processed=processed_symbols,
            current_symbol="",
            last_completed_symbol=last_completed_symbol,
            download_modes=download_mode_counts,
            derivative_failed_symbols=derivative_failed_symbols,
            skipped_symbols=skipped_symbols,
            failed_symbols=failed_symbols,
            total_series_inserted=total_series_inserted,
            total_series_updated=total_series_updated,
            total_series_deleted=total_series_deleted,
        )
        session.commit()
        try:
            for current_spec in target_specs:
                if _is_current_enqueued_market_data_job_cancel_requested():
                    cancelled = True
                    cancel_message = _current_enqueued_market_data_job_cancel_message()
                    break
                current_symbol = current_spec.symbol
                symbol_started_at = perf_counter()
                active_ingestion_item = create_data_ingestion_job_item(
                    session,
                    ingestion_job,
                    item_key=f"{current_symbol}:{normalized_interval}:raw",
                    source_symbol=current_symbol,
                    interval=normalized_interval,
                    provider=provider,
                )
                _update_yahoo_ingestion_job_progress(
                    ingestion_job,
                    symbols_total=len(symbols),
                    symbols_processed=processed_symbols,
                    current_symbol=current_symbol,
                    last_completed_symbol=last_completed_symbol,
                    download_modes=download_mode_counts,
                    derivative_failed_symbols=derivative_failed_symbols,
                    skipped_symbols=skipped_symbols,
                    failed_symbols=failed_symbols,
                    total_series_inserted=total_series_inserted,
                    total_series_updated=total_series_updated,
                    total_series_deleted=total_series_deleted,
                )
                session.commit()
                download_window: YahooDownloadWindow | None = None
                try:
                    _emit_yahoo_sync_progress(
                        on_progress,
                        current_symbol,
                        processed_symbols,
                        len(symbols),
                        phase="download",
                        stage_message=f"{current_symbol} {normalized_interval} 下载中",
                    )
                    last_local_bar_time = get_latest_local_bar_time(
                        session,
                        symbol=current_symbol,
                        provider_key=provider.provider_key,
                        interval=normalized_interval,
                        adjustment_kind="raw",
                    )
                    existing_series = get_active_market_data_series_for_symbol(
                        session,
                        symbol=current_symbol,
                        provider_key=provider.provider_key,
                        interval=normalized_interval,
                        adjustment_kind="raw",
                    )
                    series_metadata = dict(getattr(existing_series, "metadata_json", None) or {})
                    download_window = _build_yahoo_download_window(
                        interval=normalized_interval,
                        last_local_bar_time=last_local_bar_time,
                        requested_period=period,
                        force=force,
                        daily_overlap_days=effective_runtime_config.daily_overlap_calendar_days,
                        daily_action_lookback_days=effective_runtime_config.daily_action_lookback_days,
                        daily_audit_interval_days=effective_runtime_config.daily_full_audit_interval_days,
                        daily_schema_current=(series_metadata.get("yahoo_daily_schema_version") == YAHOO_DAILY_SCHEMA_VERSION),
                        last_full_audit_at=_parse_yahoo_audit_timestamp(series_metadata.get("yahoo_daily_full_audit_at")),
                    )
                    download_mode_counts[download_window.mode] = download_mode_counts.get(download_window.mode, 0) + 1
                    download_started_at = perf_counter()
                    bars = download_price_bars(
                        symbol=current_symbol,
                        interval=normalized_interval,
                        start_date=download_window.start_date,
                        end_date=download_window.end_date,
                        period=download_window.period,
                        proxy=effective_proxy,
                    )
                    download_seconds = perf_counter() - download_started_at
                    total_download_seconds += download_seconds
                    if _is_current_enqueued_market_data_job_cancel_requested():
                        cancel_message = _current_enqueued_market_data_job_cancel_message()
                        _mark_market_data_item_cancelled(
                            active_ingestion_item,
                            message=cancel_message,
                            details_extra={
                                "cancelled_after_stage": "download",
                                "derivative_calculation": {
                                    "status": "cancelled",
                                    "rows_upserted": 0,
                                    "error_message": cancel_message,
                                },
                                **download_window.to_summary(),
                            },
                        )
                        session.commit()
                        active_ingestion_item = None
                        cancelled = True
                        _log_yahoo_symbol_outcome(
                            run_job_id=int(ingestion_job.id),
                            parent_job_id=getattr(ingestion_job, "parent_job_id", None),
                            symbol=current_symbol,
                            interval=normalized_interval,
                            status="cancelled",
                            stage="download",
                            elapsed_seconds=perf_counter() - symbol_started_at,
                            download_window=download_window,
                            derivative_summary={
                                "status": "cancelled",
                                "rows_upserted": 0,
                            },
                            error_message=cancel_message,
                        )
                        break
                    raw_sync_started_at = perf_counter()
                    _emit_yahoo_sync_progress(
                        on_progress,
                        current_symbol,
                        processed_symbols,
                        len(symbols),
                        phase="raw_sync",
                        stage_message=f"{current_symbol} {normalized_interval} 入库中",
                        timing_json={"download_seconds": round(download_seconds, 3)},
                    )
                    instrument = get_or_create_instrument(session, symbol=current_symbol, name=current_spec.name)
                    alias = get_or_create_instrument_alias(
                        session,
                        instrument=instrument,
                        provider=provider,
                        source_symbol=current_symbol,
                        source_name=current_spec.name,
                        market=instrument.exchange,
                        exchange=instrument.exchange,
                        security_type=instrument.asset_type,
                        timezone=instrument.timezone,
                    )
                    series = get_or_create_market_data_series(
                        session,
                        instrument=instrument,
                        provider=provider,
                        alias=alias,
                        interval=normalized_interval,
                        market=instrument.exchange,
                        exchange=instrument.exchange,
                        adjustment_kind="raw",
                        session_type="regular",
                        price_type="trade",
                        bar_type="time",
                        timezone=instrument.timezone,
                    )
                    # 公司行动锚点与窗口替换必须读取同一个受锁定的来源版本。
                    from strategy_studio.persistence.repositories.market_data import lock_series_for_raw_write
                    lock_series_for_raw_write(session, series)
                    previous_anchor_adj_close = None
                    if normalized_interval == "1d" and last_local_bar_time is not None:
                        previous_anchor_adj_close = session.scalar(
                            select(MarketDataBar.adj_close)
                            .where(MarketDataBar.series_id == int(series.id))
                            .where(MarketDataBar.bar_time == last_local_bar_time)
                        )
                    series_inserted, series_updated, series_deleted = replace_market_data_frame_window(
                        session,
                        series=series,
                        frame=bars,
                    )
                    action_changed = upsert_yahoo_corporate_actions(session, series=series, frame=bars)
                    adjusted_history_rows = 0
                    if (
                        normalized_interval == "1d"
                        and download_window.mode == "incremental_actions"
                        and action_changed
                        and last_local_bar_time is not None
                    ):
                        adjusted_history_rows = _repair_yahoo_adj_close_history(
                            session, series=series, bars=bars,
                            last_local_bar_time=last_local_bar_time,
                            previous_anchor_adj_close=previous_anchor_adj_close,
                        )
                    if normalized_interval == "1d":
                        metadata = dict(getattr(series, "metadata_json", None) or {})
                        metadata["yahoo_daily_schema_version"] = YAHOO_DAILY_SCHEMA_VERSION
                        if download_window.mode == "full_period":
                            metadata["yahoo_daily_full_audit_at"] = datetime.now(UTC).isoformat()
                        series.metadata_json = metadata
                    raw_sync_seconds = perf_counter() - raw_sync_started_at
                    total_raw_sync_seconds += raw_sync_seconds
                    derivative_start = None if bars.empty else pd.to_datetime(bars["Date"]).min().to_pydatetime()
                    series_id = int(series.id)
                    instrument_id = int(instrument.id)
                    ingestion_item_id = int(active_ingestion_item.id)
                    ingestion_item_model = type(active_ingestion_item)
                    download_summary = download_window.to_summary()
                    pending_derivative_summary: dict[str, object] = {
                        "status": "pending",
                        "rows_upserted": 0,
                        "error_message": "",
                    }
                    active_ingestion_item.status = "succeeded"
                    active_ingestion_item.stage = "completed"
                    active_ingestion_item.instrument_id = instrument_id
                    active_ingestion_item.series_id = series_id
                    active_ingestion_item.rows_inserted = series_inserted
                    active_ingestion_item.rows_updated = series_updated
                    active_ingestion_item.completed_at = datetime.now(UTC)
                    active_ingestion_item.details_json = {
                        "provider_key": provider.provider_key,
                        "series_inserted": series_inserted,
                        "series_updated": series_updated,
                        "series_deleted": series_deleted,
                        "corporate_actions_changed": action_changed,
                        "adj_close_history_rows_adjusted": adjusted_history_rows,
                        "derivative_calculation": pending_derivative_summary,
                        "indicator_calculation": {},
                        "signal_calculation": {},
                        "timing": {
                            "download_seconds": round(download_seconds, 3),
                            "raw_sync_seconds": round(raw_sync_seconds, 3),
                            "derivative_seconds": 0.0,
                        },
                        **download_summary,
                    }
                    processed_symbols += 1
                    total_inserted += series_inserted
                    total_updated += series_updated
                    total_series_inserted += series_inserted
                    total_series_updated += series_updated
                    total_series_deleted += series_deleted
                    last_completed_symbol = current_symbol
                    if processed_symbols == 1 or processed_symbols % 10 == 0 or processed_symbols == len(symbols):
                        logger.info(
                            "Yahoo 同步进度：interval={} {}/{} symbol={} inserted={} updated={}",
                            normalized_interval, processed_symbols, len(symbols),
                            current_symbol, series_inserted, series_updated,
                        )
                    _emit_yahoo_sync_progress(
                        on_progress,
                        current_symbol,
                        processed_symbols,
                        len(symbols),
                        phase="raw_synced",
                        stage_message=(
                            f"{current_symbol} {normalized_interval} 入库完成："
                            f"新增 {series_inserted} / 更新 {series_updated}，准备计算指标信号"
                        ),
                        timing_json={
                            "download_seconds": round(download_seconds, 3),
                            "raw_sync_seconds": round(raw_sync_seconds, 3),
                        },
                    )
                    _update_yahoo_ingestion_job_progress(
                        ingestion_job,
                        symbols_total=len(symbols),
                        symbols_processed=processed_symbols,
                        current_symbol=current_symbol,
                        last_completed_symbol=last_completed_symbol,
                        download_modes=download_mode_counts,
                        derivative_failed_symbols=derivative_failed_symbols,
                        skipped_symbols=skipped_symbols,
                        failed_symbols=failed_symbols,
                        total_series_inserted=total_series_inserted,
                        total_series_updated=total_series_updated,
                        total_series_deleted=total_series_deleted,
                    )
                    if watermark_requested_interval and normalized_interval == watermark_requested_interval:
                        _mark_pipeline_symbol_processed(
                            session,
                            provider_key=provider.provider_key,
                            symbol=current_symbol,
                            symbol_name=current_spec.name,
                            requested_interval=watermark_requested_interval,
                            ingestion_job_id=int(ingestion_job.id),
                            workflow_type="raw_sync",
                        )
                    derivative_source_revision = int(series.content_revision)
                    session.commit()
                    if _is_current_enqueued_market_data_job_cancel_requested():
                        cancel_message = _current_enqueued_market_data_job_cancel_message()
                        active_ingestion_item = session.get(ingestion_item_model, ingestion_item_id)
                        if active_ingestion_item is not None:
                            _mark_market_data_item_cancelled(
                                active_ingestion_item,
                                message=cancel_message,
                                details_extra={
                                    "cancelled_after_stage": "raw_sync",
                                    "derivative_calculation": {
                                        "status": "cancelled",
                                        "rows_upserted": 0,
                                        "error_message": cancel_message,
                                    },
                                    "indicator_calculation": {},
                                    "signal_calculation": {},
                                },
                            )
                        session.commit()
                        active_ingestion_item = None
                        cancelled = True
                        _log_yahoo_symbol_outcome(
                            run_job_id=int(ingestion_job.id),
                            parent_job_id=getattr(ingestion_job, "parent_job_id", None),
                            symbol=current_symbol,
                            interval=normalized_interval,
                            status="cancelled",
                            stage="raw_sync",
                            elapsed_seconds=perf_counter() - symbol_started_at,
                            download_window=download_window,
                            series_inserted=series_inserted,
                            series_updated=series_updated,
                            series_deleted=series_deleted,
                            derivative_summary={
                                "status": "cancelled",
                                "rows_upserted": 0,
                            },
                            error_message=cancel_message,
                        )
                        break

                    derivative_summary = pending_derivative_summary
                    derivative_seconds = 0.0
                    derivative_started_at: float | None = None
                    if skip_derivative_calculation:
                        derivative_summary = {
                            "status": "skipped",
                            "series_id": series_id,
                            "mode": "full",
                            "skip_reason": "raw_only_download",
                            "rows_upserted": 0,
                            "indicator_calculation": {"status": "skipped", "rows_upserted": 0},
                            "signal_calculation": {
                                "status": "skipped",
                                "points_upserted": 0,
                                "events_upserted": 0,
                                "segments_upserted": 0,
                            },
                            "timing": {
                                "frame_seconds": 0.0,
                                "indicator_seconds": 0.0,
                                "signal_seconds": 0.0,
                            },
                        }
                        _emit_yahoo_sync_progress(
                            on_progress,
                            current_symbol,
                            processed_symbols,
                            len(symbols),
                            phase="raw_synced",
                            stage_message=f"{current_symbol} {normalized_interval} 入库完成，跳过派生计算",
                            timing_json={
                                "download_seconds": round(download_seconds, 3),
                                "raw_sync_seconds": round(raw_sync_seconds, 3),
                            },
                        )
                    else:
                        try:
                            # 行情页要求单标的与按市场批量同步都复用同一条"全量重算指标/信号"
                            # 链路，因此这里统一改为 full mode，不再按 affected_start 做增量。
                            derivative_started_at = perf_counter()
                            derivative_cache = bars.copy()
                            _emit_yahoo_sync_progress(
                                on_progress,
                                current_symbol,
                                processed_symbols,
                                len(symbols),
                                phase="derivatives",
                                stage_message=(
                                    f"{current_symbol} {normalized_interval} 计算指标/信号中 "
                                    f"(内存缓存 {len(derivative_cache)} 条K线)"
                                ),
                                timing_json={
                                    "download_seconds": round(download_seconds, 3),
                                    "raw_sync_seconds": round(raw_sync_seconds, 3),
                                    "frame_cache_seconds": 0.0,
                                },
                            )

                            def _on_derivative_progress(payload: dict[str, object]) -> None:
                                kind = str(payload.get("kind") or "").strip().lower()
                                key = str(payload.get("key") or "").strip()
                                display_name = str(payload.get("display_name") or "").strip()
                                index = int(payload.get("index") or 0)
                                total = int(payload.get("total") or 0)
                                if kind == "indicator":
                                    label = "指标"
                                elif kind == "signal":
                                    label = "信号"
                                else:
                                    label = "派生项"
                                name_suffix = f" ({display_name})" if display_name and display_name != key else ""
                                _emit_yahoo_sync_progress(
                                    on_progress,
                                    current_symbol,
                                    processed_symbols,
                                    len(symbols),
                                    phase=f"derivative_{kind}" if kind else "derivatives",
                                    stage_message=(
                                        f"{current_symbol} {normalized_interval} 计算{label} "
                                        f"{index}/{total}: {key}{name_suffix}"
                                    ),
                                    timing_json={
                                        "download_seconds": round(download_seconds, 3),
                                        "raw_sync_seconds": round(raw_sync_seconds, 3),
                                        "derivative_elapsed_seconds": round(perf_counter() - derivative_started_at, 3),
                                        "frame_rows": int(len(derivative_cache)),
                                        "frame_source": "download_memory_cache",
                                    },
                                )

                            derivative_summary = recalculate_all_derivatives_for_series_id(
                                series_id,
                                affected_start=None,
                                market_data_frame=derivative_cache,
                                expected_source_revision=derivative_source_revision,
                                on_progress=_on_derivative_progress,
                                runtime_config=effective_runtime_config,
                            )
                            derivative_seconds = perf_counter() - derivative_started_at
                            total_derivative_seconds += derivative_seconds
                        except (LeaseLostError, InterruptedError):
                            raise
                        except Exception as exc:
                            derivative_seconds = perf_counter() - derivative_started_at if derivative_started_at is not None else 0.0
                            total_derivative_seconds += derivative_seconds
                            # 派生层失败只影响指标/信号可用性，不回滚已经入库的 K 线事实数据。
                            derivative_error_message = str(exc)
                            derivative_failed_symbols += 1
                            if not first_derivative_error_message:
                                first_derivative_error_message = derivative_error_message
                            derivative_summary = {
                                "status": "failed",
                                "series_id": series_id,
                                "mode": "incremental" if derivative_start else "full",
                                "affected_start": derivative_start.isoformat(sep=" ") if derivative_start else "",
                                "rows_upserted": 0,
                                "error_message": derivative_error_message,
                            }

                    active_ingestion_item = session.get(ingestion_item_model, ingestion_item_id)
                    if active_ingestion_item is not None:
                        derivative_timing = dict(derivative_summary.get("timing") or {})
                        active_ingestion_item.details_json = {
                            **dict(active_ingestion_item.details_json or {}),
                            "derivative_calculation": derivative_summary,
                            "indicator_calculation": dict(derivative_summary.get("indicator_calculation") or {}),
                            "signal_calculation": dict(derivative_summary.get("signal_calculation") or {}),
                            "timing": {
                                "download_seconds": round(download_seconds, 3),
                                "raw_sync_seconds": round(raw_sync_seconds, 3),
                                "derivative_seconds": round(derivative_seconds, 3),
                                "derivative_frame_seconds": derivative_timing.get("frame_seconds", 0.0),
                                "indicator_seconds": derivative_timing.get("indicator_seconds", 0.0),
                                "signal_seconds": derivative_timing.get("signal_seconds", 0.0),
                                "total_seconds": round(perf_counter() - symbol_started_at, 3),
                            },
                        }
                        if str(derivative_summary.get("status") or "") == "failed":
                            active_ingestion_item.status = "partially_failed"
                            active_ingestion_item.stage = "derivatives_failed"
                            active_ingestion_item.error_message = (
                                "派生指标/信号计算失败："
                                f"{str(derivative_summary.get('error_message') or '')}"
                            )
                    _update_yahoo_ingestion_job_progress(
                        ingestion_job,
                        symbols_total=len(symbols),
                        symbols_processed=processed_symbols,
                        current_symbol=current_symbol,
                        last_completed_symbol=last_completed_symbol,
                        download_modes=download_mode_counts,
                        derivative_failed_symbols=derivative_failed_symbols,
                        skipped_symbols=skipped_symbols,
                        failed_symbols=failed_symbols,
                        total_series_inserted=total_series_inserted,
                        total_series_updated=total_series_updated,
                        total_series_deleted=total_series_deleted,
                    )
                    session.commit()
                    derivative_timing = dict(derivative_summary.get("timing") or {})
                    symbol_timings.append(
                        {
                            "symbol": current_symbol,
                            "interval": normalized_interval,
                            "download_seconds": round(download_seconds, 3),
                            "raw_sync_seconds": round(raw_sync_seconds, 3),
                            "derivative_seconds": round(derivative_seconds, 3),
                            "derivative_frame_seconds": derivative_timing.get("frame_seconds", 0.0),
                            "indicator_seconds": derivative_timing.get("indicator_seconds", 0.0),
                            "signal_seconds": derivative_timing.get("signal_seconds", 0.0),
                            "frame_source": str(derivative_summary.get("frame_source") or ""),
                            "frame_rows": int(derivative_summary.get("frame_rows") or 0),
                            "total_seconds": round(perf_counter() - symbol_started_at, 3),
                            "bars_inserted": series_inserted,
                            "bars_updated": series_updated,
                            "bars_deleted": series_deleted,
                            "derivative_rows_upserted": int(derivative_summary.get("rows_upserted") or 0),
                        }
                    )
                    _emit_yahoo_sync_progress(
                        on_progress,
                        current_symbol,
                        processed_symbols,
                        len(symbols),
                        phase="completed",
                        stage_message=(
                            f"{current_symbol} {normalized_interval} 完成：下载 {download_seconds:.1f}s，"
                            f"入库 {raw_sync_seconds:.1f}s，计算 {derivative_seconds:.1f}s"
                        ),
                        timing_json=symbol_timings[-1],
                    )
                    _log_yahoo_symbol_outcome(
                        run_job_id=int(ingestion_job.id),
                        parent_job_id=getattr(ingestion_job, "parent_job_id", None),
                        symbol=current_symbol,
                        interval=normalized_interval,
                        status=str(active_ingestion_item.status if active_ingestion_item is not None else "succeeded"),
                        stage=str(active_ingestion_item.stage if active_ingestion_item is not None else "completed"),
                        elapsed_seconds=perf_counter() - symbol_started_at,
                        download_window=download_window,
                        series_inserted=series_inserted,
                        series_updated=series_updated,
                        series_deleted=series_deleted,
                        derivative_summary=derivative_summary,
                        error_message=str(active_ingestion_item.error_message if active_ingestion_item is not None else ""),
                    )
                    active_ingestion_item = None
                except (LeaseLostError, InterruptedError):
                    raise
                except Exception as exc:
                    session.rollback()
                    active_ingestion_item = session.get(type(active_ingestion_item), active_ingestion_item.id)
                    if (
                        isinstance(exc, YahooDownloadError)
                        and exc.no_data
                        and exc.skippable
                        and allow_skip_no_data
                    ):
                        if active_ingestion_item is not None:
                            active_ingestion_item.status = "skipped"
                            active_ingestion_item.stage = "skipped"
                            active_ingestion_item.error_message = str(exc)
                            active_ingestion_item.completed_at = datetime.now(UTC)
                            active_ingestion_item.details_json = {
                                **dict(active_ingestion_item.details_json or {}),
                                "skip_reason_code": exc.code,
                                "skip_reason_message": str(exc),
                                **(download_window.to_summary() if download_window is not None else {}),
                            }
                        skipped_symbols += 1
                        processed_symbols += 1
                        last_completed_symbol = current_symbol
                        if not first_skip_message:
                            first_skip_message = str(exc)
                        if on_progress is not None:
                            try:
                                on_progress(current_symbol, processed_symbols, len(symbols))
                            except (LeaseLostError, InterruptedError):
                                raise
                            except Exception:
                                pass
                        _update_yahoo_ingestion_job_progress(
                            ingestion_job,
                            symbols_total=len(symbols),
                            symbols_processed=processed_symbols,
                            current_symbol=current_symbol,
                            last_completed_symbol=last_completed_symbol,
                            download_modes=download_mode_counts,
                            derivative_failed_symbols=derivative_failed_symbols,
                            skipped_symbols=skipped_symbols,
                            failed_symbols=failed_symbols,
                            total_series_inserted=total_series_inserted,
                            total_series_updated=total_series_updated,
                            total_series_deleted=total_series_deleted,
                        )
                        session.commit()
                        _log_yahoo_symbol_outcome(
                            run_job_id=int(ingestion_job.id),
                            parent_job_id=getattr(ingestion_job, "parent_job_id", None),
                            symbol=current_symbol,
                            interval=normalized_interval,
                            status="skipped",
                            stage="skipped",
                            elapsed_seconds=perf_counter() - symbol_started_at,
                            download_window=download_window,
                            derivative_summary={"status": "skipped", "rows_upserted": 0},
                            error_message=str(exc),
                        )
                        active_ingestion_item = None
                        continue
                    if active_ingestion_item is not None:
                        active_ingestion_item.status = "failed"
                        active_ingestion_item.stage = "failed"
                        active_ingestion_item.error_message = str(exc)
                        active_ingestion_item.completed_at = datetime.now(UTC)
                        if download_window is not None:
                            active_ingestion_item.details_json = {
                                **dict(active_ingestion_item.details_json or {}),
                                "failure_code": exc.code if isinstance(exc, YahooDownloadError) else "download_failed",
                                **download_window.to_summary(),
                            }
                    if not first_error_message:
                        first_error_message = str(exc)
                    failed_symbols += 1
                    processed_symbols += 1
                    last_completed_symbol = current_symbol
                    if on_progress is not None:
                        try:
                            on_progress(current_symbol, processed_symbols, len(symbols))
                        except (LeaseLostError, InterruptedError):
                            raise
                        except Exception:
                            pass
                    _update_yahoo_ingestion_job_progress(
                        ingestion_job,
                        symbols_total=len(symbols),
                        symbols_processed=processed_symbols,
                        current_symbol=current_symbol,
                        last_completed_symbol=last_completed_symbol,
                        download_modes=download_mode_counts,
                        derivative_failed_symbols=derivative_failed_symbols,
                        skipped_symbols=skipped_symbols,
                        failed_symbols=failed_symbols,
                        total_series_inserted=total_series_inserted,
                        total_series_updated=total_series_updated,
                        total_series_deleted=total_series_deleted,
                    )
                    session.commit()
                    _log_yahoo_symbol_outcome(
                        run_job_id=int(ingestion_job.id),
                        parent_job_id=getattr(ingestion_job, "parent_job_id", None),
                        symbol=current_symbol,
                        interval=normalized_interval,
                        status="failed",
                        stage="failed",
                        elapsed_seconds=perf_counter() - symbol_started_at,
                        download_window=download_window,
                        derivative_summary={"status": "failed", "rows_upserted": 0},
                        error_message=str(exc),
                    )
                    active_ingestion_item = None

            ingestion_job = session.get(type(ingestion_job), ingestion_job.id)
            if ingestion_job is None:
                raise RuntimeError("统一导入任务记录丢失。")

            ingestion_job.targets_completed = processed_symbols
            ingestion_job.rows_inserted = total_series_inserted
            ingestion_job.rows_updated = total_series_updated
            ingestion_job.error_count = failed_symbols + derivative_failed_symbols
            _update_yahoo_ingestion_job_progress(
                ingestion_job,
                symbols_total=len(symbols),
                symbols_processed=processed_symbols,
                current_symbol="",
                last_completed_symbol=last_completed_symbol,
                download_modes=download_mode_counts,
                derivative_failed_symbols=derivative_failed_symbols,
                skipped_symbols=skipped_symbols,
                failed_symbols=failed_symbols,
                total_series_inserted=total_series_inserted,
                total_series_updated=total_series_updated,
                total_series_deleted=total_series_deleted,
                clear_current_symbol=True,
            )
            ingestion_job.summary_json = {
                **dict(ingestion_job.summary_json or {}),
                "market_data_bars": {
                    "inserted": total_series_inserted,
                    "updated": total_series_updated,
                    "deleted": total_series_deleted,
                },
                "symbols_total": len(symbols),
                "symbols_processed": processed_symbols,
                "symbols_remaining": max(0, len(symbols) - processed_symbols),
                "symbols_failed": failed_symbols,
                "symbols_skipped": skipped_symbols,
                "derivative_failed": derivative_failed_symbols,
                "first_derivative_error": first_derivative_error_message,
                "download_modes": download_mode_counts,
                "timing": {
                    "download_seconds": round(total_download_seconds, 3),
                    "raw_sync_seconds": round(total_raw_sync_seconds, 3),
                    "derivative_seconds": round(total_derivative_seconds, 3),
                    "total_seconds": round(total_download_seconds + total_raw_sync_seconds + total_derivative_seconds, 3),
                },
                "symbol_timings": symbol_timings[:200],
            }
            ingestion_job.completed_at = datetime.now(UTC)
            if cancelled:
                ingestion_job.status = "cancelled"
                ingestion_job.error_message = cancel_message
            elif failed_symbols == len(symbols):
                ingestion_job.status = "failed"
                ingestion_job.error_message = f"本次 Yahoo 同步全部失败。首个错误：{first_error_message}" if first_error_message else "本次 Yahoo 同步全部失败。"
            elif skipped_symbols == len(symbols):
                ingestion_job.status = "skipped"
                ingestion_job.error_message = first_skip_message or "本次 Yahoo 同步目标均无可下载的分钟线数据。"
            elif failed_symbols:
                ingestion_job.status = "partially_failed"
                ingestion_job.error_message = (
                    f"本次 Yahoo 同步有 {failed_symbols} 个标的失败。首个错误：{first_error_message}"
                    if first_error_message
                    else f"本次 Yahoo 同步有 {failed_symbols} 个标的失败。"
                )
            elif derivative_failed_symbols:
                ingestion_job.status = "partially_failed"
                ingestion_job.error_message = (
                    f"K 线已入库，但有 {derivative_failed_symbols} 个标的的指标/信号派生失败。"
                    f"首个错误：{first_derivative_error_message}"
                    if first_derivative_error_message
                    else f"K 线已入库，但有 {derivative_failed_symbols} 个标的的指标/信号派生失败。"
                )
            else:
                ingestion_job.status = "succeeded" if total_series_inserted or total_series_updated or total_series_deleted else "completed"
            session.commit()
            logger.info(
                "Yahoo 同步收尾: run_job={} parent_job={} interval={} status={} symbols_total={} processed={} "
                "skipped={} failed={} derivative_failed={} bars_inserted={} bars_updated={} bars_deleted={} "
                "download_modes={} elapsed={}s download={:.1f}s raw_sync={:.1f}s derivatives={:.1f}s first_error={}",
                ingestion_job.id,
                getattr(ingestion_job, "parent_job_id", None) or 0,
                normalized_interval,
                ingestion_job.status,
                len(symbols),
                processed_symbols,
                skipped_symbols,
                failed_symbols,
                derivative_failed_symbols,
                total_series_inserted,
                total_series_updated,
                total_series_deleted,
                dict(download_mode_counts),
                _seconds_since(getattr(ingestion_job, "started_at", None)),
                total_download_seconds,
                total_raw_sync_seconds,
                total_derivative_seconds,
                _compact_log_value(ingestion_job.error_message),
            )

            return {
                "provider": provider.provider_key,
                "run_id": ingestion_job.id,
                "ingestion_job_id": ingestion_job.id,
                "interval": normalized_interval,
                "symbols_count": len(symbols),
                "bars_inserted": total_inserted,
                "bars_updated": total_updated,
                "series_bars_inserted": total_series_inserted,
                "series_bars_updated": total_series_updated,
                "series_bars_deleted": total_series_deleted,
                "symbol_set": symbol_set or "",
                "market": normalized_market,
                "proxy_source": proxy_resolution.source,
                "error_message": ingestion_job.error_message,
                "status": ingestion_job.status,
                "timing": {
                    "download_seconds": round(total_download_seconds, 3),
                    "raw_sync_seconds": round(total_raw_sync_seconds, 3),
                    "derivative_seconds": round(total_derivative_seconds, 3),
                    "total_seconds": round(total_download_seconds + total_raw_sync_seconds + total_derivative_seconds, 3),
                },
                "symbol_timings": symbol_timings[:200],
            }
        except (LeaseLostError, InterruptedError):
            raise
        except Exception as exc:
            session.rollback()
            runtime_error = f"Yahoo 同步异常中断：{exc}"
            ingestion_job = session.get(type(ingestion_job), ingestion_job.id)
            if ingestion_job is not None:
                ingestion_job.completed_at = datetime.now(UTC)
                ingestion_job.status = "failed"
                ingestion_job.error_count = max(1, int(ingestion_job.error_count or 0))
                ingestion_job.error_message = runtime_error
                ingestion_job.summary_json = {
                    **dict(ingestion_job.summary_json or {}),
                    "runtime_failure": True,
                    "runtime_failure_message": runtime_error,
                }
            if active_ingestion_item is not None:
                active_ingestion_item = session.get(type(active_ingestion_item), active_ingestion_item.id)
                if active_ingestion_item is not None and active_ingestion_item.status in _ACTIVE_MARKET_DATA_ITEM_STATUSES:
                    active_ingestion_item.status = "failed"
                    active_ingestion_item.stage = "failed"
                    active_ingestion_item.error_message = runtime_error
                    active_ingestion_item.completed_at = datetime.now(UTC)
            session.commit()
            raise
