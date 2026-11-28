"""Add indicator variant columns and reset derivative freshness.

Revision ID: 20260708_0003
Revises: 20260708_0002
Create Date: 2026-07-08

为 EMA100 / SMA6 / SMA13 增加宽表列，并清空派生 freshness 水位，
确保后续全量重算时补齐增强版信号依赖的预计算指标。
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260708_0003"
down_revision = "20260708_0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "DELETE FROM data_processing_watermarks "
        "WHERE process_key = 'market_data_derivatives_fingerprint'"
    )
    op.add_column("market_data_indicators", sa.Column("sma6", sa.Float(), nullable=True))
    op.add_column("market_data_indicators", sa.Column("sma13", sa.Float(), nullable=True))
    op.add_column("market_data_indicators", sa.Column("ema100", sa.Float(), nullable=True))


def downgrade() -> None:
    op.drop_column("market_data_indicators", "ema100")
    op.drop_column("market_data_indicators", "sma13")
    op.drop_column("market_data_indicators", "sma6")
