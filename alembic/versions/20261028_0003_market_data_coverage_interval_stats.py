"""Collect planner statistics for normalized coverage intervals.

Revision ID: 20261028_0003
Revises: 20261028_0002
"""

from alembic import op


revision = "20261028_0003"
down_revision = "20261028_0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        'CREATE STATISTICS st_market_data_coverage_interval_norm '
        'ON (lower(trim("interval"))) '
        'FROM market_data_coverage_summaries'
    )
    op.execute("ANALYZE market_data_coverage_summaries")


def downgrade() -> None:
    op.execute("DROP STATISTICS st_market_data_coverage_interval_norm")
