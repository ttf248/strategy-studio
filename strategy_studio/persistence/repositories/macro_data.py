from __future__ import annotations

"""宏观数据仓储。"""

from datetime import datetime

import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from strategy_studio.persistence.models import MacroDataIngestionRun, MacroDataPoint, MacroDataSeries, utc_now
from strategy_studio.domains.macro_data.catalog import MacroSeriesDefinition, macro_series_code, normalize_macro_series_key


def ensure_macro_series(session: Session, definition: MacroSeriesDefinition) -> MacroDataSeries:
    series = session.scalar(select(MacroDataSeries).where(MacroDataSeries.series_key == definition.series_key))
    if series is not None:
        series.series_name = definition.series_name
        series.region = definition.region
        series.category = definition.category
        series.unit = definition.unit
        series.frequency = "daily"
        series.source_key = definition.source_key
        series.source_symbol = definition.source_symbol
        series.source_url = definition.source_url
        series.is_active = True
        series.metadata_json = {"description": definition.description}
        return series
    series = MacroDataSeries(
        series_key=definition.series_key,
        series_name=definition.series_name,
        region=definition.region,
        category=definition.category,
        unit=definition.unit,
        frequency="daily",
        source_key=definition.source_key,
        source_symbol=definition.source_symbol,
        source_url=definition.source_url,
        timezone="UTC",
        is_active=True,
        metadata_json={"description": definition.description},
    )
    session.add(series)
    session.flush()
    return series


def create_macro_ingestion_run(session: Session, series: MacroDataSeries) -> MacroDataIngestionRun:
    run = MacroDataIngestionRun(
        series_id=series.id,
        series_key=series.series_key,
        source_key=series.source_key,
        status="running",
        rows_inserted=0,
        rows_updated=0,
        error_message="",
        summary_json={},
    )
    session.add(run)
    session.flush()
    return run


def upsert_macro_points(session: Session, series: MacroDataSeries, frame: pd.DataFrame) -> tuple[int, int]:
    if frame.empty:
        series.last_ingested_at = utc_now()
        return 0, 0
    normalized = frame.copy()
    normalized["data_date"] = pd.to_datetime(normalized["data_date"]).dt.tz_localize(None)
    normalized["value"] = pd.to_numeric(normalized["value"], errors="coerce")
    normalized.dropna(subset=["data_date", "value"], inplace=True)
    if normalized.empty:
        series.last_ingested_at = utc_now()
        return 0, 0

    rows = [
        {
            "series_id": series.id,
            "data_date": row["data_date"].to_pydatetime() if hasattr(row["data_date"], "to_pydatetime") else row["data_date"],
            "value": float(row["value"]),
            "payload_json": {},
            "ingested_at": utc_now(),
        }
        for row in normalized.to_dict(orient="records")
    ]
    statement = insert(MacroDataPoint).values(rows)
    result = session.execute(
        statement.on_conflict_do_update(
            constraint="uq_macro_data_points_series_date",
            set_={
                "value": statement.excluded.value,
                "payload_json": statement.excluded.payload_json,
                "ingested_at": statement.excluded.ingested_at,
            },
        ).returning(MacroDataPoint.id)
    )
    upserted = len(result.all())
    series.last_data_date = normalized["data_date"].max().to_pydatetime()
    series.last_ingested_at = utc_now()
    # PostgreSQL upsert 这里不区分 insert/update，避免同步前额外扫描全量日期。
    return upserted, 0


def mark_macro_run_succeeded(run: MacroDataIngestionRun, *, rows_inserted: int, rows_updated: int, points_count: int) -> None:
    run.status = "succeeded"
    run.rows_inserted = rows_inserted
    run.rows_updated = rows_updated
    run.completed_at = utc_now()
    run.error_message = ""
    run.summary_json = {
        **dict(run.summary_json or {}),
        "points_count": points_count,
        "quality_status": "empty" if points_count <= 0 else "ok",
    }


def mark_macro_run_failed(run: MacroDataIngestionRun, error_message: str) -> None:
    run.status = "failed"
    run.error_message = error_message
    run.completed_at = utc_now()
    run.summary_json = {
        **dict(run.summary_json or {}),
        "quality_status": "failed",
    }


def list_macro_series(session: Session) -> list[dict[str, object]]:
    rows = session.execute(
        select(
            MacroDataSeries,
            func.count(MacroDataPoint.id).label("point_count"),
        )
        .outerjoin(MacroDataPoint, MacroDataPoint.series_id == MacroDataSeries.id)
        .group_by(MacroDataSeries.id)
        .order_by(MacroDataSeries.category, MacroDataSeries.region, MacroDataSeries.series_key)
    ).all()
    return [
        {
            "id": series.id,
            "series_key": series.series_key,
            "series_code": macro_series_code(series.series_key),
            "series_name": series.series_name,
            "region": series.region,
            "category": series.category,
            "unit": series.unit,
            "frequency": series.frequency,
            "source_key": series.source_key,
            "source_symbol": series.source_symbol,
            "source_url": series.source_url,
            "is_active": bool(series.is_active),
            "last_data_date": series.last_data_date.isoformat(sep=" ") if series.last_data_date else "",
            "last_ingested_at": series.last_ingested_at.isoformat(sep=" ") if series.last_ingested_at else "",
            "point_count": int(point_count or 0),
            "metadata": dict(series.metadata_json or {}),
        }
        for series, point_count in rows
    ]


def list_macro_points(
    session: Session,
    *,
    series_key: str,
    limit: int = 2000,
    start: datetime | None = None,
    end: datetime | None = None,
) -> list[dict[str, object]]:
    series = session.scalar(select(MacroDataSeries).where(MacroDataSeries.series_key == normalize_macro_series_key(series_key)))
    if series is None:
        return []
    statement = select(MacroDataPoint).where(MacroDataPoint.series_id == series.id)
    if start is not None:
        statement = statement.where(MacroDataPoint.data_date >= start)
    if end is not None:
        statement = statement.where(MacroDataPoint.data_date <= end)
    rows = reversed(session.scalars(statement.order_by(MacroDataPoint.data_date.desc()).limit(limit)).all())
    return [
        {
            "series_key": series.series_key,
            "series_code": macro_series_code(series.series_key),
            "series_name": series.series_name,
            "unit": series.unit,
            "data_date": row.data_date.isoformat(sep=" "),
            "value": row.value,
            "payload": row.payload_json,
        }
        for row in rows
    ]


def list_macro_points_batch(
    session: Session,
    *,
    series_keys: list[str],
    limit: int = 2000,
    start: datetime | None = None,
    end: datetime | None = None,
) -> list[dict[str, object]]:
    normalized_keys = [normalize_macro_series_key(item) for item in series_keys if str(item or "").strip()]
    if not normalized_keys:
        return []

    rows = session.scalars(
        select(MacroDataSeries)
        .where(MacroDataSeries.series_key.in_(normalized_keys))
        .order_by(MacroDataSeries.category, MacroDataSeries.region, MacroDataSeries.series_key)
    ).all()

    return [
        {
            "series_key": series.series_key,
            "series_code": macro_series_code(series.series_key),
            "series_name": series.series_name,
            "category": series.category,
            "unit": series.unit,
            "points": list_macro_points(
                session,
                series_key=series.series_key,
                limit=limit,
                start=start,
                end=end,
            ),
        }
        for series in rows
    ]
