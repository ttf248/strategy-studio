"""Remove the retired instrument fundamental data layer and Signals filters.

Revision ID: 20260717_0003
Revises: 20260717_0002

This is intentionally irreversible: the dropped tables contain upstream
snapshots that are no longer part of the product contract. Take a PostgreSQL
backup before applying this migration.
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260717_0003"
down_revision = "20260717_0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    # Explicitly fail early if the operator has not acknowledged the data
    # deletion.  The migration itself cannot restore these snapshots.
    op.execute(sa.text("""
        DO $$
        BEGIN
            IF to_regclass('instrument_financial_statements') IS NULL
               OR to_regclass('instrument_profiles') IS NULL
               OR to_regclass('instrument_quote_metrics') IS NULL THEN
                RAISE EXCEPTION 'fundamental tables are not all present; aborting destructive migration';
            END IF;
        END $$;
    """))
    op.drop_table("instrument_financial_statements")
    op.drop_table("instrument_quote_metrics")
    op.drop_table("instrument_profiles")
    op.drop_index("ix_signal_segment_read_search_sector_date", table_name="signal_segment_read_models")
    op.drop_column("signal_segment_read_models", "sector")
    op.drop_column("signal_segment_read_models", "market_cap")
    op.drop_column("signal_segment_read_models", "trailing_pe")


def downgrade() -> None:
    raise RuntimeError(
        "20260717_0003 删除了基本面快照，无法自动回滚；请从数据库备份恢复。"
    )
