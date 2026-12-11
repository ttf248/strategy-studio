from __future__ import annotations
from loguru import logger
from sqlalchemy import select
from strategy_studio.persistence.models import DataIngestionJob, DataIngestionJobItem
from strategy_studio.persistence.session import managed_session
from strategy_studio.domains.market_data.job_summary import aggregate_child_timing_summary as _aggregate_child_timing_summary, normalize_child_job_ids as _normalize_market_data_child_ids, summarize_ingestion_children as _summarize_ingestion_children
MARKET_DATA_SUCCESS_STATUSES = {"succeeded", "completed", "skipped"}
MARKET_DATA_FAILURE_STATUSES = {"failed", "partially_failed"}


def _snapshot_market_data_job(job_id: int) -> dict[str, object]:
    with managed_session() as session:
        job = session.get(DataIngestionJob, job_id)
        if job is None:
            return {"status": "failed", "ingestion_job_id": job_id, "error_message": f"行情任务记录缺失：job_id={job_id}"}
        summary = dict(job.summary_json or {})
        child_ids = _normalize_market_data_child_ids(summary.get("child_ingestion_job_ids"))
        if child_ids:
            child_result = _snapshot_market_data_children(session, job, child_ids)
            if child_result is not None:
                return child_result
        summary = dict(job.summary_json or {})
        return {
            "status": _normalize_item_status(str(job.status or "")),
            "ingestion_job_id": job_id,
            "transient_record": True,
            "summary": summary,
            "symbols_total": summary.get("symbols_total") or job.targets_total,
            "symbols_processed": summary.get("symbols_processed") or job.targets_completed,
            "bars_inserted": summary.get("bars_inserted") or job.rows_inserted,
            "bars_updated": summary.get("bars_updated") or job.rows_updated,
            "error_message": job.error_message or "",
        }

def _snapshot_market_data_children(
    session,
    parent: DataIngestionJob,
    child_ids: list[int],
) -> dict[str, object] | None:
    children = list(
        session.scalars(
            select(DataIngestionJob)
            .where(DataIngestionJob.id.in_(child_ids))
            .order_by(DataIngestionJob.id)
        )
    )
    found_ids = {int(child.id) for child in children}
    missing_ids = sorted(set(child_ids) - found_ids)
    if missing_ids:
        return {
            "status": "failed", "ingestion_job_id": int(parent.id),
            "error_message": f"行情子任务记录缺失：{missing_ids}",
            "summary": {"child_jobs_total": len(set(child_ids)), "child_jobs_missing": len(missing_ids)},
        }
    terminal_statuses = MARKET_DATA_SUCCESS_STATUSES | MARKET_DATA_FAILURE_STATUSES | {"cancelled"}
    if any(str(child.status or "") not in terminal_statuses for child in children):
        return None
    parent_summary = dict(parent.summary_json or {})
    child_failure = _summarize_ingestion_children(
        children,
        terminal_statuses=terminal_statuses,
        success_statuses=MARKET_DATA_SUCCESS_STATUSES,
        include_non_terminal_summary_counts=False,
        count_skipped_status=False,
    )
    succeeded = sum(1 for child in children if str(child.status or "") in MARKET_DATA_SUCCESS_STATUSES)
    cancelled = sum(1 for child in children if str(child.status or "") == "cancelled")
    failed = len(children) - succeeded - cancelled
    summary = {
        **parent_summary,
        **_aggregate_child_timing_summary(children),
        "child_jobs_total": len(children),
        "child_jobs_succeeded": succeeded,
        "child_jobs_failed": failed,
        "child_jobs_cancelled": cancelled,
        **child_failure,
    }
    if cancelled:
        status = "cancelled"
    elif failed:
        status = "failed"
    else:
        status = "succeeded"
    return {
        "status": status,
        "ingestion_job_id": int(parent.id),
        "transient_record": True,
        "summary": summary,
        "symbols_total": parent_summary.get("symbols_total") or parent.targets_total or len(children),
        "symbols_processed": parent_summary.get("symbols_processed") or parent.targets_completed or len(children),
        "bars_inserted": sum(int(child.rows_inserted or 0) for child in children),
        "bars_updated": sum(int(child.rows_updated or 0) for child in children),
        "error_message": parent.error_message or "; ".join(str(child.error_message or "") for child in children if child.error_message),
    }

def _delete_market_data_job_tree(job_id: int, *, run_key: str | None = None) -> None:
    try:
        with managed_session() as session:
            target_ids = _collect_transient_ingestion_job_ids(session, job_id)
            if not target_ids:
                return
            jobs = list(session.scalars(
                select(DataIngestionJob).where(DataIngestionJob.id.in_(target_ids))
                .order_by(DataIngestionJob.id).with_for_update()
            ))
            if any(
                job.requested_via != "cli-direct"
                or (run_key is not None and (job.options_json or {}).get("task_run_key") != run_key)
                or job.status not in MARKET_DATA_SUCCESS_STATUSES | MARKET_DATA_FAILURE_STATUSES | {"waiting", "cancelled"}
                for job in jobs
            ):
                logger.warning("保留归属不符或尚未停止的临时行情任务: job_id={}", job_id)
                return
            session.query(DataIngestionJobItem).filter(DataIngestionJobItem.job_id.in_(target_ids)).delete(
                synchronize_session=False
            )
            session.query(DataIngestionJob).filter(DataIngestionJob.id.in_(target_ids)).delete(
                synchronize_session=False
            )
            session.commit()
    except Exception as exc:
        logger.warning("CLI 临时行情任务记录清理失败: job_id={} error={}", job_id, exc)

def _collect_transient_ingestion_job_ids(session, root_job_id: int) -> list[int]:
    pending = [int(root_job_id)]
    seen: set[int] = set()
    while pending:
        current_id = pending.pop()
        if current_id in seen:
            continue
        job = session.get(DataIngestionJob, current_id)
        if job is None:
            continue
        seen.add(current_id)
        summary = dict(job.summary_json or {})
        for key in ("child_ingestion_job_ids", "ingestion_job_ids"):
            for raw_value in summary.get(key) or []:
                child_id = int(raw_value or 0)
                if child_id > 0 and child_id not in seen:
                    pending.append(child_id)
        child_rows = session.scalars(select(DataIngestionJob.id).where(DataIngestionJob.parent_job_id == current_id)).all()
        for child_id in child_rows:
            normalized_child_id = int(child_id)
            if normalized_child_id not in seen:
                pending.append(normalized_child_id)
    return sorted(seen)

def _normalize_item_status(status: str) -> str:
    normalized = str(status or "queued")
    if normalized in {"queued", "running", "succeeded", "failed", "cancelled"}:
        return normalized
    if normalized in MARKET_DATA_SUCCESS_STATUSES:
        return "succeeded"
    if normalized in MARKET_DATA_FAILURE_STATUSES:
        return "failed"
    if normalized == "cancel_requested":
        return "running"
    return "running"
