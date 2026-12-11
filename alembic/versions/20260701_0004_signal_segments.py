"""Add market data signal segment persistence.

Revision ID: 20260701_0004
Revises: 20260701_0003
Create Date: 2026-07-01

信号计算从单独点位/事件扩展为闭环区间。闭环表按
``series_id + signal_key + parameter_hash + start_time`` 幂等 upsert，避免
同一合约同一信号重复计算后重复入库。
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "20260701_0004"
down_revision = "20260701_0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "signal_calculation_runs",
        sa.Column("segments_upserted", sa.BIGINT(), nullable=False, server_default="0"),
    )
    op.create_table(
        "market_data_signal_segments",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("series_id", sa.Integer(), nullable=False),
        sa.Column("signal_key", sa.String(length=64), nullable=False),
        sa.Column("parameter_hash", sa.String(length=40), nullable=False),
        sa.Column("parameter_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("start_time", sa.DateTime(timezone=False), nullable=False),
        sa.Column("end_time", sa.DateTime(timezone=False), nullable=True),
        sa.Column("signal", sa.Integer(), nullable=False),
        sa.Column("start_price", sa.Float(), nullable=True),
        sa.Column("end_price", sa.Float(), nullable=True),
        sa.Column("since_ret", sa.Float(), nullable=True),
        sa.Column("max_gain", sa.Float(), nullable=True),
        sa.Column("max_time", sa.DateTime(timezone=False), nullable=True),
        sa.Column("signal_status", sa.Integer(), nullable=False),
        sa.Column("values_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("calculated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["series_id"], ["market_data_series.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "series_id",
            "signal_key",
            "parameter_hash",
            "start_time",
            name="uq_market_data_signal_segments_scope_start",
        ),
    )
    op.create_index("ix_market_data_signal_segments_series_id", "market_data_signal_segments", ["series_id"], unique=False)
    op.create_index("ix_market_data_signal_segments_signal_key", "market_data_signal_segments", ["signal_key"], unique=False)
    op.create_index("ix_market_data_signal_segments_parameter_hash", "market_data_signal_segments", ["parameter_hash"], unique=False)
    op.create_index("ix_market_data_signal_segments_start_time", "market_data_signal_segments", ["start_time"], unique=False)
    op.create_index("ix_market_data_signal_segments_end_time", "market_data_signal_segments", ["end_time"], unique=False)
    op.create_index("ix_market_data_signal_segments_signal", "market_data_signal_segments", ["signal"], unique=False)
    op.create_index("ix_market_data_signal_segments_signal_status", "market_data_signal_segments", ["signal_status"], unique=False)
    op.create_index(
        "ix_market_data_signal_segments_recent_lookup",
        "market_data_signal_segments",
        ["signal_key", sa.text("start_time DESC"), "series_id", "signal_status"],
        unique=False,
    )
    op.alter_column("signal_calculation_runs", "segments_upserted", server_default=None)


def downgrade() -> None:
    op.drop_index("ix_market_data_signal_segments_recent_lookup", table_name="market_data_signal_segments")
    op.drop_index("ix_market_data_signal_segments_signal_status", table_name="market_data_signal_segments")
    op.drop_index("ix_market_data_signal_segments_signal", table_name="market_data_signal_segments")
    op.drop_index("ix_market_data_signal_segments_end_time", table_name="market_data_signal_segments")
    op.drop_index("ix_market_data_signal_segments_start_time", table_name="market_data_signal_segments")
    op.drop_index("ix_market_data_signal_segments_parameter_hash", table_name="market_data_signal_segments")
    op.drop_index("ix_market_data_signal_segments_signal_key", table_name="market_data_signal_segments")
    op.drop_index("ix_market_data_signal_segments_series_id", table_name="market_data_signal_segments")
    op.drop_table("market_data_signal_segments")
    op.drop_column("signal_calculation_runs", "segments_upserted")
