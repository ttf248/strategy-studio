"""Add max_drawdown and max_drawdown_time columns to market_data_signal_segments.

Revision ID: 20260702_0003
Revises: 20260702_0002
Create Date: 2026-07-02

为每个信号闭环区间补充最大回撤指标，同时记录回撤时间点，
供前端 signals 页面展示区间风险。
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260702_0003"
down_revision = "20260702_0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "market_data_signal_segments",
        sa.Column("max_drawdown", sa.Float(), nullable=True),
    )
    op.add_column(
        "market_data_signal_segments",
        sa.Column("max_drawdown_time", sa.DateTime(timezone=False), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("market_data_signal_segments", "max_drawdown_time")
    op.drop_column("market_data_signal_segments", "max_drawdown")
