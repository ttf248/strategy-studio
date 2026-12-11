from __future__ import annotations

from typing import Callable

'行情派生的有界分片计算和批量持久化。'

import gc
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from time import perf_counter
from types import SimpleNamespace
import pandas as pd
from sqlalchemy import and_, or_, select
from strategy_studio.persistence.models import DataIngestionJob, DataProvider, Instrument, MarketDataBar, MarketDataSeries
from strategy_studio.persistence.session import managed_session
from strategy_studio.domains.market_data.derivatives import _derivative_freshness_summary, _is_derivative_fresh, build_incremental_derivative_plans, calculate_derivative_payload_for_series, list_fresh_derivative_series_ids, persist_calculated_derivatives_for_series, validate_incremental_derivative_capabilities
from strategy_studio.domains.market_data.runtime_config import MarketDataRuntimeConfig
from strategy_studio.domains.market_data.source_guard import DerivativeSourceConflict, lock_derivative_sources
from strategy_studio.persistence.repositories.job_leases import LeaseLostError, submit_with_lease

POOL_DERIVATIVE_COMMIT_BATCH_SIZE = 25

def _load_pool_derivative_frames(
    session,
    *,
    symbols: list[str],
    interval: str,
    runtime_config: MarketDataRuntimeConfig | None = None,
    force_full_recalculation: bool = False,
    skip_series_ids: set[int] | None = None,
) -> tuple[list[tuple[str, MarketDataSeries, pd.DataFrame]], list[str]]:
    """加载指定周期 K 线；可增量的序列只读取精确重算后缀。"""

    normalized_symbols = [str(symbol).strip().upper() for symbol in symbols if str(symbol).strip()]
    series_rows = session.execute(
        select(MarketDataSeries, Instrument.symbol.label("instrument_symbol"))
        .join(Instrument, Instrument.id == MarketDataSeries.instrument_id)
        .join(DataProvider, DataProvider.id == MarketDataSeries.provider_id)
        .where(DataProvider.provider_key == "yahoo")
        .where(MarketDataSeries.interval == interval)
        .where(MarketDataSeries.adjustment_kind == "raw")
        .where(MarketDataSeries.is_active.is_(True))
        .where(Instrument.symbol.in_(normalized_symbols))
        .order_by(Instrument.symbol, MarketDataSeries.id)
    ).all()
    series_by_symbol: dict[str, MarketDataSeries] = {}
    duplicate_symbols: set[str] = set()
    for series, raw_symbol in series_rows:
        symbol = str(raw_symbol).strip().upper()
        if symbol in series_by_symbol:
            duplicate_symbols.add(symbol)
            continue
        series_by_symbol[symbol] = series
    for symbol in duplicate_symbols:
        series_by_symbol.pop(symbol, None)

    skipped_series = {
        symbol: series for symbol, series in series_by_symbol.items()
        if int(series.id) in (skip_series_ids or set())
    }
    series_by_symbol = {symbol: series for symbol, series in series_by_symbol.items() if symbol not in skipped_series}

    series_ids = [int(series.id) for series in series_by_symbol.values()]
    plans_by_series = build_incremental_derivative_plans(
        session, series=list(series_by_symbol.values()), runtime_config=runtime_config,
        force_full=force_full_recalculation,
    )
    for series in series_by_symbol.values():
        plan = plans_by_series[int(series.id)]
        # 临时属性只在当前加载 session 内使用，不参与 ORM 持久化。
        setattr(series, "_derivative_plan", plan)
    frames_by_series: dict[int, pd.DataFrame] = {}
    if series_ids:
        full_series_ids = [
            series_id for series_id, plan in plans_by_series.items()
            if plan.get("load_start") is None
        ]
        range_conditions = [
            and_(
                MarketDataBar.series_id == series_id,
                MarketDataBar.bar_time >= plan["load_start"],
            )
            for series_id, plan in plans_by_series.items()
            if plan.get("load_start") is not None
        ]
        bar_scope = or_(MarketDataBar.series_id.in_(full_series_ids), *range_conditions)
        bar_rows = session.execute(
            select(
                MarketDataBar.series_id,
                MarketDataBar.bar_time,
                MarketDataBar.open,
                MarketDataBar.high,
                MarketDataBar.low,
                MarketDataBar.close,
                MarketDataBar.adj_close,
                MarketDataBar.volume,
            )
            .where(bar_scope)
            .order_by(MarketDataBar.series_id, MarketDataBar.bar_time)
            .execution_options(stream_results=True, yield_per=10_000)
        )
        current_series_id: int | None = None
        current_rows: list[tuple[object, ...]] = []

        def _flush_current_frame() -> None:
            if current_series_id is None or not current_rows:
                return
            frames_by_series[current_series_id] = pd.DataFrame.from_records(
                current_rows,
                columns=("Date", "Open", "High", "Low", "Close", "AdjClose", "Volume"),
            )

        for row in bar_rows:
            row_series_id = int(row.series_id)
            if current_series_id is not None and row_series_id != current_series_id:
                _flush_current_frame()
                current_rows = []
            current_series_id = row_series_id
            current_rows.append(
                (
                    row.bar_time,
                    row.open,
                    row.high,
                    row.low,
                    row.close,
                    row.adj_close if row.adj_close is not None else row.close,
                    row.volume,
                )
            )
        _flush_current_frame()

    loaded: list[tuple[str, MarketDataSeries, pd.DataFrame]] = []
    missing: list[str] = []
    for symbol in normalized_symbols:
        if symbol in skipped_series:
            # 调用方在计算前识别新鲜序列；不读取它的 K 线或规划增量。
            loaded.append((symbol, skipped_series[symbol], pd.DataFrame()))
            continue
        series = series_by_symbol.get(symbol)
        frame = frames_by_series.get(int(series.id)) if series is not None else None
        if series is None or frame is None or frame.empty:
            missing.append(symbol)
            continue
        loaded.append((symbol, series, frame))
    return loaded, missing

def _publish_pool_derivative_progress(
    job_id: int,
    *,
    pool_key: str,
    pool_name: str,
    symbols_total: int,
    symbols_processed: int,
    failed: int,
    current_symbol: str,
) -> None:
    """按批次发布进度，避免每个标的单独提交一次任务状态。"""

    with managed_session() as progress_session:
        job = progress_session.get(DataIngestionJob, job_id)
        if job is None:
            return
        job.targets_total = symbols_total
        job.targets_completed = symbols_processed
        job.summary_json = {
            **dict(job.summary_json or {}),
            "worker_stage": "derivatives_pool",
            "source_pool_key": pool_key,
            "source_pool_name": pool_name,
            "symbols_total": symbols_total,
            "symbols_processed": symbols_processed,
            "symbols_derivative_failed": failed,
            "derivative_failed": failed,
            "current_symbol": current_symbol,
            "stage_message": (
                f"内存批量计算指标/信号/闭环 {symbols_processed}/{symbols_total}，"
                f"当前 {current_symbol}，失败 {failed}"
            ),
        }
        progress_session.commit()

