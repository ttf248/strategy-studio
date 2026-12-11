"""行情队列取消、重试、删除与超时回收。"""
from __future__ import annotations

from strategy_studio.domains.market_data.job_state import _refresh_ingestion_parent
from strategy_studio.domains.market_data.pipeline import API_REQUESTED_VIA
from strategy_studio.domains.market_data.yahoo_sync import _ACTIVE_MARKET_DATA_ITEM_STATUSES
from datetime import UTC, datetime, timedelta
from loguru import logger
from sqlalchemy import select
from strategy_studio.persistence.models import DataIngestionJob, DataIngestionJobItem
from strategy_studio.persistence.session import managed_session
from strategy_studio.persistence.repositories.market_data import (
    _collect_related_ingestion_job_ids,
    delete_market_data_ingestion_job,
    get_market_data_ingestion_job,
)
from strategy_studio.domains.market_data.job_summary import (
    final_status_from_item_statuses as _final_status_from_item_statuses,
)

ACTIVE_MARKET_DATA_JOB_STATUSES = {"queued", "waiting", "running", "cancel_requested"}

_STALE_MARKET_DATA_RUNTIME_TIMEOUT = timedelta(hours=4)

def retry_market_data_ingestion_job(job_id: int) -> dict[str, object]:
    with managed_session() as session:
        job = session.get(DataIngestionJob, job_id)
        if job is None or job.requested_via != API_REQUESTED_VIA:
            return {"job_id": job_id, "status": "not_found", "changed": False}
        if job.status not in {"failed", "partially_failed", "cancelled"}:
            return {"job_id": job_id, "status": job.status, "changed": False}

        previous_status = job.status
        retry_count = int(dict(job.summary_json or {}).get("retry_count") or 0) + 1
        job.status = "queued"
        job.started_at = None
        job.completed_at = None
        job.targets_completed = 0
        job.rows_inserted = 0
        job.rows_updated = 0
        job.error_count = 0
        job.error_message = ""
        job.summary_json = {
            **dict(job.summary_json or {}),
            "retry_count": retry_count,
            "last_terminal_status": previous_status,
            "worker_stage": "queued",
        }
        session.commit()
        return {"job_id": job_id, "status": "queued", "changed": True}

def _mark_market_data_job_cancelled(job: DataIngestionJob, *, message: str) -> None:
    job.status = "cancelled"
    job.completed_at = datetime.now(UTC)
    job.error_message = message
    job.summary_json = {**dict(job.summary_json or {}), "worker_stage": "cancelled"}

def _mark_market_data_job_cancel_requested(job: DataIngestionJob, *, message: str) -> None:
    job.status = "cancel_requested"
    job.completed_at = None
    job.error_message = message
    job.summary_json = {**dict(job.summary_json or {}), "worker_stage": "cancel_requested"}

def cancel_market_data_ingestion_job(job_id: int) -> dict[str, object]:
    with managed_session() as session:
        job = session.get(DataIngestionJob, job_id)
        if job is None:
            return {"job_id": job_id, "status": "not_found", "changed": False}
        queued_message = "任务已取消，未进入执行。"
        running_message = "已经收到取消请求，当前任务会在安全检查点尽快停止。"
        related_jobs = [
            child
            for child_id in _collect_related_ingestion_job_ids(job)
            if (child := session.get(DataIngestionJob, child_id)) is not None
        ]
        has_running_related_job = False
        has_cancelled_related_job = False
        changed = False
        for child in related_jobs:
            if child.status in {"queued", "waiting"}:
                _mark_market_data_job_cancelled(child, message=f"父任务 #{job.id} 已取消，子任务不再执行。")
                has_cancelled_related_job = True
                changed = True
                continue
            if child.status == "running":
                _mark_market_data_job_cancel_requested(child, message=f"父任务 #{job.id} 已取消，子任务会在安全检查点尽快停止。")
                has_running_related_job = True
                changed = True
                continue
            if child.status == "cancel_requested":
                has_running_related_job = True
                continue
            if child.status == "cancelled":
                has_cancelled_related_job = True
        if job.status in {"queued", "waiting"}:
            if has_running_related_job:
                _mark_market_data_job_cancel_requested(job, message=running_message)
            else:
                _mark_market_data_job_cancelled(job, message=queued_message)
            changed = True
        elif job.status == "running":
            if related_jobs and not has_running_related_job:
                # 批量父任务可能已经完成全部子任务，但父状态尚未刷新。
                # 此时取消动作应触发一次聚合刷新，而不是把已完成批次重新写成 cancel_requested。
                changed = True
            else:
                _mark_market_data_job_cancel_requested(job, message=running_message)
                has_running_related_job = True
                changed = True
        elif job.status == "cancel_requested":
            if related_jobs and not has_running_related_job:
                changed = True
            else:
                has_running_related_job = True
        if not changed:
            return {"job_id": job_id, "status": job.status, "changed": False}
        if job.parent_job_id is not None:
            _refresh_ingestion_parent(session, job.parent_job_id)
        elif related_jobs:
            _refresh_ingestion_parent(session, job.id)
            if has_running_related_job:
                _mark_market_data_job_cancel_requested(job, message=running_message)
            elif has_cancelled_related_job or job.status in {"queued", "waiting", "running", "cancel_requested"}:
                _mark_market_data_job_cancelled(job, message=queued_message)
        session.commit()
        return {"job_id": job_id, "status": job.status, "changed": True}

