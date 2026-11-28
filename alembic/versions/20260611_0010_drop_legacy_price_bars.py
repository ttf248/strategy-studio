"""Drop legacy price_bars table.

Revision ID: 20260611_0010
Revises: 20260611_0009
Create Date: 2026-06-11
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260611_0010"
down_revision = "20260611_0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("DELETE FROM market_data_coverage_summaries WHERE source_kind = 'legacy_price_bars'")
    op.drop_index("ix_price_bars_bar_time", table_name="price_bars")
    op.drop_index("ix_price_bars_interval", table_name="price_bars")
    op.drop_index("ix_price_bars_instrument_id", table_name="price_bars")
    op.drop_table("price_bars")


def downgrade() -> None:
    op.create_table(
        "price_bars",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("instrument_id", sa.Integer(), nullable=False),
        sa.Column("interval", sa.String(length=16), nullable=False),
        sa.Column("bar_time", sa.DateTime(timezone=False), nullable=False),
        sa.Column("open", sa.Float(), nullable=False),
        sa.Column("high", sa.Float(), nullable=False),
        sa.Column("low", sa.Float(), nullable=False),
        sa.Column("close", sa.Float(), nullable=False),
        sa.Column("adj_close", sa.Float(), nullable=False),
        sa.Column("volume", sa.BIGINT(), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.Column("ingested_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["instrument_id"], ["instruments.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("instrument_id", "interval", "bar_time", name="uq_price_bars_instrument_interval_time"),
    )
    op.create_index("ix_price_bars_instrument_id", "price_bars", ["instrument_id"], unique=False)
    op.create_index("ix_price_bars_interval", "price_bars", ["interval"], unique=False)
    op.create_index("ix_price_bars_bar_time", "price_bars", ["bar_time"], unique=False)
