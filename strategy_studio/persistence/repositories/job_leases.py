"""任务执行租约与事务写入栅栏；进程展示名称不参与所有权判断。"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar, copy_context
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Iterator

from sqlalchemy import event, select
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import TextClause

from strategy_studio.persistence.models import BacktestJob, DataIngestionJob


class LeaseLostError(RuntimeError):
    """当前执行尝试已失去租约，必须停止且不能覆盖新的执行结果。"""


@dataclass(frozen=True, slots=True)
class TaskLease:
    kind: str
    task_id: int
    token: str


_ACTIVE_LEASE: ContextVar[TaskLease | None] = ContextVar("active_task_lease", default=None)
_GUARD_KEY = "strategy_studio_task_lease_guard"


@contextmanager
def task_lease_scope(lease: TaskLease | None) -> Iterator[None]:
    marker = _ACTIVE_LEASE.set(lease)
    try:
        yield
    finally:
        _ACTIVE_LEASE.reset(marker)


def current_task_lease() -> TaskLease | None:
    return _ACTIVE_LEASE.get()


def submit_with_lease(executor, function, /, *args, **kwargs):
    """每次提交复制独立上下文；写库线程继承调用者的任务身份。"""
    return executor.submit(copy_context().run, function, *args, **kwargs)


def guard_task_lease(session: Session, lease: TaskLease | None = None) -> None:
    """在原写事务内锁定任务并校验租约，不增加提交点或锁住纯读请求。"""
    expected = lease if lease is not None else current_task_lease()
    if expected is None:
        return
    transaction = session.get_nested_transaction() or session.get_transaction()
    if transaction is not None and session.info.get(_GUARD_KEY) == (transaction, expected):
        return
    model = DataIngestionJob if expected.kind == "market_data" else BacktestJob
    statement = (
        select(model.id)
        .where(
            model.id == expected.task_id,
            model.lease_owner == expected.token,
            model.lease_expires_at > datetime.now(UTC),
            model.status.in_(("running", "cancel_requested")),
        )
        .with_for_update()
    )
    with session.no_autoflush:
        owned_id = session.scalar(statement)
    if owned_id is None:
        raise LeaseLostError(f"任务租约已失效: kind={expected.kind} task_id={expected.task_id}")
    transaction = session.get_nested_transaction() or session.get_transaction()
    session.info[_GUARD_KEY] = (transaction, expected)


@event.listens_for(Session, "before_flush")
def _guard_orm_flush(session, _flush_context, _instances) -> None:
    if session.new or session.dirty or session.deleted:
        guard_task_lease(session)


@event.listens_for(Session, "do_orm_execute")
def _guard_bulk_write(state) -> None:
    statement = state.statement
    writes = bool(getattr(statement, "is_dml", False))
    if isinstance(statement, TextClause):
        prefix = statement.text.lstrip().split(None, 1)[0].upper() if statement.text.strip() else ""
        writes = prefix in {"INSERT", "UPDATE", "DELETE", "MERGE", "WITH", "TRUNCATE"}
    if writes:
        guard_task_lease(state.session)


@event.listens_for(Session, "after_transaction_end")
def _clear_transaction_guard(session, transaction) -> None:
    guarded = session.info.get(_GUARD_KEY)
    if guarded is not None and guarded[0] is transaction:
        session.info.pop(_GUARD_KEY, None)