def _calculate_symbol_derivative_batch(
    symbol: str,
    *,
    interval_payloads: list[tuple[str, dict[str, object], pd.DataFrame]],
    runtime_config: MarketDataRuntimeConfig,
    cancel_event: "threading.Event | None" = None,
) -> dict[str, object]:
    """在线程中完成单个 symbol 的全部周期派生计算，不触碰数据库会话。"""

    if cancel_event is not None and cancel_event.is_set():
        raise KeyboardInterrupt("用户取消")
    started_at = perf_counter()
    computed_intervals: list[dict[str, object]] = []
    indicator_seconds = 0.0
    signal_seconds = 0.0
    # 逐 key 累计耗时，跨多 interval 合并到同一 key 桶，便于上层日志按信号拆分展示。
    indicator_seconds_by_key: dict[str, float] = {}
    signal_seconds_by_key: dict[str, float] = {}
    frame_rows = 0
    for interval, series_ref, frame in interval_payloads:
        if cancel_event is not None and cancel_event.is_set():
            raise KeyboardInterrupt("用户取消")
        # frame 由 _load_pool_derivative_frames 按 series_id 新建、调用方独占，
        # 因此无需再 copy：normalize_ohlcv_frame_for_calculation 在 Date 已是
        # naive datetime64 时也会跳过 copy，沿途少一次整帧内存复制。
        calculation_payload = calculate_derivative_payload_for_series(
            series=SimpleNamespace(id=int(series_ref["series_id"]), interval=interval),
            runtime_config=runtime_config,
            market_data_frame=frame,
            ema_seed_by_span={
                int(span): float(value)
                for span, value in dict(series_ref.get("ema_seed_by_span") or {}).items()
            },
        )
        timing = dict(calculation_payload.get("timing") or {})
        indicator_seconds += float(timing.get("indicator_seconds") or 0.0)
        signal_seconds += float(timing.get("signal_seconds") or 0.0)
        for key, value in dict(timing.get("indicator_seconds_by_key") or {}).items():
            indicator_seconds_by_key[key] = indicator_seconds_by_key.get(key, 0.0) + float(value or 0.0)
        for key, value in dict(timing.get("signal_seconds_by_key") or {}).items():
            signal_seconds_by_key[key] = signal_seconds_by_key.get(key, 0.0) + float(value or 0.0)
        frame_rows += int(len(frame))
        computed_intervals.append(
            {
                "interval": interval,
                "series_id": int(series_ref["series_id"]),
                "calculation_payload": calculation_payload,
                # 新鲜度摘要在预加载 session 中生成，并在成功提交后才写入水位。
                # 这样批量路径与单序列重算使用相同的「K 线 + 运行时配置」契约。
                "freshness_summary": dict(series_ref.get("freshness_summary") or {}),
                "affected_start": series_ref.get("affected_start"),
                "skip_unchanged_read_model_rebuild": bool(
                    series_ref.get("skip_unchanged_read_model_rebuild")
                ),
            }
        )
    total_seconds = perf_counter() - started_at
    return {
        "symbol": symbol,
        "computed_intervals": computed_intervals,
        "frame_rows": frame_rows,
        "timing": {
            "indicator_seconds": round(indicator_seconds, 3),
            "signal_seconds": round(signal_seconds, 3),
            "total_seconds": round(total_seconds, 3),
            "indicator_seconds_by_key": {
                key: round(value, 3) for key, value in indicator_seconds_by_key.items()
            },
            "signal_seconds_by_key": {
                key: round(value, 3) for key, value in signal_seconds_by_key.items()
            },
        },
    }

def _persist_pool_derivative_bucket(
    *,
    bucket_id: int,
    bucket_symbols: list[str],
    successful_payloads: dict[str, dict[str, object]],
    runtime_config: MarketDataRuntimeConfig,
    cancel_event: "threading.Event | None" = None,
) -> dict[str, object]:
    """版本冲突只允许整桶重新读取计算一次，绝不重用失效 payload。"""
    payloads = successful_payloads
    for attempt in range(2):
        if cancel_event is not None and cancel_event.is_set():
            raise KeyboardInterrupt("用户取消")
        try:
            if attempt:
                payloads = _reload_derivative_bucket(
                    bucket_symbols, runtime_config=runtime_config, cancel_event=cancel_event,
                )
            if cancel_event is not None and cancel_event.is_set():
                raise KeyboardInterrupt("用户取消")
            result = _persist_pool_derivative_bucket_once(
                bucket_id=bucket_id, bucket_symbols=bucket_symbols, successful_payloads=payloads,
            )
            result["source_conflict_retries"] = attempt
            return result
        except DerivativeSourceConflict as exc:
            if not attempt:
                continue
            message = str(exc)
        except LeaseLostError:
            raise
        except Exception as exc:
            message = str(exc)
        return {
            "bucket_id": bucket_id, "rows_upserted": 0, "persisted_symbols": 0,
            "read_model_rebuilds_skipped": 0,
            "failed_symbols": [(symbol, message) for symbol in bucket_symbols],
            "source_conflict_retries": attempt,
        }
    raise AssertionError("unreachable")


def _reload_derivative_bucket(
    symbols: list[str], *, runtime_config: MarketDataRuntimeConfig,
    cancel_event: "threading.Event | None" = None,
) -> dict[str, dict[str, object]]:
    """冲突事务已关闭；从新会话完整读取本桶数据并全量重算。"""
    frames: dict[str, list[tuple[str, dict[str, object], pd.DataFrame]]] = {symbol: [] for symbol in symbols}
    with managed_session() as session:
        for interval in runtime_config.download_intervals:
            loaded, missing = _load_pool_derivative_frames(
                session, symbols=symbols, interval=interval, runtime_config=runtime_config,
                force_full_recalculation=True,
            )
            if missing:
                raise ValueError(f"版本冲突重算缺少行情：{', '.join(missing)} [{interval}]")
            for symbol, series, frame in loaded:
                frames[symbol].append((interval, {
                    "series_id": int(series.id), "interval": interval,
                    "freshness_summary": _derivative_freshness_summary(series=series, runtime_config=runtime_config),
                    "affected_start": None, "ema_seed_by_span": {},
                    "skip_unchanged_read_model_rebuild": False,
                }, frame))
    return {
        symbol: _calculate_symbol_derivative_batch(
            symbol, interval_payloads=frames[symbol], runtime_config=runtime_config, cancel_event=cancel_event,
        )
        for symbol in symbols
    }


