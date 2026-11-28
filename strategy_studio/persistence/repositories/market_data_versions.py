"""行情序列的事务级来源版本锁；所有写入遵循 series_id 升序。"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from strategy_studio.persistence.models import MarketDataSeries
from strategy_studio.persistence.repositories.job_leases import guard_task_lease


@dataclass(frozen=True, slots=True)
class MarketDataSourceVersion:
    revision: int
    dirty_from: datetime | None
    change_kind: str
    first_bar_time: datetime | None
    last_bar_time: datetime | None


def lock_market_data_sources(
    session: Session, series_ids: list[int],
) -> dict[int, MarketDataSourceVersion]:
    """在调用者事务内锁定来源，直接读取列以避开 ORM identity map 的旧值。"""
    ids = sorted(set(int(value) for value in series_ids))
    if not ids:
        return {}
    guard_task_lease(session)
    with session.no_autoflush:
        rows = session.execute(
            select(
                MarketDataSeries.id, MarketDataSeries.content_revision,
                MarketDataSeries.content_dirty_from, MarketDataSeries.content_change_kind,
                MarketDataSeries.first_bar_time, MarketDataSeries.last_bar_time,
            )
            .where(MarketDataSeries.id.in_(ids))
            .order_by(MarketDataSeries.id)
            .with_for_update()
        )
    return {
        int(row.id): MarketDataSourceVersion(
            revision=max(1, int(row.content_revision or 1)),
            dirty_from=row.content_dirty_from,
            change_kind=str(row.content_change_kind or "clean"),
            first_bar_time=row.first_bar_time,
            last_bar_time=row.last_bar_time,
        )
        for row in rows
    }
