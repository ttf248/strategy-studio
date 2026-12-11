from __future__ import annotations

"""跨任务数据处理成功水位服务。"""

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from strategy_studio.persistence.repositories.processing_watermarks import (
    list_processing_watermarks,
    upsert_processing_watermark,
)

# 业务日期以本地时区（Asia/Shanghai）划分：与历史调度时区保持一致，
# 避免老数据的水位日期与新计算的日期错位。
DEFAULT_PROCESSING_TIMEZONE = "Asia/Shanghai"

MARKET_DATA_PIPELINE_PROCESS_KEY = "yahoo_pipeline_all_with_derivatives"
MACRO_SERIES_PROCESS_KEY = "macro_series_ingestion"


def current_processing_business_date(now: datetime | None = None) -> date:
    """返回用于同步去重的业务日期。

    调度器以 Asia/Shanghai 为准，因此这里也使用同一时区；数据库时间仍然保持 UTC。
    """

    timezone = ZoneInfo(DEFAULT_PROCESSING_TIMEZONE)
    current = now or datetime.now(UTC)
    if current.tzinfo is None:
        current = current.replace(tzinfo=UTC)
    return current.astimezone(timezone).date()


def success_date_for_business_date(business_date: date) -> date:
    """计算落库成功日期；周五处理成功直接覆盖到周日。"""

    if business_date.weekday() == 4:
        return business_date + timedelta(days=2)
    return business_date


def processing_success_dates(now: datetime | None = None) -> tuple[date, date]:
    business_date = current_processing_business_date(now)
    return business_date, success_date_for_business_date(business_date)


def list_already_processed_entities(
    session: Session,
    *,
    domain: str,
    process_key: str,
    entity_keys: Iterable[str],
    summary_matches: dict[str, object] | None = None,
    now: datetime | None = None,
) -> set[str]:
    keys = [str(item or "").strip() for item in entity_keys if str(item or "").strip()]
    if not keys:
        return set()
    business_date = current_processing_business_date(now)
    watermarks = list_processing_watermarks(
        session,
        domain=domain,
        process_key=process_key,
        entity_keys=keys,
    )
    matched_keys: set[str] = set()
    expected_summary = dict(summary_matches or {})
    for key, row in watermarks.items():
        if row.success_date is None or row.success_date < business_date:
            continue
        summary = dict(row.summary_json or {})
        if expected_summary and any(summary.get(name) != value for name, value in expected_summary.items()):
            continue
        matched_keys.add(key)
    return matched_keys


def mark_entity_processed(
    session: Session,
    *,
    domain: str,
    process_key: str,
    entity_key: str,
    entity_label: str = "",
    provider_key: str = "",
    source_key: str = "",
    market: str = "",
    summary_json: dict[str, object] | None = None,
    now: datetime | None = None,
) -> None:
    _business_date, success_date = processing_success_dates(now)
    upsert_processing_watermark(
        session,
        domain=domain,
        process_key=process_key,
        entity_key=entity_key,
        entity_label=entity_label,
        provider_key=provider_key,
        source_key=source_key,
        market=market,
        success_date=success_date,
        summary_json=summary_json,
        success_at=now,
    )

