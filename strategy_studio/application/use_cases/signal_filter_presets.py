"""信号切片过滤方案（preset）用例。

开 session → 调仓储 → 返回行 / bool，集中事务边界，让 API 边缘只剩
HTTP 协议层。
"""

from __future__ import annotations

from strategy_studio.persistence.repositories import signal_filter_presets as _preset_repo
from strategy_studio.persistence.session import managed_session


__all__ = [
    "list_signal_filter_presets",
    "upsert_signal_filter_preset",
    "delete_signal_filter_preset",
]


def list_signal_filter_presets(*, scope: str | None = None) -> list[dict[str, object]]:
    """按 scope 列出 preset；``scope=None`` 返回全局共享 + 调用方私有。"""

    with managed_session() as session:
        return list(_preset_repo.list_filter_presets(session, scope=scope))


def upsert_signal_filter_preset(
    *,
    name: str,
    payload: dict[str, object],
    scope: str = "global",
) -> dict[str, object]:
    """按 ``(scope, name)`` 唯一 upsert；返回最新记录 + ``overwritten`` 标记。"""

    with managed_session() as session:
        result = _preset_repo.upsert_filter_preset(
            session, name=name, payload=payload, scope=scope
        )
        session.commit()
    return result


def delete_signal_filter_preset(*, preset_id: int) -> bool:
    """按主键删除 preset；返回是否实际命中行。"""

    with managed_session() as session:
        deleted = _preset_repo.delete_filter_preset(session, preset_id=preset_id)
        session.commit()
    return bool(deleted)