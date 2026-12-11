from __future__ import annotations

"""信号预览筛选方案仓储。"""

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from strategy_studio.persistence.models import SignalSegmentFilterPreset, utc_now


def _serialize(preset: SignalSegmentFilterPreset) -> dict[str, object]:
    return {
        "id": int(preset.id),
        "name": str(preset.name or ""),
        "scope": str(preset.scope or "global"),
        "payload": dict(preset.payload_json or {}),
        "created_at": preset.created_at.isoformat(sep=" ") if preset.created_at else "",
        "updated_at": preset.updated_at.isoformat(sep=" ") if preset.updated_at else "",
    }


def list_filter_presets(
    session: Session,
    *,
    scope: str | None = None,
) -> list[dict[str, object]]:
    """按名称升序列出全部筛选方案，scope 可选过滤。"""

    statement = select(SignalSegmentFilterPreset).order_by(SignalSegmentFilterPreset.name.asc())
    if scope:
        statement = statement.where(SignalSegmentFilterPreset.scope == scope)
    return [_serialize(preset) for preset in session.scalars(statement).all()]


def upsert_filter_preset(
    session: Session,
    *,
    name: str,
    payload: dict[str, object],
    scope: str = "global",
) -> dict[str, object]:
    """按名称写入方案；已存在则覆盖。返回序列化结果与是否覆盖标记。"""

    normalized_name = str(name or "").strip()
    if not normalized_name:
        raise ValueError("方案名称不能为空。")
    normalized_scope = str(scope or "global").strip() or "global"

    preset = session.scalar(
        select(SignalSegmentFilterPreset).where(SignalSegmentFilterPreset.name == normalized_name)
    )
    overwritten = preset is not None
    if preset is None:
        preset = SignalSegmentFilterPreset(
            name=normalized_name,
            scope=normalized_scope,
            payload_json=dict(payload or {}),
            created_at=utc_now(),
            updated_at=utc_now(),
        )
        session.add(preset)
    else:
        preset.payload_json = dict(payload or {})
        preset.scope = normalized_scope
        preset.updated_at = utc_now()
    session.flush()
    serialized = _serialize(preset)
    serialized["overwritten"] = overwritten
    return serialized


def delete_filter_preset(session: Session, *, preset_id: int) -> bool:
    """按 ID 删除方案；不存在时返回 False。"""

    preset = session.get(SignalSegmentFilterPreset, int(preset_id))
    if preset is None:
        return False
    session.delete(preset)
    session.flush()
    return True
