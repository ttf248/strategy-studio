from __future__ import annotations

"""数据处理成功水位仓储。"""

from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from strategy_studio.persistence.models import DataProcessingWatermark, utc_now


def list_processing_watermarks(
    session: Session,
    *,
    domain: str,
    process_key: str,
    entity_keys: list[str],
) -> dict[str, DataProcessingWatermark]:
    normalized_keys = [str(item or "").strip() for item in entity_keys if str(item or "").strip()]
    if not normalized_keys:
        return {}
    rows = session.scalars(
        select(DataProcessingWatermark)
        .where(DataProcessingWatermark.domain == domain)
        .where(DataProcessingWatermark.process_key == process_key)
        .where(DataProcessingWatermark.entity_key.in_(normalized_keys))
    ).all()
    return {row.entity_key: row for row in rows}


def upsert_processing_watermark(
    session: Session,
    *,
    domain: str,
    process_key: str,
    entity_key: str,
    success_date: date,
    entity_label: str = "",
    provider_key: str = "",
    source_key: str = "",
    market: str = "",
    summary_json: dict[str, object] | None = None,
    success_at: datetime | None = None,
) -> DataProcessingWatermark:
    normalized_entity_key = str(entity_key or "").strip()
    if not normalized_entity_key:
        raise ValueError("处理水位 entity_key 不能为空。")

    row = session.scalar(
        select(DataProcessingWatermark)
        .where(DataProcessingWatermark.domain == domain)
        .where(DataProcessingWatermark.process_key == process_key)
        .where(DataProcessingWatermark.entity_key == normalized_entity_key)
        .limit(1)
    )
    now = success_at or utc_now()
    if row is None:
        row = DataProcessingWatermark(
            domain=domain,
            process_key=process_key,
            entity_key=normalized_entity_key,
            entity_label=entity_label,
            provider_key=provider_key,
            source_key=source_key,
            market=market,
            success_date=success_date,
            last_success_at=now,
            summary_json=dict(summary_json or {}),
        )
        session.add(row)
    else:
        row.entity_label = entity_label or row.entity_label
        row.provider_key = provider_key or row.provider_key
        row.source_key = source_key or row.source_key
        row.market = market or row.market
        row.success_date = success_date
        row.last_success_at = now
        row.summary_json = dict(summary_json or {})
        row.updated_at = now
    session.flush()
    return row
