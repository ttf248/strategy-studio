"""Drop daily_research and sync_schedule tables.

Revision ID: 20260703_0001
Revises: 20260702_0003

后端不再支持定时任务：APScheduler 整套调度链路、每日研究流水线、
sync_schedule_overrides 人工覆盖层全部下线，对应的三张表不再被
ORM / 仓储 / 业务模块引用，按依赖顺序一次性 drop。
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision = "20260703_0001"
down_revision = "20260702_0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_table("daily_research_runs")
    op.drop_table("daily_research_plans")
    op.drop_index(op.f("ix_sync_schedule_overrides_updated_at"), table_name="sync_schedule_overrides")
    op.drop_table("sync_schedule_overrides")


def downgrade() -> None:
    # 还原顺序与历史创建顺序相反；列定义见 20260628_0001 / 20260629_0005 两个原迁移。
    op.create_table(
        "sync_schedule_overrides",
        sa.Column("schedule_id", sa.String(length=64), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("hour", sa.Integer(), nullable=True),
        sa.Column("minute", sa.Integer(), nullable=True),
        sa.Column("updated_by", sa.String(length=64), nullable=False, server_default="ui"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("schedule_id"),
        sa.CheckConstraint("hour IS NULL OR (hour BETWEEN 0 AND 23)", name="ck_sync_schedule_overrides_hour"),
        sa.CheckConstraint("minute IS NULL OR (minute BETWEEN 0 AND 59)", name="ck_sync_schedule_overrides_minute"),
    )
    op.create_index(
        op.f("ix_sync_schedule_overrides_updated_at"),
        "sync_schedule_overrides",
        ["updated_at"],
        unique=False,
    )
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
