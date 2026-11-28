"""drop retired market data sources

Revision ID: 20260610_0007
Revises: 20260529_0006
Create Date: 2026-06-10 09:30:00
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260610_0007"
down_revision = "20260529_0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        sa.text(
            """
            DELETE FROM data_ingestion_job_items
            WHERE provider_id IN (
                SELECT id FROM data_providers
                WHERE provider_key IN ('tdx', 'tushare', 'tdx_qfq', 'tdx_pipeline')
            )
            OR job_id IN (
                SELECT id FROM data_ingestion_jobs
                WHERE job_type LIKE 'tdx%%' OR job_type LIKE 'tushare%%'
            )
            """
        )
    )
    op.execute(
        sa.text(
            """
            DELETE FROM data_ingestion_jobs
            WHERE provider_id IN (
                SELECT id FROM data_providers
                WHERE provider_key IN ('tdx', 'tushare', 'tdx_qfq', 'tdx_pipeline')
            )
            OR job_type LIKE 'tdx%%'
            OR job_type LIKE 'tushare%%'
            """
        )
    )

    op.drop_index("ix_source_file_manifests_series_id", table_name="source_file_manifests")
    op.drop_index("ix_source_file_manifests_instrument_id", table_name="source_file_manifests")
    op.drop_index("ix_source_file_manifests_provider_id", table_name="source_file_manifests")
    op.drop_table("source_file_manifests")

    op.drop_index("ix_corporate_action_events_source_symbol", table_name="corporate_action_events")
    op.drop_index("ix_corporate_action_events_provider_id", table_name="corporate_action_events")
    op.drop_index("ix_corporate_action_events_instrument_id", table_name="corporate_action_events")
    op.drop_table("corporate_action_events")

    op.drop_index("ix_price_adjustment_segments_adjustment_kind", table_name="price_adjustment_segments")
    op.drop_index("ix_price_adjustment_segments_provider_id", table_name="price_adjustment_segments")
    op.drop_index("ix_price_adjustment_segments_instrument_id", table_name="price_adjustment_segments")
    op.drop_table("price_adjustment_segments")

    op.execute(
        sa.text(
            """
            DELETE FROM market_data_bars
            WHERE series_id IN (
                SELECT series.id
                FROM market_data_series AS series
                JOIN data_providers AS provider ON provider.id = series.provider_id
                WHERE provider.provider_key IN ('tdx', 'tushare', 'tdx_qfq', 'tdx_pipeline')
            )
            """
        )
    )
    op.execute(
        sa.text(
            """
            DELETE FROM market_data_series
            WHERE provider_id IN (
                SELECT id FROM data_providers
                WHERE provider_key IN ('tdx', 'tushare', 'tdx_qfq', 'tdx_pipeline')
            )
            """
        )
    )
    op.execute(
        sa.text(
            """
            DELETE FROM instrument_aliases
            WHERE provider_id IN (
                SELECT id FROM data_providers
                WHERE provider_key IN ('tdx', 'tushare', 'tdx_qfq', 'tdx_pipeline')
            )
            """
        )
    )
    op.execute(
        sa.text(
            """
            DELETE FROM data_providers
            WHERE provider_key IN ('tdx', 'tushare', 'tdx_qfq', 'tdx_pipeline')
            """
        )
    )


def downgrade() -> None:
    raise NotImplementedError("该迁移不可逆：已删除通达信与 Tushare 相关历史结构。")
