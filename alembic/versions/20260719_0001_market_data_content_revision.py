"""Track market-data content revisions for derivative freshness.

Revision ID: 20260719_0001
Revises: 20260717_0005
Create Date: 2026-07-19

The old derivative freshness contract hashes every OHLCV row on every
business day.  A monotonic content revision lets the derivative planner
decide freshness from series metadata and only read bars for stale series.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op


revision = "20260719_0001"
down_revision = "20260717_0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "market_data_series",
        sa.Column("content_revision", sa.BigInteger(), nullable=False, server_default="1"),
    )
    op.add_column(
        "market_data_series",
        sa.Column("content_dirty_from", sa.DateTime(timezone=False), nullable=True),
    )
    op.add_column(
        "market_data_series",
        sa.Column(
            "content_change_kind",
            sa.String(length=16),
            nullable=False,
            server_default="bootstrap",
        ),
    )
    op.add_column(
        "market_data_series",
        sa.Column("content_changed_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("market_data_series", "content_changed_at")
    op.drop_column("market_data_series", "content_change_kind")
    op.drop_column("market_data_series", "content_dirty_from")
    op.drop_column("market_data_series", "content_revision")
