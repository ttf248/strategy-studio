"""Add validation_end to strategy_parameter_templates.

Revision ID: 20260625_0019
Revises: 20260625_0018
Create Date: 2026-06-25

回测模板需要记录用户为 ``validation_end`` 选择的值；老模板按空字符串落库，
读不到时仍按"库内最新 K 线"默认行为处理。
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260625_0019"
down_revision = "20260625_0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "strategy_parameter_templates",
        sa.Column("validation_end", sa.String(length=32), nullable=False, server_default=""),
    )


def downgrade() -> None:
    op.drop_column("strategy_parameter_templates", "validation_end")