def _delete_market_data_job_with_policy(session, job: DataIngestionJob, *, force: bool) -> dict[str, object]:
    if job.status in ACTIVE_MARKET_DATA_JOB_STATUSES and not force:
        return {
            "job_id": job.id,
            "deleted": False,
            "deleted_job_count": 0,
            "deleted_item_count": 0,
            "status": "active",
            "forced": False,
        }
    deleted_counts = delete_market_data_ingestion_job(session, job)
    return {
        "job_id": job.id,
        "deleted": True,
        "deleted_job_count": int(deleted_counts["deleted_job_count"]),
        "deleted_item_count": int(deleted_counts["deleted_item_count"]),
        "status": "deleted",
        "forced": bool(force and job.status in ACTIVE_MARKET_DATA_JOB_STATUSES),
    }

def delete_market_data_ingestion_job_record(job_id: int, *, force: bool = False) -> dict[str, object]:
    """删除导入任务；force=True 时允许直接清除排队中、执行中或取消中的任务。"""

    with managed_session() as session:
        job = get_market_data_ingestion_job(session, job_id)
        if job is None:
            return {
                "job_id": job_id,
                "deleted": False,
                "deleted_job_count": 0,
                "deleted_item_count": 0,
                "status": "not_found",
                "forced": False,
            }
        result = _delete_market_data_job_with_policy(session, job, force=force)
        if not result["deleted"]:
            return result
        session.commit()
        return result

def delete_market_data_ingestion_jobs(
    job_ids: list[int],
    *,
    force: bool = False,
    delete_all: bool = False,
) -> dict[str, object]:
    """批量删除导入任务；可按指定列表删除，也可一键清空页面可见任务。"""

    with managed_session() as session:
        jobs = session.scalars(
            select(DataIngestionJob).order_by(DataIngestionJob.requested_at.desc(), DataIngestionJob.id.desc())
        ).all()
        job_map = {job.id: job for job in jobs}
        visible_job_ids = [
            job.id
            for job in job_map.values()
            if job is not None
        ]
        normalized_job_ids = sorted({int(job_id) for job_id in job_ids if int(job_id) > 0}, reverse=True)
        target_job_ids = visible_job_ids if delete_all else normalized_job_ids
        results: list[dict[str, object]] = []
        deleted_count = 0
        deleted_job_count = 0
        deleted_item_count = 0

        for job_id in target_job_ids:
            job = job_map.get(job_id)
            if job is None:
                results.append(
                    {
                        "job_id": job_id,
                        "deleted": False,
                        "deleted_job_count": 0,
                        "deleted_item_count": 0,
                        "status": "not_found",
                        "forced": False,
                    }
                )
                continue
            result = _delete_market_data_job_with_policy(session, job, force=force)
            results.append(result)
            if result["deleted"]:
                deleted_count += 1
                deleted_job_count += int(result["deleted_job_count"])
                deleted_item_count += int(result["deleted_item_count"])

        if deleted_count > 0:
            session.commit()

        status = "deleted" if results and all(item["deleted"] for item in results) else "partial"
        if not results:
            status = "empty"
        return {
            "requested_count": len(target_job_ids),
            "deleted_count": deleted_count,
            "deleted_job_count": deleted_job_count,
            "deleted_item_count": deleted_item_count,
            "force": force,
            "delete_all": delete_all,
            "status": status,
            "results": results,
        }

