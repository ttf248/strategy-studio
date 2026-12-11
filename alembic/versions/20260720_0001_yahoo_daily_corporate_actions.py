"""Persist Yahoo daily corporate actions for incremental adjusted-price repair.

Revision ID: 20260720_0001
Revises: 20260719_0001
Create Date: 2026-07-20
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op


revision = "20260720_0001"
down_revision = "20260719_0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "market_data_corporate_actions",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("series_id", sa.Integer(), sa.ForeignKey("market_data_series.id", ondelete="CASCADE"), nullable=False),
        sa.Column("effective_time", sa.DateTime(timezone=False), nullable=False),
        sa.Column("action_type", sa.String(length=16), nullable=False),
        sa.Column("action_value", sa.Float(), nullable=False),
        sa.Column("discovered_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("series_id", "effective_time", "action_type", name="uq_market_data_corporate_action"),
    )
    op.create_index("ix_market_data_corporate_actions_series_id", "market_data_corporate_actions", ["series_id"])
    op.create_index("ix_market_data_corporate_actions_effective_time", "market_data_corporate_actions", ["effective_time"])


def downgrade() -> None:
    op.drop_index("ix_market_data_corporate_actions_effective_time", table_name="market_data_corporate_actions")
    op.drop_index("ix_market_data_corporate_actions_series_id", table_name="market_data_corporate_actions")
    op.drop_table("market_data_corporate_actions")
