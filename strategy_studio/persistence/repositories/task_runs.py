from __future__ import annotations

"""CLI 任务编排运行仓储。"""

from datetime import UTC, datetime
from typing import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session, load_only, selectinload

from strategy_studio.persistence.models import TaskRun, TaskRunItem


TERMINAL_TASK_STATUSES = {"succeeded", "failed", "cancelled"}

_TASK_RUN_SUMMARY_COLUMNS = (
    TaskRun.id,
    TaskRun.run_key,
    TaskRun.source_path,
    TaskRun.source_hash,
    TaskRun.version,
    TaskRun.status,
    TaskRun.requested_by,
    TaskRun.total_items,
    TaskRun.completed_items,
    TaskRun.failed_items,
    TaskRun.error_message,
    TaskRun.created_at,
    TaskRun.started_at,
    TaskRun.completed_at,
    TaskRun.updated_at,
)

_TASK_RUN_DETAIL_COLUMNS = _TASK_RUN_SUMMARY_COLUMNS + (
    TaskRun.summary_json,
    TaskRun.config_json,
    TaskRun.runtime_config_json,
)

_TASK_RUN_ITEM_DETAIL_COLUMNS = (
    TaskRunItem.id,
    TaskRunItem.item_order,
    TaskRunItem.name,
    TaskRunItem.kind,
    TaskRunItem.status,
    TaskRunItem.progress_pct,
    TaskRunItem.stage_key,
    TaskRunItem.stage_message,
    TaskRunItem.job_kind,
    TaskRunItem.job_id,
    TaskRunItem.report_id,
    TaskRunItem.export_path,
    TaskRunItem.error_message,
    TaskRunItem.started_at,
    TaskRunItem.completed_at,
)


def utc_now() -> datetime:
    return datetime.now(UTC)


def create_task_run(
    session: Session,
    *,
    run_key: str,
    source_path: str,
    source_hash: str,
    version: int,
    config_json: dict[str, object],
    runtime_config_json: dict[str, object],
    requested_by: str = "cli",
) -> TaskRun:
    run = TaskRun(
        run_key=run_key,
        source_path=source_path,
        source_hash=source_hash,
        version=version,
        status="queued",
        requested_by=requested_by,
        config_json=config_json,
        runtime_config_json=runtime_config_json,
        summary_json={},
        total_items=0,
        completed_items=0,
        failed_items=0,
    )
    session.add(run)
    session.flush()
    return run


def create_task_run_item(
    session: Session,
    *,
    run: TaskRun,
    item_order: int,
    kind: str,
    name: str,
    config_json: dict[str, object],
) -> TaskRunItem:
    item = TaskRunItem(
        run=run,
        item_order=item_order,
        kind=kind,
        name=name,
        status="queued",
        progress_pct=0.0,
        stage_key="queued",
        stage_message="任务已进入 CLI 编排队列。",
        config_json=config_json,
        result_json={},
    )
    session.add(item)
    session.flush()
    return item


def get_task_run(session: Session, run_id: int) -> TaskRun | None:
    return session.scalar(
        select(TaskRun)
        .options(selectinload(TaskRun.items))
        .where(TaskRun.id == run_id)
    )


def get_task_run_by_key(session: Session, run_key: str) -> TaskRun | None:
    return session.scalar(
        select(TaskRun)
        .options(
            load_only(*_TASK_RUN_DETAIL_COLUMNS),
            selectinload(TaskRun.items).load_only(*_TASK_RUN_ITEM_DETAIL_COLUMNS),
        )
        .where(TaskRun.run_key == run_key)
    )


def get_task_run_item(session: Session, item_id: int) -> TaskRunItem | None:
    return session.get(TaskRunItem, item_id)


def list_task_run_items(session: Session, run_id: int) -> list[TaskRunItem]:
    return list(
        session.scalars(
            select(TaskRunItem)
            .where(TaskRunItem.run_id == run_id)
            .order_by(TaskRunItem.item_order)
        )
    )


def mark_task_run_started(session: Session, run: TaskRun) -> None:
    run.status = "running"
    run.started_at = run.started_at or utc_now()
    run.updated_at = utc_now()
    session.flush()


def mark_task_run_item_submitted(
    session: Session,
    item: TaskRunItem,
    *,
    job_kind: str,
    job_id: int,
    stage_message: str,
) -> None:
    item.status = "running"
    item.progress_pct = max(float(item.progress_pct or 0.0), 1.0)
    item.stage_key = "submitted"
    item.stage_message = stage_message
    item.job_kind = job_kind
    item.job_id = job_id
    item.started_at = item.started_at or utc_now()
    item.updated_at = utc_now()
    session.flush()


def update_task_run_item_progress(
    session: Session,
    item: TaskRunItem,
    *,
    status: str,
    progress_pct: float,
    stage_key: str,
    stage_message: str,
    result_json: dict[str, object] | None = None,
    error_message: str = "",
    report_id: int | None = None,
    export_path: str | None = None,
) -> None:
    item.status = status
    item.progress_pct = max(0.0, min(100.0, float(progress_pct)))
    item.stage_key = stage_key
    item.stage_message = stage_message
    item.error_message = error_message
    if result_json is not None:
        item.result_json = result_json
    if report_id is not None:
        item.report_id = report_id
    if export_path is not None:
        item.export_path = export_path
    if status in TERMINAL_TASK_STATUSES:
        item.completed_at = item.completed_at or utc_now()
    item.updated_at = utc_now()
    session.flush()


def list_task_runs(session: Session, *, limit: int = 50) -> list[TaskRun]:
    """返回最近 N 条 CLI 任务编排运行记录，按 ``created_at`` 倒序。"""

    bounded_limit = max(1, min(int(limit or 50), 200))
    return list(
        session.scalars(
            select(TaskRun)
            .options(load_only(*_TASK_RUN_SUMMARY_COLUMNS))
            .order_by(TaskRun.created_at.desc(), TaskRun.id.desc())
            .limit(bounded_limit)
        )
    )


def recalculate_task_run_status(session: Session, run: TaskRun, items: Iterable[TaskRunItem] | None = None) -> None:
    materialized = list(items) if items is not None else list_task_run_items(session, run.id)
    total = len(materialized)
    completed = sum(1 for item in materialized if item.status == "succeeded")
    failed = sum(1 for item in materialized if item.status in {"failed", "cancelled"})
    active = sum(1 for item in materialized if item.status in {"queued", "running"})

    run.total_items = total
    run.completed_items = completed
    run.failed_items = failed
    run.summary_json = {
        "total_items": total,
        "completed_items": completed,
        "failed_items": failed,
        "active_items": active,
    }
    if total and completed == total:
        run.status = "succeeded"
        run.completed_at = run.completed_at or utc_now()
        run.error_message = ""
    elif failed:
        run.status = "failed"
        run.completed_at = run.completed_at or utc_now()
        first_error = next((item.error_message for item in materialized if item.error_message), "")
        run.error_message = first_error or "CLI 任务编排存在失败项。"
    elif active:
        run.status = "running"
    else:
        run.status = "queued"
    run.updated_at = utc_now()
    session.flush()