def _persist_pool_derivative_bucket_once(
    *,
    bucket_id: int,
    bucket_symbols: list[str],
    successful_payloads: dict[str, dict[str, object]],
) -> dict[str, object]:
    """单桶并发 persist：在调用线程内独占 session，整桶一次 commit。

    任何 persist/commit 异常都会让 SQLAlchemy 进入 aborted 状态，因此
    出错时立刻把整桶的 symbol 标记为 persist 失败并返回，由调用方汇总
    到 ``persist_failed``。这样不会把单 symbol 失败扩散成全局失败，
    也不需要为每 symbol 单独 commit（避免 WAL fsync 高代价）。helper
    内不吞掉 ``KeyboardInterrupt``，保留用户取消信号的传播路径。
    """

    started_at = perf_counter()
    persisted_rows = 0
    persisted_symbols_count = 0
    read_model_rebuilds_skipped = 0
    indicator_persist_seconds = 0.0
    signal_persist_seconds = 0.0
    read_model_rebuild_seconds = 0.0
    failed: list[tuple[str, str]] = []
    try:
        with managed_session() as session:
            revisions: dict[int, int] = {}
            for symbol in bucket_symbols:
                for interval_payload in successful_payloads[symbol].get("computed_intervals") or []:
                    summary = dict(interval_payload.get("freshness_summary") or {})
                    sid = int(interval_payload["series_id"])
                    revision = int(summary.get("source_revision") or 0)
                    if sid in revisions and revisions[sid] != revision:
                        raise DerivativeSourceConflict(f"同桶来源版本不一致：series_id={sid}")
                    revisions[sid] = revision
            source_guard = lock_derivative_sources(session, revisions)
            for symbol in bucket_symbols:
                payload = successful_payloads.get(symbol)
                if payload is None:
                    continue
                for interval_payload in payload.get("computed_intervals") or []:
                    if not isinstance(interval_payload, dict):
                        continue
                    series_id = int(interval_payload.get("series_id") or 0)
                    # 不再 session.get(MarketDataSeries, series_id)：persist 阶段只读
                    # series.id 与 series.interval，传 SimpleNamespace 即可，省掉一次往返。
                    series = SimpleNamespace(
                        id=series_id,
                        interval=str(interval_payload.get("interval") or ""),
                    )
                    persist_summary = persist_calculated_derivatives_for_series(
                        session,
                        series=series,
                        calculation_payload=dict(interval_payload.get("calculation_payload") or {}),
                        affected_start=(
                            interval_payload.get("affected_start")
                            if isinstance(interval_payload.get("affected_start"), datetime)
                            else None
                        ),
                        freshness_summary=dict(interval_payload.get("freshness_summary") or {}),
                        source_guard=source_guard,
                        skip_unchanged_read_model_rebuild=bool(
                            interval_payload.get("skip_unchanged_read_model_rebuild")
                        ),
                    )
                    persisted_rows += int(persist_summary.get("rows_upserted") or 0)
                    read_model_rebuilds_skipped += int(bool(
                        dict(persist_summary.get("signal_calculation") or {}).get(
                            "read_model_rebuild_skipped"
                        )
                    ))
                    persist_timing = dict(persist_summary.get("timing") or {})
                    indicator_persist_seconds += float(persist_timing.get("indicator_persist_seconds") or 0.0)
                    signal_persist_seconds += float(persist_timing.get("signal_persist_seconds") or 0.0)
                    read_model_rebuild_seconds += float(persist_timing.get("read_model_rebuild_seconds") or 0.0)
                persisted_symbols_count += 1
            session.commit()
    except (KeyboardInterrupt, DerivativeSourceConflict, LeaseLostError):
        raise
    except Exception as exc:
        # commit 失败时整桶 rollback：所有桶内 symbol 视作 persist 失败。
        failed = [(symbol, str(exc)) for symbol in bucket_symbols]
        persisted_rows = 0
        persisted_symbols_count = 0
    return {
        "bucket_id": bucket_id,
        "rows_upserted": persisted_rows,
        "persisted_symbols": persisted_symbols_count,
        "read_model_rebuilds_skipped": read_model_rebuilds_skipped,
        "failed_symbols": failed,
        "elapsed_seconds": round(perf_counter() - started_at, 3),
        "timing": {
            "indicator_persist_seconds": round(indicator_persist_seconds, 3),
            "signal_persist_seconds": round(signal_persist_seconds, 3),
            "read_model_rebuild_seconds": round(read_model_rebuild_seconds, 3),
        },
    }

def _load_pool_derivative_series_metadata(
    session,
    *,
    symbols: list[str],
    intervals: list[str],
) -> tuple[dict[str, list[object]], dict[str, list[str]]]:
    """Load series identities/revisions without touching ``market_data_bars``."""

    normalized_symbols = [str(item).strip().upper() for item in symbols if str(item).strip()]
    rows = session.execute(
        select(MarketDataSeries, Instrument.symbol.label("instrument_symbol"))
        .join(Instrument, Instrument.id == MarketDataSeries.instrument_id)
        .join(DataProvider, DataProvider.id == MarketDataSeries.provider_id)
        .where(DataProvider.provider_key == "yahoo")
        .where(MarketDataSeries.interval.in_(intervals))
        .where(MarketDataSeries.adjustment_kind == "raw")
        .where(MarketDataSeries.is_active.is_(True))
        .where(Instrument.symbol.in_(normalized_symbols))
        .order_by(Instrument.symbol, MarketDataSeries.interval, MarketDataSeries.id)
    ).all()
    by_symbol_interval: dict[tuple[str, str], object] = {}
    duplicates: set[tuple[str, str]] = set()
    for series, raw_symbol in rows:
        key = (str(raw_symbol).strip().upper(), str(series.interval))
        if key in by_symbol_interval:
            duplicates.add(key)
            continue
        # managed_session 会在退出时 commit 并过期 ORM 属性；规划结果必须是
        # session 外可安全读取的值快照，不能泄漏 ORM 实例。
        by_symbol_interval[key] = SimpleNamespace(
            id=int(series.id),
            interval=str(series.interval),
            content_revision=max(1, int(series.content_revision or 1)),
            content_dirty_from=series.content_dirty_from,
            content_change_kind=str(series.content_change_kind or "bootstrap"),
        )
    for key in duplicates:
        by_symbol_interval.pop(key, None)

    series_by_symbol: dict[str, list[object]] = {}
    missing_by_symbol: dict[str, list[str]] = {}
    for symbol in normalized_symbols:
        matched: list[object] = []
        missing: list[str] = []
        for interval in intervals:
            series = by_symbol_interval.get((symbol, interval))
            if series is None:
                missing.append(interval)
            else:
                matched.append(series)
        if matched:
            series_by_symbol[symbol] = matched
        if missing:
            missing_by_symbol[symbol] = missing
    return series_by_symbol, missing_by_symbol

