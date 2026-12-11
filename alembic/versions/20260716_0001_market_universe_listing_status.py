"""Add listing status to market universe snapshots.

Revision ID: 20260716_0001
Revises: 20260708_0003
Create Date: 2026-07-16

东方财富当前普通 A 股列表仍会返回部分 Yahoo 无法下载日 K 线的摘牌代码。
状态列保留这些代码供审计，市场行情任务仅选择 ``active`` 行。
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op


revision = "20260716_0001"
down_revision = "20260708_0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "market_data_market_universe",
        sa.Column("listing_status", sa.String(length=16), nullable=False, server_default="active"),
    )
    op.create_index(
        "ix_market_data_market_universe_market_status_rank",
        "market_data_market_universe",
        ["market_code", "listing_status", "rank"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_market_data_market_universe_market_status_rank",
        table_name="market_data_market_universe",
    )
    op.drop_column("market_data_market_universe", "listing_status")
