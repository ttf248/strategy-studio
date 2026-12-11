"""Add market data signal persistence tables.

Revision ID: 20260623_0015
Revises: 20260614_0014
Create Date: 2026-06-23

行情信号从请求时即时计算改为 K 线落库后的派生事实。信号点表保存与 K 线对齐
的状态和输出线，事件表保存金叉/死叉等稀疏事件，运行表用于覆盖检查和失败追踪。
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "20260623_0015"
down_revision = "20260614_0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "signal_calculation_runs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("series_id", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("signal_keys_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("parameter_scope_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("points_upserted", sa.BIGINT(), nullable=False),
        sa.Column("events_upserted", sa.BIGINT(), nullable=False),
        sa.Column("first_bar_time", sa.DateTime(timezone=False), nullable=True),
        sa.Column("last_bar_time", sa.DateTime(timezone=False), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["series_id"], ["market_data_series.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_signal_calculation_runs_series_id", "signal_calculation_runs", ["series_id"], unique=False)
    op.create_index("ix_signal_calculation_runs_status", "signal_calculation_runs", ["status"], unique=False)

    op.create_table(
        "market_data_signal_points",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("series_id", sa.Integer(), nullable=False),
        sa.Column("signal_key", sa.String(length=64), nullable=False),
        sa.Column("parameter_hash", sa.String(length=40), nullable=False),
        sa.Column("parameter_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("bar_time", sa.DateTime(timezone=False), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("label", sa.String(length=128), nullable=False),
        sa.Column("values_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("calculated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["series_id"], ["market_data_series.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("series_id", "signal_key", "parameter_hash", "bar_time", name="uq_market_data_signal_points_scope_time"),
    )
    op.create_index("ix_market_data_signal_points_bar_time", "market_data_signal_points", ["bar_time"], unique=False)
    op.create_index("ix_market_data_signal_points_parameter_hash", "market_data_signal_points", ["parameter_hash"], unique=False)
    op.create_index("ix_market_data_signal_points_series_id", "market_data_signal_points", ["series_id"], unique=False)
    op.create_index("ix_market_data_signal_points_signal_key", "market_data_signal_points", ["signal_key"], unique=False)
    op.create_index("ix_market_data_signal_points_state", "market_data_signal_points", ["state"], unique=False)

    op.create_table(
        "market_data_signal_events",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("series_id", sa.Integer(), nullable=False),
        sa.Column("signal_key", sa.String(length=64), nullable=False),
        sa.Column("parameter_hash", sa.String(length=40), nullable=False),
        sa.Column("parameter_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("bar_time", sa.DateTime(timezone=False), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("label", sa.String(length=128), nullable=False),
        sa.Column("price", sa.Float(), nullable=True),
        sa.Column("values_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("calculated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["series_id"], ["market_data_series.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("series_id", "signal_key", "parameter_hash", "bar_time", "event_type", name="uq_market_data_signal_events_scope_time"),
    )
    op.create_index("ix_market_data_signal_events_bar_time", "market_data_signal_events", ["bar_time"], unique=False)
    op.create_index("ix_market_data_signal_events_event_type", "market_data_signal_events", ["event_type"], unique=False)
    op.create_index("ix_market_data_signal_events_parameter_hash", "market_data_signal_events", ["parameter_hash"], unique=False)
    op.create_index("ix_market_data_signal_events_series_id", "market_data_signal_events", ["series_id"], unique=False)
    op.create_index("ix_market_data_signal_events_signal_key", "market_data_signal_events", ["signal_key"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_market_data_signal_events_signal_key", table_name="market_data_signal_events")
    op.drop_index("ix_market_data_signal_events_series_id", table_name="market_data_signal_events")
    op.drop_index("ix_market_data_signal_events_parameter_hash", table_name="market_data_signal_events")
    op.drop_index("ix_market_data_signal_events_event_type", table_name="market_data_signal_events")
    op.drop_index("ix_market_data_signal_events_bar_time", table_name="market_data_signal_events")
    op.drop_table("market_data_signal_events")
    op.drop_index("ix_market_data_signal_points_state", table_name="market_data_signal_points")
    op.drop_index("ix_market_data_signal_points_signal_key", table_name="market_data_signal_points")
    op.drop_index("ix_market_data_signal_points_series_id", table_name="market_data_signal_points")
    op.drop_index("ix_market_data_signal_points_parameter_hash", table_name="market_data_signal_points")
    op.drop_index("ix_market_data_signal_points_bar_time", table_name="market_data_signal_points")
    op.drop_table("market_data_signal_points")
    op.drop_index("ix_signal_calculation_runs_status", table_name="signal_calculation_runs")
    op.drop_index("ix_signal_calculation_runs_series_id", table_name="signal_calculation_runs")
    op.drop_table("signal_calculation_runs")
