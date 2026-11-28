"""Rebuild market derivative tables without JSON payload columns.

Revision ID: 20260708_0002
Revises: 20260708_0001
Create Date: 2026-07-08

四张行情派生表是可重建产物。本迁移会破坏式删除旧指标/信号历史，
改为无 JSON 的窄事实表/指标宽表，并清理 freshness 水位，确保 CLI 重跑。
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "20260708_0002"
down_revision = "20260708_0001"
branch_labels = None
depends_on = None


INDICATOR_COLUMNS = [
    "sma20",
    "ema20",
    "wma20",
    "macd_dif",
    "macd_dea",
    "macd_hist",
    "adx14",
    "plus_di14",
    "minus_di14",
    "rsi14",
    "stochastic_k",
    "stochastic_d",
    "stochastic_j",
    "cci20",
    "roc12",
    "williams_r14",
    "boll_middle20_2",
    "boll_upper20_2",
    "boll_lower20_2",
    "boll_bandwidth20_2",
    "atr14",
    "natr14",
    "donchian_upper20",
    "donchian_lower20",
    "donchian_middle20",
    "keltner_middle20_10_2",
    "keltner_upper20_10_2",
    "keltner_lower20_10_2",
    "obv",
    "mfi14",
    "vwap",
    "volume_ma20",
    "volume_ratio20",
    "rolling_return20",
    "rolling_volatility20",
    "rolling_max_drawdown60",
]


def upgrade() -> None:
    op.execute(
        "DELETE FROM data_processing_watermarks "
        "WHERE process_key = 'market_data_derivatives_fingerprint'"
    )
    op.execute("TRUNCATE TABLE indicator_calculation_runs, signal_calculation_runs RESTART IDENTITY")

    op.drop_table("market_data_signal_segments")
    op.drop_table("market_data_signal_events")
    op.drop_table("market_data_signal_points")
    op.drop_table("market_data_indicators")

    op.create_table(
        "market_data_indicators",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("series_id", sa.Integer(), nullable=False),
        sa.Column("bar_time", sa.DateTime(timezone=False), nullable=False),
        *[sa.Column(column, sa.Float(), nullable=True) for column in INDICATOR_COLUMNS],
        sa.Column("calculated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["series_id"], ["market_data_series.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("series_id", "bar_time", name="uq_market_data_indicators_series_time"),
    )
    op.create_index(
        "ix_market_data_indicators_series_time_desc",
        "market_data_indicators",
        ["series_id", sa.text("bar_time DESC")],
    )

    op.create_table(
        "market_data_signal_points",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("series_id", sa.Integer(), nullable=False),
        sa.Column("signal_key", sa.String(length=64), nullable=False),
        sa.Column("parameter_hash", sa.String(length=40), nullable=False),
        sa.Column("bar_time", sa.DateTime(timezone=False), nullable=False),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("label", sa.String(length=128), nullable=False),
        sa.Column("calculated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["series_id"], ["market_data_series.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "series_id",
            "signal_key",
            "parameter_hash",
            "bar_time",
            name="uq_market_data_signal_points_scope_time",
        ),
    )
    op.create_index(
        "ix_market_data_signal_points_scope_time_desc",
        "market_data_signal_points",
        ["series_id", "signal_key", "parameter_hash", sa.text("bar_time DESC")],
    )

    op.create_table(
        "market_data_signal_events",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("series_id", sa.Integer(), nullable=False),
        sa.Column("signal_key", sa.String(length=64), nullable=False),
        sa.Column("parameter_hash", sa.String(length=40), nullable=False),
        sa.Column("bar_time", sa.DateTime(timezone=False), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("label", sa.String(length=128), nullable=False),
        sa.Column("price", sa.Float(), nullable=True),
        sa.Column("calculated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["series_id"], ["market_data_series.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "series_id",
            "signal_key",
            "parameter_hash",
            "bar_time",
            "event_type",
            name="uq_market_data_signal_events_scope_time",
        ),
    )
    op.create_index(
        "ix_market_data_signal_events_scope_time_desc",
        "market_data_signal_events",
        ["series_id", "signal_key", "parameter_hash", sa.text("bar_time DESC")],
    )
    op.create_index(
        "ix_market_data_signal_events_recent_lookup",
        "market_data_signal_events",
        ["signal_key", sa.text("bar_time DESC"), "event_type", "series_id"],
    )

    op.create_table(
        "market_data_signal_segments",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("series_id", sa.Integer(), nullable=False),
        sa.Column("signal_key", sa.String(length=64), nullable=False),
        sa.Column("parameter_hash", sa.String(length=40), nullable=False),
        sa.Column("start_time", sa.DateTime(timezone=False), nullable=False),
        sa.Column("end_time", sa.DateTime(timezone=False), nullable=True),
        sa.Column("signal", sa.Integer(), nullable=False),
        sa.Column("start_price", sa.Float(), nullable=True),
        sa.Column("end_price", sa.Float(), nullable=True),
        sa.Column("since_ret", sa.Float(), nullable=True),
        sa.Column("max_gain", sa.Float(), nullable=True),
        sa.Column("max_time", sa.DateTime(timezone=False), nullable=True),
        sa.Column("max_drawdown", sa.Float(), nullable=True),
        sa.Column("max_drawdown_time", sa.DateTime(timezone=False), nullable=True),
        sa.Column("signal_status", sa.Integer(), nullable=False),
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
    op.create_index(
        "ix_market_data_signal_segments_scope_start_desc",
        "market_data_signal_segments",
        ["series_id", "signal_key", "parameter_hash", sa.text("start_time DESC")],
    )
    op.create_index(
        "ix_market_data_signal_segments_recent_lookup",
        "market_data_signal_segments",
        ["signal_key", sa.text("start_time DESC"), "signal_status", "signal", "series_id"],
    )


def downgrade() -> None:
    op.drop_table("market_data_signal_segments")
    op.drop_table("market_data_signal_events")
    op.drop_table("market_data_signal_points")
    op.drop_table("market_data_indicators")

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
    op.create_index("ix_market_data_indicators_bar_time", "market_data_indicators", ["bar_time"])
    op.create_index("ix_market_data_indicators_indicator_key", "market_data_indicators", ["indicator_key"])
    op.create_index("ix_market_data_indicators_parameter_hash", "market_data_indicators", ["parameter_hash"])
    op.create_index("ix_market_data_indicators_series_id", "market_data_indicators", ["series_id"])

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
    for index_name, columns in {
        "ix_market_data_signal_points_bar_time": ["bar_time"],
        "ix_market_data_signal_points_parameter_hash": ["parameter_hash"],
        "ix_market_data_signal_points_series_id": ["series_id"],
        "ix_market_data_signal_points_signal_key": ["signal_key"],
        "ix_market_data_signal_points_state": ["state"],
    }.items():
        op.create_index(index_name, "market_data_signal_points", columns)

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
    for index_name, columns in {
        "ix_market_data_signal_events_bar_time": ["bar_time"],
        "ix_market_data_signal_events_event_type": ["event_type"],
        "ix_market_data_signal_events_parameter_hash": ["parameter_hash"],
        "ix_market_data_signal_events_series_id": ["series_id"],
        "ix_market_data_signal_events_signal_key": ["signal_key"],
    }.items():
        op.create_index(index_name, "market_data_signal_events", columns)
    op.create_index(
        "ix_market_data_signal_events_recent_lookup",
        "market_data_signal_events",
        ["signal_key", sa.text("bar_time DESC"), "event_type", "series_id"],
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
        sa.Column("max_drawdown", sa.Float(), nullable=True),
        sa.Column("max_drawdown_time", sa.DateTime(timezone=False), nullable=True),
        sa.Column("signal_status", sa.Integer(), nullable=False),
        sa.Column("values_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("calculated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["series_id"], ["market_data_series.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("series_id", "signal_key", "parameter_hash", "start_time", name="uq_market_data_signal_segments_scope_start"),
    )
    for index_name, columns in {
        "ix_market_data_signal_segments_series_id": ["series_id"],
        "ix_market_data_signal_segments_signal_key": ["signal_key"],
        "ix_market_data_signal_segments_parameter_hash": ["parameter_hash"],
        "ix_market_data_signal_segments_start_time": ["start_time"],
        "ix_market_data_signal_segments_end_time": ["end_time"],
        "ix_market_data_signal_segments_signal": ["signal"],
        "ix_market_data_signal_segments_signal_status": ["signal_status"],
    }.items():
        op.create_index(index_name, "market_data_signal_segments", columns)
    op.create_index(
        "ix_market_data_signal_segments_recent_lookup",
        "market_data_signal_segments",
        ["signal_key", sa.text("start_time DESC"), "series_id", "signal_status"],
    )
