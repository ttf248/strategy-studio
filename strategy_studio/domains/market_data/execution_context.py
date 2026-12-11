"""行情任务上下文、取消和进度写入的唯一所有者。"""
from __future__ import annotations

from typing import Callable
from contextvars import ContextVar
from datetime import UTC, datetime
from strategy_studio.persistence.models import DataIngestionJob, DataIngestionJobItem
from strategy_studio.persistence.session import managed_session
from strategy_studio.persistence.repositories.job_leases import LeaseLostError

_ACTIVE_ENQUEUED_MARKET_DATA_JOB_ID: ContextVar[int | None] = ContextVar(
    "active_enqueued_market_data_job_id",
    default=None,
)

_OUTER_PARENT_JOB_ID: ContextVar[int | None] = ContextVar(
    "outer_parent_job_id",
    default=None,
)

def _current_enqueued_market_data_job_id() -> int | None:
    return _ACTIVE_ENQUEUED_MARKET_DATA_JOB_ID.get()

def _is_current_enqueued_market_data_job_cancel_requested() -> bool:
    job_id = _current_enqueued_market_data_job_id()
    if job_id is None:
        return False
    with managed_session() as session:
        job = session.get(DataIngestionJob, job_id)
        if job is None:
            # 任务记录已被删除，视为已取消，停止执行
            return True
        return job.status in {"cancel_requested", "cancelled"}

def _current_enqueued_market_data_job_cancel_message() -> str:
    job_id = _current_enqueued_market_data_job_id()
    if job_id is None:
        return "任务已取消。"
    return f"统一导入任务 #{job_id} 已请求取消，剩余目标不再继续执行。"

def _update_active_pipeline_parent_progress(
    *,
    step_label: str,
    step_key: str,
    step_index: int,
    steps_total: int,
    interval: str,
    completed_steps: int,
    symbols_total: int,
    symbols_processed: int,
    current_symbol: str = "",
    stage_message: str | None = None,
    current_phase: str = "",
    timing_json: dict[str, object] | None = None,
) -> None:
    """把 pipeline 内部子步骤进度写回外层队列任务，供 CLI 和前端轮询展示。"""

    parent_job_id = _current_enqueued_market_data_job_id()
    if parent_job_id is None:
        return
    safe_steps_total = max(int(steps_total or 0), 1)
    safe_completed_steps = min(max(int(completed_steps or 0), 0), safe_steps_total)
    with managed_session() as session:
        parent = session.get(DataIngestionJob, parent_job_id)
        if parent is None:
            return
        parent.targets_total = max(int(parent.targets_total or 0), safe_steps_total)
        parent.targets_completed = safe_completed_steps
        parent.summary_json = {
            **dict(parent.summary_json or {}),
            "worker_stage": "running",
            "pipeline_progress_kind": "steps",
            "current_step": step_label,
            "current_step_key": step_key,
            "current_step_index": int(step_index),
            "pipeline_steps_total": safe_steps_total,
            "pipeline_steps_completed": safe_completed_steps,
            "current_interval": interval,
            "current_symbol": current_symbol,
            "current_phase": current_phase,
            "symbols_total": int(symbols_total or 0),
            "symbols_processed": int(symbols_processed or 0),
            "current_timing": dict(timing_json or {}),
            "stage_message": stage_message
            or f"行情 pipeline {step_index}/{safe_steps_total}: {step_label} ({interval})",
        }
        session.commit()

def _emit_yahoo_sync_progress(
    on_progress: "Callable[..., None] | None",
    symbol: str,
    done: int,
    total: int,
    *,
    phase: str,
    stage_message: str,
    timing_json: dict[str, object] | None = None,
) -> None:
    if on_progress is None:
        return
    try:
        on_progress(
            symbol,
            done,
            total,
            {
                "phase": phase,
                "stage_message": stage_message,
                "timing": dict(timing_json or {}),
            },
        )
    except (LeaseLostError, InterruptedError):
        raise
    except TypeError:
        on_progress(symbol, done, total)
    except Exception:
        pass

def _mark_market_data_item_cancelled(
    item: DataIngestionJobItem,
    *,
    message: str,
    details_extra: dict[str, object] | None = None,
) -> None:
    item.status = "cancelled"
    item.stage = "cancelled"
    item.error_message = message
    item.completed_at = datetime.now(UTC)
    if details_extra:
        item.details_json = {
            **dict(item.details_json or {}),
            **details_extra,
        }

def _seconds_since(started_at: datetime | None, *, now: datetime | None = None) -> int:
    if started_at is None:
        return 0
    current = now or datetime.now(UTC)
    baseline = started_at if started_at.tzinfo is not None else started_at.replace(tzinfo=UTC)
    return max(0, int((current - baseline).total_seconds()))

def _update_yahoo_ingestion_job_progress(
    ingestion_job: DataIngestionJob,
    *,
    symbols_total: int,
    symbols_processed: int,
    current_symbol: str,
    last_completed_symbol: str,
    download_modes: dict[str, int],
    derivative_failed_symbols: int,
    skipped_symbols: int,
    failed_symbols: int,
    total_series_inserted: int,
    total_series_updated: int,
    total_series_deleted: int = 0,
    clear_current_symbol: bool = False,
) -> None:
    """把按合约粒度的处理进度持久化到 summary_json，供前端轮询展示。"""

    now = datetime.now(UTC)
    elapsed_seconds = _seconds_since(getattr(ingestion_job, "started_at", None), now=now)
    remaining = max(0, symbols_total - symbols_processed)
    avg_symbol_duration_seconds = (
        round(elapsed_seconds / symbols_processed, 2) if symbols_processed > 0 else None
    )
    eta_seconds = (
        int(round((avg_symbol_duration_seconds or 0) * remaining))
        if avg_symbol_duration_seconds is not None and remaining > 0
        else 0
    )
    current_value = "" if clear_current_symbol else current_symbol
    ingestion_job.targets_total = symbols_total
    ingestion_job.targets_completed = symbols_processed
    ingestion_job.rows_inserted = total_series_inserted
    ingestion_job.rows_updated = total_series_updated
    ingestion_job.summary_json = {
        **dict(ingestion_job.summary_json or {}),
        "market_data_bars": {
            "inserted": total_series_inserted,
            "updated": total_series_updated,
            "deleted": total_series_deleted,
        },
        "symbols_total": symbols_total,
        "symbols_processed": symbols_processed,
        "symbols_remaining": remaining,
        "symbols_failed": failed_symbols,
        "symbols_skipped": skipped_symbols,
        "derivative_failed": derivative_failed_symbols,
        "current_symbol": current_value,
        "last_completed_symbol": last_completed_symbol,
        "avg_symbol_duration_seconds": avg_symbol_duration_seconds,
        "eta_seconds": eta_seconds,
        "elapsed_seconds": elapsed_seconds,
        "download_modes": dict(download_modes),
        "progress_updated_at": now.isoformat(sep=" "),
    }
