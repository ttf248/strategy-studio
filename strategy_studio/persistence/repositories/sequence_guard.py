from __future__ import annotations

"""PostgreSQL 自增序列保护。

衍生事实表大量使用 ON CONFLICT upsert。即使最终没有新增行，serial 序列也会
消耗号段，长期运行后可能出现“sequence 已打满，但表内 id 还有大量空位”的情
况。这里在真正写入前检测并把序列回拨到当前 MAX(id)，优先保证运行链路可继
续执行。
"""

from loguru import logger
from sqlalchemy import text
from sqlalchemy.orm import Session

_INTEGER_SEQUENCE_MAX = 2147483647
_SESSION_SEQUENCE_HEALTH_KEY = "_rewind_sequence_guard_healthy"


def _mark_sequence_healthy(session: Session, sequence_name: str) -> None:
    info = getattr(session, "info", None)
    if info is None:
        return
    healthy = info.setdefault(_SESSION_SEQUENCE_HEALTH_KEY, set())
    healthy.add(sequence_name)


def _is_sequence_known_healthy(session: Session, sequence_name: str) -> bool:
    info = getattr(session, "info", None)
    if info is None:
        return False
    healthy = info.get(_SESSION_SEQUENCE_HEALTH_KEY)
    return isinstance(healthy, set) and sequence_name in healthy


def rewind_exhausted_integer_sequence(
    session: Session,
    *,
    table_name: str,
    sequence_name: str,
    pk_column: str = "id",
) -> bool:
    """当 int4 序列已耗尽但表内仍有空余号段时，回拨到当前 MAX(id)。

    返回 True 表示本次执行了 setval，False 表示无需处理。

    同一会话内首次确认 sequence 仍有余量（``last_value < max_value``）后，
    后续同 sequence 调用直接走 in-memory 健康缓存，避免每次 upsert 都
    发起 2 次往返（pg_sequences + 表 max_id 试探）。
    """

    if _is_sequence_known_healthy(session, sequence_name):
        return False

    sequence_state = session.execute(
        text(
            """
            SELECT last_value, max_value
            FROM pg_sequences
            WHERE schemaname = current_schema()
              AND sequencename = :sequence_name
            """
        ),
        {"sequence_name": sequence_name},
    ).mappings().one_or_none()
    if sequence_state is None:
        return False

    last_value = int(sequence_state["last_value"] or 0)
    max_value = int(sequence_state["max_value"] or _INTEGER_SEQUENCE_MAX)
    if last_value < max_value:
        _mark_sequence_healthy(session, sequence_name)
        return False

    max_id = int(
        session.execute(
            text(f'SELECT COALESCE(MAX("{pk_column}"), 0) AS max_id FROM "{table_name}"')
        ).scalar_one()
        or 0
    )
    if max_id >= max_value:
        return False

    if max_id <= 0:
        session.execute(
            text("SELECT setval(to_regclass(:sequence_name), 1, false)"),
            {"sequence_name": sequence_name},
        )
        next_value = 1
    else:
        session.execute(
            text("SELECT setval(to_regclass(:sequence_name), :seed, true)"),
            {"sequence_name": sequence_name, "seed": max_id},
        )
        next_value = max_id + 1

    logger.warning(
        "检测到 PostgreSQL 序列已耗尽，已自动回拨: table={} sequence={} max_id={} next_value={}",
        table_name,
        sequence_name,
        max_id,
        next_value,
    )
    return True
