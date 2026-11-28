"""Add pnl / cumulative_pnl / cumulative_return_pct to backtest_trades.

Revision ID: 20260625_0020
Revises: 20260625_0019
Create Date: 2026-06-25

报告详情页交易明细升级：新增逐笔盈亏、累计盈亏和累计收益率字段，
让投资者一眼看出每笔交易后的总体盈亏状态。老报告这些字段为 NULL，
前端按 null 容错处理。
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260625_0020"
down_revision = "20260625_0019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("backtest_trades", sa.Column("pnl", sa.Float(), nullable=True))
    op.add_column("backtest_trades", sa.Column("cumulative_pnl", sa.Float(), nullable=True))
    op.add_column("backtest_trades", sa.Column("cumulative_return_pct", sa.Float(), nullable=True))


def downgrade() -> None:
    op.drop_column("backtest_trades", "cumulative_return_pct")
    op.drop_column("backtest_trades", "cumulative_pnl")
    op.drop_column("backtest_trades", "pnl")
