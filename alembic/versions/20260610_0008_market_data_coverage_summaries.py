"""add market data coverage summaries

Revision ID: 20260610_0008
Revises: 20260610_0007
Create Date: 2026-06-10 14:20:00
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260610_0008"
down_revision = "20260610_0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "market_data_coverage_summaries",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("summary_key", sa.String(length=128), nullable=False),
        sa.Column("source_kind", sa.String(length=32), nullable=False),
        sa.Column("instrument_id", sa.Integer(), sa.ForeignKey("instruments.id", ondelete="CASCADE"), nullable=False),
        sa.Column("provider_id", sa.Integer(), sa.ForeignKey("data_providers.id", ondelete="SET NULL"), nullable=True),
        sa.Column("series_id", sa.Integer(), sa.ForeignKey("market_data_series.id", ondelete="CASCADE"), nullable=True),
        sa.Column("instrument_symbol", sa.String(length=32), nullable=False),
        sa.Column("instrument_name", sa.String(length=128), nullable=False, server_default=""),
        sa.Column("instrument_exchange", sa.String(length=16), nullable=False, server_default=""),
        sa.Column("interval", sa.String(length=16), nullable=False),
        sa.Column("provider_key", sa.String(length=32), nullable=False, server_default=""),
        sa.Column("adjustment_kind", sa.String(length=32), nullable=False, server_default=""),
        sa.Column("bar_count", sa.BIGINT(), nullable=False, server_default="0"),
        sa.Column("first_bar_time", sa.DateTime(timezone=False), nullable=True),
        sa.Column("last_bar_time", sa.DateTime(timezone=False), nullable=True),
        sa.Column("last_ingested_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.UniqueConstraint("summary_key", name="uq_market_data_coverage_summaries_key"),
    )
    op.create_index("ix_market_data_coverage_summaries_summary_key", "market_data_coverage_summaries", ["summary_key"], unique=False)
    op.create_index("ix_market_data_coverage_summaries_source_kind", "market_data_coverage_summaries", ["source_kind"], unique=False)
    op.create_index("ix_market_data_coverage_summaries_instrument_id", "market_data_coverage_summaries", ["instrument_id"], unique=False)
    op.create_index("ix_market_data_coverage_summaries_provider_id", "market_data_coverage_summaries", ["provider_id"], unique=False)
    op.create_index("ix_market_data_coverage_summaries_series_id", "market_data_coverage_summaries", ["series_id"], unique=False)
    op.create_index("ix_market_data_coverage_summaries_instrument_symbol", "market_data_coverage_summaries", ["instrument_symbol"], unique=False)
    op.create_index("ix_market_data_coverage_summaries_interval", "market_data_coverage_summaries", ["interval"], unique=False)

    op.execute(
        sa.text(
            """
            INSERT INTO market_data_coverage_summaries (
                summary_key,
                source_kind,
                instrument_id,
                provider_id,
                series_id,
                instrument_symbol,
                instrument_name,
                instrument_exchange,
                interval,
                provider_key,
                adjustment_kind,
                bar_count,
                first_bar_time,
                last_bar_time,
                last_ingested_at,
                is_active
            )
            SELECT
                'legacy_price_bars:' || instruments.id || ':' || price_bars.interval AS summary_key,
                'legacy_price_bars' AS source_kind,
                instruments.id AS instrument_id,
                data_providers.id AS provider_id,
                NULL AS series_id,
                instruments.symbol AS instrument_symbol,
                instruments.name AS instrument_name,
                instruments.exchange AS instrument_exchange,
                price_bars.interval AS interval,
                'yahoo' AS provider_key,
                'raw' AS adjustment_kind,
                count(price_bars.id) AS bar_count,
                min(price_bars.bar_time) AS first_bar_time,
                max(price_bars.bar_time) AS last_bar_time,
                max(price_bars.ingested_at) AS last_ingested_at,
                true AS is_active
            FROM price_bars
            JOIN instruments ON instruments.id = price_bars.instrument_id
            LEFT JOIN data_providers ON data_providers.provider_key = 'yahoo'
            GROUP BY
                instruments.id,
                data_providers.id,
                instruments.symbol,
                instruments.name,
                instruments.exchange,
                price_bars.interval
            """
        )
    )
    op.execute(
        sa.text(
            """
            INSERT INTO market_data_coverage_summaries (
                summary_key,
                source_kind,
                instrument_id,
                provider_id,
                series_id,
                instrument_symbol,
                instrument_name,
                instrument_exchange,
                interval,
                provider_key,
                adjustment_kind,
                bar_count,
                first_bar_time,
                last_bar_time,
                last_ingested_at,
                is_active
            )
            SELECT
                'market_data_series:' || market_data_series.id AS summary_key,
                'market_data_series' AS source_kind,
                instruments.id AS instrument_id,
                data_providers.id AS provider_id,
                market_data_series.id AS series_id,
                instruments.symbol AS instrument_symbol,
                instruments.name AS instrument_name,
                instruments.exchange AS instrument_exchange,
                market_data_series.interval AS interval,
                data_providers.provider_key AS provider_key,
                market_data_series.adjustment_kind AS adjustment_kind,
                count(market_data_bars.id) AS bar_count,
                min(market_data_bars.bar_time) AS first_bar_time,
                max(market_data_bars.bar_time) AS last_bar_time,
                max(market_data_bars.ingested_at) AS last_ingested_at,
                market_data_series.is_active AS is_active
            FROM market_data_series
            JOIN instruments ON instruments.id = market_data_series.instrument_id
            JOIN data_providers ON data_providers.id = market_data_series.provider_id
            JOIN market_data_bars ON market_data_bars.series_id = market_data_series.id
            GROUP BY
                market_data_series.id,
                instruments.id,
                data_providers.id,
                instruments.symbol,
                instruments.name,
                instruments.exchange,
                market_data_series.interval,
                data_providers.provider_key,
                market_data_series.adjustment_kind,
                market_data_series.is_active
            """
        )
    )


def downgrade() -> None:
    op.drop_index("ix_market_data_coverage_summaries_interval", table_name="market_data_coverage_summaries")
    op.drop_index("ix_market_data_coverage_summaries_instrument_symbol", table_name="market_data_coverage_summaries")
    op.drop_index("ix_market_data_coverage_summaries_series_id", table_name="market_data_coverage_summaries")
    op.drop_index("ix_market_data_coverage_summaries_provider_id", table_name="market_data_coverage_summaries")
    op.drop_index("ix_market_data_coverage_summaries_instrument_id", table_name="market_data_coverage_summaries")
    op.drop_index("ix_market_data_coverage_summaries_source_kind", table_name="market_data_coverage_summaries")
    op.drop_index("ix_market_data_coverage_summaries_summary_key", table_name="market_data_coverage_summaries")
    op.drop_table("market_data_coverage_summaries")
