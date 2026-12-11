"""Add market_data_market_universe table for screener-based market universe caching.

Revision ID: 20260625_0017
Revises: 20260624_0016
Create Date: 2026-06-25

按"按市场同步"改造方案：把 Yahoo screener 拉到的"某市场全量合约清单"先
缓存到 DB，TTL 7 天；后端 _resolve_yahoo_targets 在 market 模式下优先读
缓存，空缓存兜底回到 yahoo_global_active_100 静态样本池。

- market_code: 'US' | 'HK' | 'CN' | 'JP'，与 sync._normalize_sync_market 输出对齐
- symbol + market_code 唯一；refresh 走 truncate + bulk_insert 模式
- refreshed_at 是缓存新鲜度唯一指标，service 层据此判断是否 stale
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op


revision = "20260625_0017"
down_revision = "20260624_0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "market_data_market_universe",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("market_code", sa.String(length=8), nullable=False),
        sa.Column("symbol", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=256), nullable=False, server_default=""),
        sa.Column("exchange", sa.String(length=32), nullable=False, server_default=""),
        sa.Column("quote_type", sa.String(length=32), nullable=False, server_default="EQUITY"),
        sa.Column("rank", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("source", sa.String(length=32), nullable=False, server_default="screener"),
        sa.Column("refreshed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint("market_code", "symbol", name="uq_market_data_market_universe_market_symbol"),
    )
    op.create_index(
        "ix_market_data_market_universe_market_refreshed",
        "market_data_market_universe",
        ["market_code", "refreshed_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_market_data_market_universe_market_refreshed",
        table_name="market_data_market_universe",
    )
    op.drop_table("market_data_market_universe")