def _merge_pool_derivative_chunk_results(
    *,
    symbols: list[str],
    pool_key: str,
    pool_name: str,
    chunk_results: list[dict[str, object]],
    skipped_fresh: int,
    missing_failures: list[str],
    total_elapsed: float,
    planning_seconds: float,
    download_skipped_by_watermark: bool,
) -> dict[str, object]:
    # 单个计算分片被取消或测试替身提前返回时可能没有摘要；它不应破坏已完成分片的汇总。
    chunk_results = [item for item in chunk_results if isinstance(item, dict)]
    timing_keys = (
        "frame_seconds",
        "indicator_seconds",
        "signal_seconds",
        "bulk_load_seconds",
        "persist_seconds",
        "indicator_persist_seconds",
        "signal_persist_seconds",
        "read_model_rebuild_seconds",
    )
    timing: dict[str, object] = {
        key: round(sum(float(dict(item.get("timing") or {}).get(key) or 0.0) for item in chunk_results), 3)
        for key in timing_keys
    }
    timing["planning_seconds"] = round(planning_seconds, 3)
    timing["derivative_seconds"] = round(total_elapsed, 3)
    for map_key in ("indicator_seconds_by_key", "signal_seconds_by_key"):
        merged: dict[str, float] = {}
        for item in chunk_results:
            for key, value in dict(dict(item.get("timing") or {}).get(map_key) or {}).items():
                merged[str(key)] = merged.get(str(key), 0.0) + float(value or 0.0)
        timing[map_key] = {key: round(value, 3) for key, value in merged.items()}

    failed_symbols = list(missing_failures)
    for item in chunk_results:
        failed_symbols.extend(str(value) for value in item.get("failed_symbols") or [])
    failed_count = len(missing_failures) + sum(
        int(item.get("symbols_derivative_failed") or 0) for item in chunk_results
    )
    recalculated = sum(int(item.get("symbols_derivatives_recalculated") or 0) for item in chunk_results)
    return {
        "status": "succeeded" if failed_count == 0 else "partially_failed",
        "symbols_total": len(symbols),
        "symbols_processed": len(symbols),
        "symbols_derivatives_recalculated": recalculated,
        "symbols_calculation_attempted": sum(
            int(item.get("symbols_calculation_attempted") or 0) for item in chunk_results
        ),
        "symbols_derivatives_incremental": sum(
            int(item.get("symbols_derivatives_incremental") or 0) for item in chunk_results
        ),
        "symbols_derivatives_full_rebuild": sum(
            int(item.get("symbols_derivatives_full_rebuild") or 0) for item in chunk_results
        ),
        "symbols_derivatives_skipped_fresh": skipped_fresh,
        "symbols_download_skipped_by_watermark": len(symbols) if download_skipped_by_watermark else 0,
        "download_skipped_symbols_by_watermark": symbols[:100] if download_skipped_by_watermark else [],
        "symbols_derivative_failed": failed_count,
        "derivative_failed": failed_count,
        "failed_symbols": failed_symbols[:100],
        "source_pool_key": pool_key,
        "source_pool_name": pool_name,
        "pool_batch_size": max([int(item.get("pool_batch_size") or 0) for item in chunk_results] or [0]),
        "market_data_read_queries": sum(int(item.get("market_data_read_queries") or 0) for item in chunk_results),
        "derivative_commit_transactions": sum(
            int(item.get("derivative_commit_transactions") or 0) for item in chunk_results
        ),
        "read_model_rebuilds_skipped": sum(
            int(item.get("read_model_rebuilds_skipped") or 0) for item in chunk_results
        ),
        "progress_update_transactions": sum(
            int(item.get("progress_update_transactions") or 0) for item in chunk_results
        ),
        "timing": timing,
        "symbol_timings": [row for item in chunk_results for row in item.get("symbol_timings") or []],
        "rows_upserted": sum(int(item.get("rows_upserted") or 0) for item in chunk_results),
        "symbols_persisted": sum(int(item.get("symbols_persisted") or 0) for item in chunk_results),
        "symbols_persist_completed": sum(
            int(item.get("symbols_persist_completed") or 0) for item in chunk_results
        ),
        "error_message": failed_symbols[0] if failed_symbols else "",
    }

