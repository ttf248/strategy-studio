"""Add market data indicator tables.

Revision ID: 20260613_0011
Revises: 20260611_0010
Create Date: 2026-06-13
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "20260613_0011"
down_revision = "20260611_0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "indicator_calculation_runs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("series_id", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("indicator_keys_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("parameter_scope_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("rows_upserted", sa.BIGINT(), nullable=False),
        sa.Column("first_bar_time", sa.DateTime(timezone=False), nullable=True),
        sa.Column("last_bar_time", sa.DateTime(timezone=False), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["series_id"], ["market_data_series.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_indicator_calculation_runs_series_id", "indicator_calculation_runs", ["series_id"], unique=False)
    op.create_index("ix_indicator_calculation_runs_status", "indicator_calculation_runs", ["status"], unique=False)

    op.create_table(
        "market_data_indicators",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("series_id", sa.Integer(), nullable=False),
        sa.Column("indicator_key", sa.String(length=64), nullable=False),
        sa.Column("parameter_hash", sa.String(length=40), nullable=False),
        sa.Column("parameter_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("bar_time", sa.DateTime(timezone=False), nullable=False),
        sa.Column("values_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("calculated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["series_id"], ["market_data_series.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "series_id",
            "indicator_key",
            "parameter_hash",
            "bar_time",
            name="uq_market_data_indicators_scope_time",
        ),
    )
    op.create_index("ix_market_data_indicators_bar_time", "market_data_indicators", ["bar_time"], unique=False)
    op.create_index("ix_market_data_indicators_indicator_key", "market_data_indicators", ["indicator_key"], unique=False)
    op.create_index("ix_market_data_indicators_parameter_hash", "market_data_indicators", ["parameter_hash"], unique=False)
    op.create_index("ix_market_data_indicators_series_id", "market_data_indicators", ["series_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_market_data_indicators_series_id", table_name="market_data_indicators")
    op.drop_index("ix_market_data_indicators_parameter_hash", table_name="market_data_indicators")
    op.drop_index("ix_market_data_indicators_indicator_key", table_name="market_data_indicators")
    op.drop_index("ix_market_data_indicators_bar_time", table_name="market_data_indicators")
    op.drop_table("market_data_indicators")

    op.drop_index("ix_indicator_calculation_runs_status", table_name="indicator_calculation_runs")
    op.drop_index("ix_indicator_calculation_runs_series_id", table_name="indicator_calculation_runs")
    op.drop_table("indicator_calculation_runs")
