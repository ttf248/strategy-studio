"""事务内的行情来源版本锁。"""

from dataclasses import dataclass

from sqlalchemy.orm import Session

from strategy_studio.persistence.repositories.market_data_versions import lock_market_data_sources


class DerivativeSourceConflict(RuntimeError):
    """计算输入已被新行情替换；必须回滚并重新读取计算，不能只更新水位。"""


@dataclass(frozen=True)
class DerivativeSourceGuard:
    session: Session
    transaction: object
    revisions: dict[int, int]


def lock_derivative_sources(session: Session, revisions: dict[int, int]) -> DerivativeSourceGuard:
    """在任何派生 DML 前，按固定顺序锁定整个事务涉及的行情来源。"""
    if any(int(revision) < 1 for revision in revisions.values()):
        raise ValueError("派生计算必须绑定正整数 source_revision。")
    current = lock_market_data_sources(session, list(revisions))
    conflicts = [
        sid for sid, revision in revisions.items()
        if sid not in current or current[sid].revision != revision
    ]
    if conflicts:
        raise DerivativeSourceConflict(f"行情来源版本已变化或丢失：series_id={sorted(conflicts)}")
    return DerivativeSourceGuard(session, (session.get_nested_transaction() or session.get_transaction()), dict(revisions))