def _run_pool_derivative_batch(
    *,
    symbols: list[str],
    pool_key: str,
    pool_name: str,
    runtime_config: MarketDataRuntimeConfig,
    compute_workers: int = 1,
    on_progress: "Callable[..., None] | None" = None,
    job_id: int | None = None,
    download_skipped_by_watermark: bool = False,
    force_derivative_recalculation: bool = False,
    force_read_model_rebuild: bool = False,
    cancel_event: "threading.Event | None" = None,
    batch_symbols: int | None = None,
    memory_limit_mb: int | None = None,
) -> dict[str, object]:
    """Plan freshness from metadata, then execute bounded load/compute/persist chunks."""

    if cancel_event is not None and cancel_event.is_set():
        raise KeyboardInterrupt("用户取消")
    validate_incremental_derivative_capabilities(runtime_config)
    normalized_symbols = [str(item).strip().upper() for item in symbols if str(item).strip()]
    intervals = list(runtime_config.download_intervals)
    started_at = perf_counter()
    planning_started_at = perf_counter()
    if on_progress is not None:
        on_progress(
            "",
            0,
            len(normalized_symbols),
            {"phase": "derivatives_plan", "symbols_total": len(normalized_symbols), "symbols_processed": 0},
        )
    with managed_session() as session:
        series_by_symbol, missing_by_symbol = _load_pool_derivative_series_metadata(
            session,
            symbols=normalized_symbols,
            intervals=intervals,
        )
        all_series = [series for rows in series_by_symbol.values() for series in rows]
        fresh_series_ids = list_fresh_derivative_series_ids(
            session,
            series=all_series,
            runtime_config=runtime_config,
        )
    fresh_symbols = [
        symbol
        for symbol in normalized_symbols
        if not force_derivative_recalculation
        and not force_read_model_rebuild
        and symbol not in missing_by_symbol
        and series_by_symbol.get(symbol)
        and all(int(series.id) in fresh_series_ids for series in series_by_symbol[symbol])
    ]
    fresh_symbol_set = set(fresh_symbols)
    stale_symbols = [
        symbol
        for symbol in normalized_symbols
        if symbol not in fresh_symbol_set and symbol not in missing_by_symbol
    ]
    missing_failures = [
        f"{symbol}: 缺少周期 {', '.join(intervals_missing)} 的原始K线"
        for symbol, intervals_missing in missing_by_symbol.items()
    ]
    planning_seconds = perf_counter() - planning_started_at
    if on_progress is not None:
        on_progress(
            "",
            len(fresh_symbols) + len(missing_by_symbol),
            len(normalized_symbols),
            {
                "phase": "derivatives_freshness",
                "symbols_total": len(normalized_symbols),
                "symbols_processed": len(fresh_symbols) + len(missing_by_symbol),
                "symbols_skipped_fresh": len(fresh_symbols),
                "symbols_to_calculate": len(stale_symbols),
                "symbols_derivative_failed": len(missing_failures),
                "planning_seconds": round(planning_seconds, 3),
            },
        )

    worker_count = max(1, int(compute_workers or 1))
    effective_batch = int(batch_symbols or min(64, max(16, worker_count * 4)))
    effective_batch = max(8, min(128, effective_batch))
    chunk_results: list[dict[str, object]] = []
    completed_totals = dict.fromkeys((
        "symbols_derivative_failed", "symbols_calculation_attempted",
        "symbols_persisted", "symbols_persist_completed",
    ), 0)
    completed_before = len(fresh_symbols) + len(missing_by_symbol)
    offset = 0
    chunk_index = 0
    while offset < len(stale_symbols):
        chunk_index += 1
        if cancel_event is not None and cancel_event.is_set():
            raise KeyboardInterrupt("用户取消")
        chunk_symbols = stale_symbols[offset : offset + effective_batch]
        remaining = max(0, len(stale_symbols) - offset)
        total_chunks = chunk_index - 1 + (remaining + effective_batch - 1) // effective_batch

        def _on_chunk_progress(symbol, processed, _total, details=None):
            if on_progress is None:
                return
            detail_map = dict(details or {})
            phase = str(detail_map.get("phase") or "")
            local_processed = int(processed or 0)
            if phase in {"derivatives_preload", "derivatives_persist"}:
                overall_processed = completed_before + offset + min(local_processed, len(chunk_symbols))
            else:
                overall_processed = completed_before + offset + local_processed
            completed_chunks_failed = completed_totals["symbols_derivative_failed"]
            completed_chunks_calculated = completed_totals["symbols_calculation_attempted"]
            completed_chunks_persisted = completed_totals["symbols_persisted"]
            completed_chunks_persist_completed = completed_totals["symbols_persist_completed"]
            calculation_failed = int(detail_map.get("symbols_calculation_failed") or 0)
            persist_completed = int(detail_map.get("symbols_persist_completed") or 0)
            if phase == "derivatives_persist":
                finalized_in_chunk = calculation_failed + persist_completed
            elif phase == "derivatives_pool":
                finalized_in_chunk = calculation_failed
            else:
                finalized_in_chunk = 0
            symbols_finalized = completed_before + offset + min(finalized_in_chunk, len(chunk_symbols))
            chunk_completed = finalized_in_chunk >= len(chunk_symbols)
            on_progress(
                symbol,
                overall_processed,
                len(normalized_symbols),
                {
                    **detail_map,
                    "symbols_total": len(normalized_symbols),
                    "symbols_processed": overall_processed,
                    "symbols_finalized": symbols_finalized,
                    "chunk_completed": chunk_completed,
                    "completed_chunks": len(chunk_results) + (1 if chunk_completed else 0),
                    "pending_chunk_symbols": max(
                        0,
                        len(stale_symbols) - offset - (len(chunk_symbols) if chunk_completed else 0),
                    ),
                    "symbols_to_calculate": len(stale_symbols),
                    "symbols_calculated": completed_chunks_calculated
                    + int(detail_map.get("symbols_calculated") or 0),
                    "symbols_persisted": completed_chunks_persisted
                    + int(detail_map.get("symbols_persisted") or 0),
                    "symbols_persist_completed": completed_chunks_persist_completed
                    + int(detail_map.get("symbols_persist_completed") or 0),
                    "symbols_persist_total": len(stale_symbols),
                    "symbols_derivative_failed": len(missing_failures)
                    + completed_chunks_failed
                    + int(detail_map.get("symbols_derivative_failed") or 0),
                    "chunk_index": chunk_index,
                    "chunks_total": total_chunks,
                    "chunk_symbols": len(chunk_symbols),
                },
            )

        chunk_result = _run_pool_derivative_chunk(
            symbols=chunk_symbols,
            pool_key=pool_key,
            pool_name=pool_name,
            runtime_config=runtime_config,
            compute_workers=worker_count,
            on_progress=_on_chunk_progress,
            job_id=job_id,
            download_skipped_by_watermark=download_skipped_by_watermark,
            force_derivative_recalculation=force_derivative_recalculation,
            force_read_model_rebuild=force_read_model_rebuild,
            # Freshness has already been resolved in bulk.  Keep force mode
            # separate so ordinary stale series can still use exact suffixes.
            freshness_prechecked=True,
            prechecked_fresh_series_ids=fresh_series_ids,
            cancel_event=cancel_event,
        )
        chunk_results.append(chunk_result)
        if isinstance(chunk_result, dict):
            for key in completed_totals:
                completed_totals[key] += int(chunk_result.get(key) or 0)
        offset += len(chunk_symbols)
        if memory_limit_mb:
            try:
                import psutil  # type: ignore[import-not-found]

                process = psutil.Process()
                rss_mb = float(process.memory_info().rss) / 1024 / 1024
                available_mb = float(psutil.virtual_memory().available) / 1024 / 1024
                if rss_mb > float(memory_limit_mb) * 0.90 or available_mb < 1024.0:
                    effective_batch = max(8, effective_batch // 2)
                    gc.collect()
                elif rss_mb < float(memory_limit_mb) * 0.45 and effective_batch < 128:
                    effective_batch = min(128, effective_batch + max(8, worker_count))
            except Exception:
                pass

    return _merge_pool_derivative_chunk_results(
        symbols=normalized_symbols,
        pool_key=pool_key,
        pool_name=pool_name,
        chunk_results=chunk_results,
        skipped_fresh=len(fresh_symbols),
        missing_failures=missing_failures,
        total_elapsed=perf_counter() - started_at,
        planning_seconds=planning_seconds,
        download_skipped_by_watermark=download_skipped_by_watermark,
    )

def _run_pool_derivative_chunk(
    *,
    symbols: list[str],
    pool_key: str,
    pool_name: str,
    runtime_config: MarketDataRuntimeConfig,
    compute_workers: int = 1,
    on_progress: "Callable[..., None] | None" = None,
    job_id: int | None = None,
    download_skipped_by_watermark: bool = False,
    force_derivative_recalculation: bool = False,
    force_read_model_rebuild: bool = False,
    freshness_prechecked: bool = False,
    prechecked_fresh_series_ids: set[int] | None = None,
    cancel_event: "threading.Event | None" = None,
) -> dict[str, object]:
    """按池分片预加载 K 线，在内存中并发计算派生，再分段并发批量写库。

    Persist 阶段按 series_id stride 切成多桶，每桶独立 session/commit。
    不同 series_id 的 upsert 不在行锁层面冲突，因此可以借助 ``compute_workers``
    并发；单桶内任何异常都会让该 session 进入 aborted 状态，整桶 rollback
    并把该桶列出的 symbol 标为 persist 失败，其它桶仍能成功 commit，命中
    单桶写失败时把影响隔离在最小范围内。
    """

    if cancel_event is not None and cancel_event.is_set():
        raise KeyboardInterrupt("用户取消")
    normalized_symbols = [str(item).strip().upper() for item in symbols if str(item).strip()]
    intervals = list(runtime_config.download_intervals)
    total_targets = len(normalized_symbols)
    compute_started_at = perf_counter()
    failed_symbols: list[str] = []
    symbol_timings: list[dict[str, object]] = []
    series_frames_by_symbol: dict[str, list[tuple[str, dict[str, object], pd.DataFrame]]] = {
        symbol: [] for symbol in normalized_symbols
    }
    missing_by_symbol: dict[str, list[str]] = {}
    fresh_intervals_by_symbol: dict[str, list[str]] = {}
    known_fresh_series_ids = prechecked_fresh_series_ids or set()
    if on_progress is not None:
        on_progress(
            "",
            0,
            total_targets,
            {
                "phase": "derivatives_preload",
                "stage_message": f"开始预加载 {total_targets} 个合约的 K线",
                "preload_started": True,
                "symbols_total": total_targets,
                "symbols_processed": 0,
            },
        )
    with managed_session() as session:
        bulk_load_started_at = perf_counter()
        for interval in intervals:
            loaded, missing = _load_pool_derivative_frames(
                session,
                symbols=normalized_symbols,
                interval=interval,
                runtime_config=runtime_config,
                force_full_recalculation=force_derivative_recalculation or force_read_model_rebuild,
                skip_series_ids=(known_fresh_series_ids if freshness_prechecked and not (force_derivative_recalculation or force_read_model_rebuild) else None),
            )
            for symbol, series, frame in loaded:
                freshness_summary = _derivative_freshness_summary(
                    series=series,
                    frame=frame,
                    runtime_config=runtime_config,
                )
                derivative_is_fresh = (
                    int(series.id) in known_fresh_series_ids
                    if freshness_prechecked
                    else _is_derivative_fresh(
                        session,
                        series=series,
                        summary=freshness_summary,
                    )
                )
                if not (force_derivative_recalculation or force_read_model_rebuild) and derivative_is_fresh:
                    fresh_intervals_by_symbol.setdefault(symbol, []).append(interval)
                    continue
                # 仅保留 persist 阶段必需的 series_id / interval；不再把 ORM 对象传出去，
                # 避免跨线程 / 跨 session 引用同一对象。
                series_frames_by_symbol.setdefault(symbol, []).append(
                        (
                            interval,
                            {
                                "series_id": int(series.id),
                                "interval": str(getattr(series, "interval", "") or interval),
                                "freshness_summary": freshness_summary,
                                "affected_start": dict(
                                    getattr(series, "_derivative_plan", {}) or {}
                                ).get("affected_start"),
                                "ema_seed_by_span": dict(
                                    dict(getattr(series, "_derivative_plan", {}) or {}).get(
                                        "ema_seed_by_span"
                                    ) or {}
                                ),
                                # force 模式仍完整执行内存计算；当输入已由 freshness
                                # 证明未变化时，强制计算仅复用同一成功结果留下的
                                # Signals 读模型；force_read_model_rebuild 可显式删建。
                                "skip_unchanged_read_model_rebuild": bool(
                                    force_derivative_recalculation and derivative_is_fresh
                                    and not force_read_model_rebuild
                                ),
                            },
                            frame,
                        )
                    )
            for symbol in missing:
                missing_by_symbol.setdefault(symbol, []).append(interval)
        bulk_load_seconds = perf_counter() - bulk_load_started_at

    fresh_symbols = [
        symbol for symbol in normalized_symbols
        if len(fresh_intervals_by_symbol.get(symbol) or []) == len(intervals)
        and not missing_by_symbol.get(symbol)
    ]
    eligible_symbols = [
        symbol for symbol in normalized_symbols
        if series_frames_by_symbol.get(symbol) and not missing_by_symbol.get(symbol)
    ]
    incremental_symbols = sum(
        1
        for symbol in eligible_symbols
        if any(
            isinstance(series_ref.get("affected_start"), datetime)
            for _interval, series_ref, _frame in series_frames_by_symbol.get(symbol) or []
        )
    )
    full_rebuild_symbols = len(eligible_symbols) - incremental_symbols
    if on_progress is not None:
        on_progress(
            "",
            0,
            total_targets,
            {
                "phase": "derivatives_preload",
                "stage_message": (
                    f"K线预加载完成，待计算 {len(eligible_symbols)}，"
                    f"新鲜度跳过 {len(fresh_symbols)}"
                ),
                "symbols_total": total_targets,
                "symbols_processed": 0,
                "symbols_skipped_fresh": len(fresh_symbols),
                "symbols_to_calculate": len(eligible_symbols),
                "symbols_incremental": incremental_symbols,
                "symbols_full_rebuild": full_rebuild_symbols,
                "bulk_load_seconds": round(bulk_load_seconds, 3),
            },
        )

    successful_payloads: dict[str, dict[str, object]] = {}
    processed = 0
    calculated_processed = 0
    failed = 0
    indicator_seconds = 0.0
    signal_seconds = 0.0
    # 跨 symbol 累计 per-key 耗时，便于 CLI 汇总日志按 signal_key / indicator_key 拆分展示。
    indicator_seconds_by_key: dict[str, float] = {}
    signal_seconds_by_key: dict[str, float] = {}
    for symbol in fresh_symbols:
        processed += 1
        if on_progress is not None:
            on_progress(
                symbol,
                processed,
                total_targets,
                {
                    "phase": "derivatives_fresh",
                    "stage_message": f"派生数据未变化，跳过 {processed}/{total_targets}，当前 {symbol}",
                    "symbols_total": total_targets,
                    "symbols_processed": processed,
                    "symbols_skipped_fresh": len(fresh_symbols),
                    "current_symbol": symbol,
                },
            )
    for symbol, missing_intervals in missing_by_symbol.items():
        failed += 1
        processed += 1
        failed_symbols.append(f"{symbol}: 缺少周期 {', '.join(missing_intervals)} 的原始K线")
        if on_progress is not None:
            on_progress(
                symbol,
                processed,
                total_targets,
                {
                    "phase": "derivatives_pool",
                    "stage_message": f"内存批量计算跳过缺失数据 {processed}/{total_targets}，当前 {symbol}",
                    "symbols_total": total_targets,
                    "symbols_processed": processed,
                    "symbols_derivative_failed": failed,
                    "symbols_calculation_failed": failed,
                    "current_symbol": symbol,
                },
            )
        if job_id is not None:
            _publish_pool_derivative_progress(
                job_id,
                pool_key=pool_key,
                pool_name=pool_name,
                symbols_total=total_targets,
                symbols_processed=processed,
                failed=failed,
                current_symbol=symbol,
            )

    worker_count = max(1, min(int(compute_workers or 1), max(len(eligible_symbols), 1)))
    if eligible_symbols:
        executor = ThreadPoolExecutor(max_workers=worker_count)
        fast_shutdown = False
        future_to_symbol: dict[object, str] = {}
        try:
            future_to_symbol = {
                executor.submit(
                    _calculate_symbol_derivative_batch,
                    symbol,
                    interval_payloads=list(series_frames_by_symbol.get(symbol) or []),
                    runtime_config=runtime_config,
                    cancel_event=cancel_event,
                ): symbol
                for symbol in eligible_symbols
            }
            for future in as_completed(future_to_symbol):
                if cancel_event is not None and cancel_event.is_set():
                    raise KeyboardInterrupt("用户取消")
                symbol = future_to_symbol[future]
                processed += 1
                calculated_processed += 1
                try:
                    payload = future.result()
                    successful_payloads[symbol] = payload
                    timing = dict(payload.get("timing") or {})
                    indicator_seconds += float(timing.get("indicator_seconds") or 0.0)
                    signal_seconds += float(timing.get("signal_seconds") or 0.0)
                    for key, value in dict(timing.get("indicator_seconds_by_key") or {}).items():
                        indicator_seconds_by_key[key] = indicator_seconds_by_key.get(key, 0.0) + float(value or 0.0)
                    for key, value in dict(timing.get("signal_seconds_by_key") or {}).items():
                        signal_seconds_by_key[key] = signal_seconds_by_key.get(key, 0.0) + float(value or 0.0)
                    symbol_timings.append(
                        {
                            "symbol": symbol,
                            "interval": ",".join(intervals),
                            "download_seconds": 0.0,
                            "raw_sync_seconds": 0.0,
                            "derivative_seconds": float(timing.get("total_seconds") or 0.0),
                            "derivative_frame_seconds": 0.0,
                            "indicator_seconds": float(timing.get("indicator_seconds") or 0.0),
                            "signal_seconds": float(timing.get("signal_seconds") or 0.0),
                            "frame_source": "memory_cache",
                            "frame_rows": int(payload.get("frame_rows") or 0),
                            "total_seconds": float(timing.get("total_seconds") or 0.0),
                            "bars_inserted": 0,
                            "bars_updated": 0,
                            "bars_deleted": 0,
                            "derivative_rows_upserted": 0,
                        }
                    )
                except Exception as exc:
                    failed += 1
                    failed_symbols.append(f"{symbol}: {exc}")
                if on_progress is not None:
                    on_progress(
                        symbol,
                        processed,
                        total_targets,
                        {
                            "phase": "derivatives_pool",
                            "stage_message": (
                                f"内存批量计算指标/信号/闭环 {processed}/{total_targets}，"
                                f"当前 {symbol}，失败 {failed}"
                            ),
                            "symbols_total": total_targets,
                            "symbols_processed": processed,
                            "symbols_derivative_failed": failed,
                            "symbols_calculation_failed": failed,
                            "symbols_calculated": calculated_processed,
                            "symbols_to_calculate": len(eligible_symbols),
                            "current_symbol": symbol,
                        },
                    )
                if job_id is not None:
                    _publish_pool_derivative_progress(
                        job_id,
                        pool_key=pool_key,
                        pool_name=pool_name,
                        symbols_total=total_targets,
                        symbols_processed=processed,
                        failed=failed,
                        current_symbol=symbol,
                    )
        except BaseException:
            if cancel_event is not None:
                cancel_event.set()
            fast_shutdown = True
            for future in future_to_symbol:
                future.cancel()
            executor.shutdown(wait=False, cancel_futures=True)
            raise
        finally:
            if not fast_shutdown:
                executor.shutdown(wait=True, cancel_futures=False)

    if cancel_event is not None and cancel_event.is_set():
        raise KeyboardInterrupt("用户取消")
    # Persist 阶段：按 series_id 哈希 stride 分桶，每桶独立 session/commit。
    # 不同 series_id 在 PG 上 upsert 行锁不冲突，可并发落库；单桶内任何出
    # 错都会让该 session 进入 aborted 状态，因此整桶 rollback 并把桶内的
    # symbol 列为 persist 失败，其它桶仍能成功 commit。
    persist_started_at = perf_counter()
    persisted_symbols = 0
    persisted_rows = 0
    persist_failed: list[tuple[str, str]] = []
    active_commit_transactions = 0
    read_model_rebuilds_skipped = 0
    indicator_persist_seconds = 0.0
    signal_persist_seconds = 0.0
    read_model_rebuild_seconds = 0.0
    successful_symbols = [symbol for symbol in normalized_symbols if symbol in successful_payloads]
    bucket_count = max(1, min(int(compute_workers or 1), 8, len(successful_symbols) or 1))
    if successful_symbols:
        buckets: dict[int, list[str]] = {
            bucket_id: [] for bucket_id in range(1, bucket_count + 1)
        }


        for offset, symbol in enumerate(successful_symbols):
            buckets[(offset % bucket_count) + 1].append(symbol)
        populated_buckets = {bid: members for bid, members in buckets.items() if members}
        bucket_results: dict[int, dict[str, object]] = {}
        if on_progress is not None:
            on_progress(
                "",
                processed,
                total_targets,
                {
                    "phase": "derivatives_persist",
                    "stage_message": f"开始批量写库 0/{len(successful_symbols)}，事务 0/{len(populated_buckets)}",
                    "symbols_total": total_targets,
                    "symbols_processed": processed,
                    "symbols_persisted": 0,
                    "symbols_persist_completed": 0,
                    "symbols_persist_target": len(successful_symbols),
                    "symbols_calculation_failed": failed,
                    "symbols_persist_failed": 0,
                    "symbols_to_calculate": len(eligible_symbols),
                    "persist_transactions_completed": 0,
                    "persist_transactions_total": len(populated_buckets),
                },
            )
        with ThreadPoolExecutor(max_workers=len(populated_buckets)) as persist_executor:
            future_to_bucket = {
                submit_with_lease(persist_executor,
                    _persist_pool_derivative_bucket,
                    bucket_id=bucket_id,
                    bucket_symbols=members,
                    successful_payloads=successful_payloads,
                    runtime_config=runtime_config,
                    cancel_event=cancel_event,
                ): bucket_id
                for bucket_id, members in populated_buckets.items()
            }
            for future in as_completed(future_to_bucket):
                bucket_id = future_to_bucket[future]
                try:
                    bucket_results[bucket_id] = future.result()
                except LeaseLostError:
                    raise
                except Exception as exc:
                    # 仅 Future 抛出兜底，正常路径下异常已在 helper 内吞掉。
                    bucket_results[bucket_id] = {
                        "bucket_id": bucket_id,
                        "rows_upserted": 0,
                        "persisted_symbols": 0,
                        "failed_symbols": [(s, str(exc)) for s in populated_buckets[bucket_id]],
                    }
                if on_progress is not None:
                    completed_buckets = len(bucket_results)
                    persisted_so_far = sum(
                        int(item.get("persisted_symbols") or 0) for item in bucket_results.values()
                    )
                    persist_completed_so_far = sum(
                        int(item.get("persisted_symbols") or 0)
                        + len(item.get("failed_symbols") or [])
                        for item in bucket_results.values()
                    )
                    persist_failed_so_far = sum(
                        len(item.get("failed_symbols") or []) for item in bucket_results.values()
                    )
                    on_progress(
                        "",
                        processed,
                        total_targets,
                        {
                            "phase": "derivatives_persist",
                            "stage_message": (
                                f"批量写库 {persisted_so_far}/{len(successful_symbols)}，"
                                f"事务 {completed_buckets}/{len(populated_buckets)}"
                            ),
                            "symbols_total": total_targets,
                            "symbols_processed": processed,
                            "symbols_persisted": persisted_so_far,
                            "symbols_persist_completed": persist_completed_so_far,
                            "symbols_persist_target": len(successful_symbols),
                            "symbols_derivative_failed": failed + persist_failed_so_far,
                            "symbols_calculation_failed": failed,
                            "symbols_persist_failed": persist_failed_so_far,
                            "persist_transactions_completed": completed_buckets,
                            "persist_transactions_total": len(populated_buckets),
                        },
                    )
        for bucket_id in sorted(bucket_results):
            res = bucket_results[bucket_id]
            persisted_rows += int(res.get("rows_upserted") or 0)
            persisted_symbols += int(res.get("persisted_symbols") or 0)
            read_model_rebuilds_skipped += int(res.get("read_model_rebuilds_skipped") or 0)
            bucket_timing = dict(res.get("timing") or {})
            indicator_persist_seconds += float(bucket_timing.get("indicator_persist_seconds") or 0.0)
            signal_persist_seconds += float(bucket_timing.get("signal_persist_seconds") or 0.0)
            read_model_rebuild_seconds += float(bucket_timing.get("read_model_rebuild_seconds") or 0.0)
            bucket_failures = res.get("failed_symbols") or []
            if not bucket_failures and int(res.get("persisted_symbols") or 0) > 0:
                active_commit_transactions += 1
            for symbol, message in bucket_failures:
                persist_failed.append((symbol, str(message)))
    persist_seconds = perf_counter() - persist_started_at
    # Persist 失败的 symbol 计入 failed 并补到失败列表，确保 CLI 端可观察到。
    failed += len(persist_failed)
    for symbol, message in persist_failed:
        failed_symbols.append(f"{symbol}: 落库失败 {message}")
    total_elapsed = perf_counter() - compute_started_at
    successful_symbol_count = len(successful_payloads) - len(persist_failed)
    return {
        "status": "succeeded" if failed == 0 else "partially_failed",
        "symbols_total": total_targets,
        "symbols_processed": processed,
        "symbols_derivatives_recalculated": successful_symbol_count,
        "symbols_calculation_attempted": calculated_processed,
        "symbols_derivatives_incremental": incremental_symbols,
        "symbols_derivatives_full_rebuild": full_rebuild_symbols,
        "symbols_derivatives_skipped_fresh": len(fresh_symbols),
        "symbols_download_skipped_by_watermark": total_targets if download_skipped_by_watermark else 0,
        "download_skipped_symbols_by_watermark": normalized_symbols[:100] if download_skipped_by_watermark else [],
        "symbols_derivative_failed": failed,
        "derivative_failed": failed,
        "failed_symbols": failed_symbols[:100],
        "source_pool_key": pool_key,
        "source_pool_name": pool_name,
        "pool_batch_size": POOL_DERIVATIVE_COMMIT_BATCH_SIZE,
        "market_data_read_queries": len(intervals) * 2,
        "derivative_commit_transactions": active_commit_transactions,
        "read_model_rebuilds_skipped": read_model_rebuilds_skipped,
        "progress_update_transactions": processed if job_id is not None else 0,
        "timing": {
            "derivative_seconds": round(total_elapsed, 3),
            "frame_seconds": 0.0,
            "indicator_seconds": round(indicator_seconds, 3),
            "signal_seconds": round(signal_seconds, 3),
            "bulk_load_seconds": round(bulk_load_seconds, 3),
            "persist_seconds": round(persist_seconds, 3),
            "indicator_persist_seconds": round(indicator_persist_seconds, 3),
            "signal_persist_seconds": round(signal_persist_seconds, 3),
            "read_model_rebuild_seconds": round(read_model_rebuild_seconds, 3),
            "indicator_seconds_by_key": {
                key: round(value, 3) for key, value in indicator_seconds_by_key.items()
            },
            "signal_seconds_by_key": {
                key: round(value, 3) for key, value in signal_seconds_by_key.items()
            },
        },
        "symbol_timings": symbol_timings,
        "rows_upserted": persisted_rows,
        "symbols_persisted": persisted_symbols,
        "symbols_persist_completed": persisted_symbols + len(persist_failed),
        "error_message": failed_symbols[0] if failed_symbols else "",
    }
