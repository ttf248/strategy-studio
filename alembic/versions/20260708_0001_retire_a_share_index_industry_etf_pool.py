"""Retire A-share index industry ETF symbol pool.

Revision ID: 20260708_0001
Revises: 20260703_0001

退役 `a_share_index_industry_etf_2026_hot` 固定研究池，并同步清理其成员
已生成的信号点、信号事件、信号闭环段和信号计算运行记录。行情 K 线、指标和
instrument/series 事实数据保留，避免影响其他研究池或手工任务复用。
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260708_0001"
down_revision = "20260703_0001"
branch_labels = None
depends_on = None

_RETIRED_POOL_KEY = "a_share_index_industry_etf_2026_hot"


def _create_retired_pool_series_table() -> None:
    op.execute("DROP TABLE IF EXISTS pg_temp.retired_pool_series_ids")
    op.execute(
        sa.text(
            """
            CREATE TEMPORARY TABLE retired_pool_series_ids ON COMMIT DROP AS
            SELECT DISTINCT market_data_series.id AS series_id
            FROM market_data_series
            JOIN instruments ON instruments.id = market_data_series.instrument_id
            JOIN symbol_pool_members ON symbol_pool_members.symbol = instruments.symbol
            JOIN symbol_pools ON symbol_pools.id = symbol_pool_members.pool_id
            WHERE symbol_pools.pool_key = :pool_key
            """
        ).bindparams(pool_key=_RETIRED_POOL_KEY)
    )
    op.execute("CREATE INDEX ix_retired_pool_series_ids ON retired_pool_series_ids (series_id)")


def _delete_signal_table(table_name: str) -> None:
    op.execute(
        sa.text(
            f"""
            DELETE FROM {table_name} AS target
            USING retired_pool_series_ids AS retired
            WHERE target.series_id = retired.series_id
            """
        )
    )


def upgrade() -> None:
    _create_retired_pool_series_table()

    for table_name in (
        "market_data_signal_points",
        "market_data_signal_events",
        "market_data_signal_segments",
        "signal_calculation_runs",
    ):
        _delete_signal_table(table_name)

    op.execute(
        sa.text("DELETE FROM symbol_pools WHERE pool_key = :pool_key").bindparams(
            pool_key=_RETIRED_POOL_KEY
        )
    )


def downgrade() -> None:
    # 退役池来源快照已经从代码移除，迁移回滚不重建历史池和信号派生数据。
    pass