def _build_stale_runtime_message(started_at: datetime | None, now: datetime) -> str:
    if started_at is None:
        return "任务长时间停留在运行中，平台已按超时失败收尾。"
    elapsed_seconds = max(0, int((now - started_at).total_seconds()))
    elapsed_minutes = max(1, elapsed_seconds // 60)
    return f"任务已连续运行约 {elapsed_minutes} 分钟仍未结束，平台已按超时失败收尾。"

def reconcile_stale_market_data_runtime(now: datetime | None = None) -> dict[str, int]:
    """对账明显已经失活的行情同步任务，避免页面长期显示伪运行态。"""

    current_time = now or datetime.now(UTC)
    stale_before = current_time - _STALE_MARKET_DATA_RUNTIME_TIMEOUT
    result = {
        "stale_ingestion_jobs": 0,
        "stale_ingestion_items": 0,
    }
    try:
        with managed_session() as session:
            stale_jobs = session.scalars(
                select(DataIngestionJob)
                .where(DataIngestionJob.status.in_(tuple(ACTIVE_MARKET_DATA_JOB_STATUSES)))
                .where(DataIngestionJob.completed_at.is_(None))
                .where(DataIngestionJob.started_at.is_not(None))
                .where(DataIngestionJob.started_at <= stale_before)
                .order_by(DataIngestionJob.started_at, DataIngestionJob.id)
            ).all()
            for job in stale_jobs:
                item_rows = session.scalars(
                    select(DataIngestionJobItem)
                    .where(DataIngestionJobItem.job_id == job.id)
                    .order_by(DataIngestionJobItem.id)
                ).all()
                stale_message = _build_stale_runtime_message(job.started_at, current_time)
                stale_item_count = 0
                item_statuses: list[str] = []
                for item in item_rows:
                    if item.status in _ACTIVE_MARKET_DATA_ITEM_STATUSES:
                        item.status = "cancelled" if job.status == "cancel_requested" else "failed"
                        item.stage = "completed" if item.status == "cancelled" else "failed"
                        item.error_message = stale_message
                        item.completed_at = current_time
                        stale_item_count += 1
                    item_statuses.append(str(item.status or ""))
                final_status = _final_status_from_item_statuses(
                    item_statuses,
                    default_completed_status="succeeded" if job.rows_inserted or job.rows_updated else "completed",
                )
                if job.status == "cancel_requested":
                    final_status = "cancelled"
                job.status = final_status
                job.targets_total = max(int(job.targets_total or 0), len(item_rows), 1)
                job.targets_completed = len(item_rows) if item_rows else job.targets_total
                job.error_count = sum(1 for status in item_statuses if status in {"failed", "partially_failed"})
                job.completed_at = current_time
                if final_status in {"failed", "partially_failed"}:
                    job.error_message = job.error_message or stale_message
                elif final_status == "cancelled":
                    job.error_message = job.error_message or "任务已取消。"
                else:
                    job.error_message = ""
                job.summary_json = {
                    **dict(job.summary_json or {}),
                    "stale_runtime_reconciled": True,
                    "stale_runtime_reconciled_at": current_time.isoformat(sep=" "),
                    "stale_runtime_timeout_seconds": int(_STALE_MARKET_DATA_RUNTIME_TIMEOUT.total_seconds()),
                }
                result["stale_ingestion_jobs"] += 1
                result["stale_ingestion_items"] += stale_item_count

            if any(result.values()):
                session.commit()
    except Exception:
        logger.warning("reconcile_stale_market_data_runtime 异常，已返回部分结果", exc_info=True)
        return result
    return result
