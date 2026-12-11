"""Add daily research plans and resumable runs.

Revision ID: 20260629_0005
Revises: 20260629_0004
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "20260629_0005"
down_revision = "20260629_0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "daily_research_plans",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("pool_id", sa.Integer(), sa.ForeignKey("symbol_pools.id", ondelete="CASCADE"), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("execution_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("signal_configs_json", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("pool_id", name="uq_daily_research_plans_pool"),
    )
    op.create_index("ix_daily_research_plans_pool_id", "daily_research_plans", ["pool_id"])
    op.create_index("ix_daily_research_plans_enabled", "daily_research_plans", ["enabled"])
    op.create_table(
        "daily_research_runs",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("business_date", sa.Date(), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="queued"),
        sa.Column("stage", sa.String(24), nullable=False, server_default="downloading"),
        sa.Column("state_json", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("error_message", sa.Text(), nullable=False, server_default=""),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("business_date", name="uq_daily_research_runs_date"),
    )
    op.create_index("ix_daily_research_runs_business_date", "daily_research_runs", ["business_date"])
    op.create_index("ix_daily_research_runs_status", "daily_research_runs", ["status"])
    op.create_index("ix_daily_research_runs_stage", "daily_research_runs", ["stage"])


def downgrade() -> None:
    op.drop_table("daily_research_runs")
    op.drop_table("daily_research_plans")
