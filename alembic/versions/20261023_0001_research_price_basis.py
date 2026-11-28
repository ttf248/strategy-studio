"""Invalidate rebuildable signal results after changing research accounting.

Revision ID: 20261023_0001
Revises: 20260722_0001
"""

from alembic import op

revision = "20261023_0001"
down_revision = "20260722_0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Segment deletion cascades to read models, memberships and daily/rolled PnL.
    # Market data, company actions and saved backtest reports remain available.
    op.execute("DELETE FROM market_data_signal_points")
    op.execute("DELETE FROM market_data_signal_events")
    op.execute("DELETE FROM market_data_signal_segments")
    op.execute("UPDATE signal_read_model_versions SET status = 'stale'")
    op.execute("DELETE FROM data_processing_watermarks WHERE process_key = 'market_data_derivatives_fingerprint'")
    op.execute("UPDATE market_data_series SET content_dirty_from = first_bar_time, content_change_kind = 'bootstrap' WHERE interval = '1d'")


def downgrade() -> None:
    # Derived results cannot be restored by reversing an accounting formula.
    # Force the previous application version to rebuild them instead.
    upgrade()
