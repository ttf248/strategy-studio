"""行情父子任务终态聚合；由调用方持有事务。"""
from __future__ import annotations

from strategy_studio.domains.market_data.yahoo_sync import _compact_log_value
from strategy_studio.domains.market_data.execution_context import _seconds_since
from collections import Counter
from datetime import UTC, datetime
from loguru import logger
from sqlalchemy import select
from strategy_studio.persistence.models import DataIngestionJob
from strategy_studio.domains.market_data.job_summary import (
    child_skipped_symbol_samples as _child_skipped_symbol_samples,
    normalize_child_job_ids as _normalize_child_job_ids,
    summarize_ingestion_children as _summarize_ingestion_children,
)

def _refresh_ingestion_parent(session, parent_job_id: int | None) -> None:
    """按单合约子任务终态聚合批量下载父任务。"""

    if parent_job_id is None:
        return
    parent = session.get(DataIngestionJob, parent_job_id)
    if parent is None:
        return
    summary_json = dict(parent.summary_json or {})
    tracked_child_ids = _normalize_child_job_ids(summary_json.get("child_ingestion_job_ids"))
    if tracked_child_ids:
        children_by_id = {
            int(child.id): child
            for child in session.scalars(
                select(DataIngestionJob)
                .where(DataIngestionJob.id.in_(tracked_child_ids))
                .order_by(DataIngestionJob.id)
            )
        }
        children = [children_by_id[child_id] for child_id in tracked_child_ids if child_id in children_by_id]
    else:
        children = list(
            session.scalars(
                select(DataIngestionJob)
                .where(DataIngestionJob.parent_job_id == parent_job_id)
                .order_by(DataIngestionJob.id)
            )
        )
    terminal = {"succeeded", "completed", "skipped", "failed", "partially_failed", "cancelled"}
    success = {"succeeded", "completed", "skipped"}
    child_totals = {
        int(child.id): max(
            int(
                dict(getattr(child, "summary_json", None) or {}).get("symbols_total")
                or getattr(child, "targets_total", 0)
                or 0
            ),
            1,
        )
        for child in children
    }
    total_targets = sum(child_totals.values())
    completed = 0
    for child in children:
        child_total = child_totals[int(child.id)]
        if child.status in terminal:
            completed += child_total
        else:
            completed += min(
                int(
                    dict(getattr(child, "summary_json", None) or {}).get("symbols_processed")
                    or getattr(child, "targets_completed", 0)
                    or 0
                ),
                child_total,
            )
    status_failed = sum(1 for child in children if child.status in terminal and child.status not in success)
    child_counts = _summarize_ingestion_children(children, terminal_statuses=terminal, success_statuses=success)
    failed = int(child_counts["symbols_failed"])
    derivative_failed = int(child_counts["symbols_derivative_failed"])
    skipped = int(child_counts["symbols_skipped"])
    skipped_samples = _child_skipped_symbol_samples(children)
    parent.targets_total = total_targets
    parent.targets_completed = completed
    parent.rows_inserted = sum(int(child.rows_inserted or 0) for child in children)
    parent.rows_updated = sum(int(child.rows_updated or 0) for child in children)
    parent.error_count = failed + derivative_failed
    parent.status = "running" if completed < total_targets else ("succeeded" if status_failed == 0 else "partially_failed")
    parent.started_at = parent.started_at or datetime.now(UTC)
    parent.completed_at = datetime.now(UTC) if completed == total_targets else None
    if completed == total_targets:
        if failed:
            parent.error_message = _first_child_error_message(children) or f"批量行情 pipeline 有 {failed} 个标的下载/入库失败。"
        elif derivative_failed:
            parent.error_message = (
                _first_child_error_message(children)
                or f"K 线已入库，但有 {derivative_failed} 个标的的指标/信号派生失败。"
            )
        else:
            parent.error_message = ""
    parent.summary_json = {
        **summary_json,
        "symbols_total": total_targets,
        "symbols_processed": completed,
        "symbols_failed": failed,
        "symbols_derivative_failed": derivative_failed,
        "derivative_failed": derivative_failed,
        "symbols_skipped": skipped,
        "skipped_symbol_samples": skipped_samples,
        "skipped_symbols_by_process_date": skipped_samples,
        "progress_pct": round(completed / total_targets * 100, 2) if total_targets else 100.0,
    }
    if children:
        log_step = max(1, total_targets // 4)
        should_log = completed in {1, total_targets} or (completed > 0 and completed % log_step == 0)
        if should_log:
            status_counts = Counter(str(child.status or "") for child in children)
            logger.info(
                "批量父任务进度: parent_job={} workflow={} status={} completed={}/{} queued={} running={} "
                "cancel_requested={} cancelled={} failed={} partially_failed={} succeeded={} elapsed={}s",
                parent.id,
                _compact_log_value(getattr(parent, "workflow_type", "")),
                parent.status,
                completed,
                total_targets,
                status_counts.get("queued", 0),
                status_counts.get("running", 0),
                status_counts.get("cancel_requested", 0),
                status_counts.get("cancelled", 0),
                status_counts.get("failed", 0),
                status_counts.get("partially_failed", 0),
                status_counts.get("succeeded", 0) + status_counts.get("completed", 0) + status_counts.get("skipped", 0),
                _seconds_since(getattr(parent, "started_at", None)),
            )

def _first_child_error_message(children: list[DataIngestionJob]) -> str:
    for child in children:
        message = str(child.error_message or "").strip()
        if message:
            return message
    return ""
