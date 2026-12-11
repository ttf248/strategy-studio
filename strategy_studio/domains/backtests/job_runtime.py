"""回测进度、阶段和运行时间口径。"""
from __future__ import annotations

from datetime import UTC, datetime
from strategy_studio.persistence.repositories.backtests import mark_job_progress

_RUNTIME_STAGE_ORDER = (
    ("queued", "等待执行", 0.0, 0),
    ("claimed", "已领取任务", 5.0, 1),
    ("loading_market_data", "读取行情数据", 20.0, 2),
    ("running_research", "执行策略回测", 45.0, 3),
    ("writing_report", "写入报告结果", 75.0, 4),
    ("finalizing", "整理结果并收尾", 92.0, 5),
    ("succeeded", "结果已生成", 100.0, 6),
    ("failed", "执行失败", 100.0, 6),
    ("cancel_requested", "等待取消", 100.0, 6),
    ("cancelled", "已取消", 100.0, 6),
)

_RUNTIME_STAGE_MAP = {key: {"label": label, "progress": progress, "step": step} for key, label, progress, step in _RUNTIME_STAGE_ORDER}

def _utc_now() -> datetime:
    return datetime.now(UTC)

def _seconds_between(started_at: datetime | None, finished_at: datetime | None = None) -> int | None:
    if started_at is None:
        return None
    end_time = finished_at or _utc_now()
    return max(0, int((end_time - started_at).total_seconds()))

def _estimate_eta_seconds(progress_pct: float, elapsed_seconds: int | None) -> int | None:
    if elapsed_seconds is None or progress_pct <= 0 or progress_pct >= 100:
        return 0 if progress_pct >= 100 else None
    estimated_total = elapsed_seconds / max(progress_pct / 100.0, 0.01)
    return max(0, int(round(estimated_total - elapsed_seconds)))

def _build_runtime_details(
    job,
    *,
    stage_key: str,
    message: str,
    worker_name: str | None = None,
    requested_parallelism: int | None = None,
    effective_parallelism: int | None = None,
    worker_concurrency: int | None = None,
    max_optimization_workers: int | None = None,
) -> dict[str, object]:
    stage = _RUNTIME_STAGE_MAP[stage_key]
    previous = dict(job.runtime_details_json or {})
    elapsed_seconds = _seconds_between(job.started_at, job.completed_at if stage_key in {"succeeded", "failed", "cancelled"} else None)
    eta_seconds = _estimate_eta_seconds(float(job.progress_pct), elapsed_seconds)
    details: dict[str, object] = {
        **previous,
        "stage_key": stage_key,
        "stage_label": stage["label"],
        "stage_message": message,
        "current_step": int(stage["step"]),
        "total_steps": 6,
        "elapsed_seconds": elapsed_seconds,
        "eta_seconds": eta_seconds,
        "updated_at": _utc_now().isoformat(sep=" "),
    }
    if worker_name is not None:
        details["worker_name"] = worker_name
    if requested_parallelism is not None:
        details["requested_parallelism"] = int(requested_parallelism)
    if effective_parallelism is not None:
        details["effective_parallelism"] = int(effective_parallelism)
    if worker_concurrency is not None:
        details["worker_concurrency"] = int(worker_concurrency)
    if max_optimization_workers is not None:
        details["max_optimization_workers"] = int(max_optimization_workers)
    if effective_parallelism is not None:
        details["resource_summary"] = (
            f"当前任务申请 {requested_parallelism or effective_parallelism} 组并行寻参，"
            f"实际限制为 {effective_parallelism} 组；平台同时执行上限 {worker_concurrency or 1} 个任务。"
        )
    return details

def _set_job_runtime(
    session,
    job,
    *,
    stage_key: str,
    message: str,
    progress_pct: float | None = None,
    worker_name: str | None = None,
    requested_parallelism: int | None = None,
    effective_parallelism: int | None = None,
    worker_concurrency: int | None = None,
    max_optimization_workers: int | None = None,
) -> None:
    if progress_pct is not None:
        mark_job_progress(session, job, progress_pct)
    job.runtime_details_json = _build_runtime_details(
        job,
        stage_key=stage_key,
        message=message,
        worker_name=worker_name,
        requested_parallelism=requested_parallelism,
        effective_parallelism=effective_parallelism,
        worker_concurrency=worker_concurrency,
        max_optimization_workers=max_optimization_workers,
    )

def _serialize_runtime(job, *, queue_position: int | None) -> dict[str, object]:
    details = dict(job.runtime_details_json or {})
    if job.status == "queued":
        details.setdefault("stage_key", "queued")
        details.setdefault("stage_label", "等待执行")
        details.setdefault("stage_message", "任务已入队，等待 worker 领取。")
        details["queue_position"] = queue_position
    details.setdefault("elapsed_seconds", _seconds_between(job.started_at, job.completed_at))
    details.setdefault("eta_seconds", _estimate_eta_seconds(job.progress_pct, details.get("elapsed_seconds")))
    return details
