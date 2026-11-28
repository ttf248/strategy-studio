"""Add signals page read models and exact daily PnL deltas.

Revision ID: 20260717_0001
Revises: 20260716_0001
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "20260717_0001"
down_revision = "20260716_0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "signal_read_model_versions",
        sa.Column("version", sa.BIGINT(), autoincrement=True, nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("source_run_id", sa.BIGINT(), nullable=True),
        sa.Column("first_date", sa.Date(), nullable=True),
        sa.Column("last_date", sa.Date(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=False, server_default=""),
        sa.PrimaryKeyConstraint("version"),
    )
    op.create_index("ix_signal_read_model_versions_status", "signal_read_model_versions", ["status"])

    op.create_table(
        "signal_segment_read_models",
        sa.Column("segment_id", sa.Integer(), nullable=False),
        sa.Column("series_id", sa.Integer(), nullable=False),
        sa.Column("instrument_id", sa.Integer(), nullable=False),
        sa.Column("signal_key", sa.String(64), nullable=False),
        sa.Column("parameter_hash", sa.String(40), nullable=False),
        sa.Column("market", sa.String(8), nullable=False, server_default=""),
        sa.Column("currency", sa.String(8), nullable=False, server_default=""),
        sa.Column("symbol", sa.String(32), nullable=False),
        sa.Column("instrument_name", sa.String(128), nullable=False, server_default=""),
        sa.Column("sector", sa.String(128), nullable=False, server_default=""),
        sa.Column("market_cap", sa.Float(), nullable=True),
        sa.Column("trailing_pe", sa.Float(), nullable=True),
        sa.Column("signal", sa.Integer(), nullable=False),
        sa.Column("signal_status", sa.Integer(), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=True),
        sa.Column("holding_days", sa.Integer(), nullable=True),
        sa.Column("direction_return", sa.Float(), nullable=True),
        sa.Column("is_win", sa.Boolean(), nullable=True),
        sa.Column("start_price", sa.Float(), nullable=True),
        sa.Column("end_price", sa.Float(), nullable=True),
        sa.Column("max_gain", sa.Float(), nullable=True),
        sa.Column("max_drawdown", sa.Float(), nullable=True),
        sa.Column("data_version", sa.BIGINT(), nullable=False, server_default="0"),
        sa.Column("calculated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["segment_id"], ["market_data_signal_segments.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["series_id"], ["market_data_series.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["instrument_id"], ["instruments.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("segment_id"),
    )
    op.create_index("ix_signal_segment_read_signal_date", "signal_segment_read_models", ["signal_key", sa.text("start_date DESC"), "segment_id"])
    op.create_index("ix_signal_segment_read_market_date", "signal_segment_read_models", ["signal_key", "market", sa.text("start_date DESC")])
    op.create_index("ix_signal_segment_read_status_direction_date", "signal_segment_read_models", ["signal_key", "signal_status", "signal", sa.text("start_date DESC")])
    op.create_index("ix_signal_segment_read_instrument_date", "signal_segment_read_models", ["instrument_id", "signal_key", sa.text("start_date DESC")])

    op.create_table(
        "signal_segment_pool_memberships",
        sa.Column("id", sa.BIGINT(), autoincrement=True, nullable=False),
        sa.Column("segment_id", sa.Integer(), nullable=False),
        sa.Column("pool_key", sa.String(64), nullable=False),
        sa.ForeignKeyConstraint(["segment_id"], ["signal_segment_read_models.segment_id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("pool_key", "segment_id", name="uq_signal_segment_pool_membership"),
    )
    op.create_index("ix_signal_segment_pool_memberships_segment_id", "signal_segment_pool_memberships", ["segment_id"])
    op.create_index("ix_signal_segment_pool_memberships_pool_key", "signal_segment_pool_memberships", ["pool_key"])

    op.create_table(
        "signal_segment_daily_pnl",
        sa.Column("id", sa.BIGINT(), autoincrement=True, nullable=False),
        sa.Column("segment_id", sa.Integer(), nullable=False),
        sa.Column("trade_date", sa.Date(), nullable=False),
        sa.Column("currency", sa.String(8), nullable=False, server_default=""),
        sa.Column("pnl_delta", sa.Float(), nullable=False, server_default="0"),
        sa.Column("return_delta", sa.Float(), nullable=False, server_default="0"),
        sa.Column("entry_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("exit_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("buy_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("sell_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("sample_json", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("data_version", sa.BIGINT(), nullable=False, server_default="0"),
        sa.ForeignKeyConstraint(["segment_id"], ["signal_segment_read_models.segment_id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("segment_id", "trade_date", name="uq_signal_segment_daily_pnl"),
    )
    op.create_index("ix_signal_segment_daily_pnl_segment_id", "signal_segment_daily_pnl", ["segment_id"])
    op.create_index("ix_signal_segment_daily_pnl_date", "signal_segment_daily_pnl", ["trade_date"])


def downgrade() -> None:
    op.drop_table("signal_segment_daily_pnl")
    op.drop_table("signal_segment_pool_memberships")
    op.drop_table("signal_segment_read_models")
    op.drop_table("signal_read_model_versions")
