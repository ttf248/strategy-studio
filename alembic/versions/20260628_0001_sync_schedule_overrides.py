"""Add sync_schedule_overrides table.

Revision ID: 20260628_0001
Revises: 20260627_0023
Create Date: 2026-06-28

为运维页"启停 / 改时"能力新增 ``sync_schedule_overrides`` 持久化层：
- schedule_id 主键（与 runtime/schedules.py 中的内置 ID 一一对应）
- enabled 标志：False 时调度器对该 schedule_id 执行 APScheduler.pause_job
- hour/minute 可空：NULL 表示沿用代码默认值，仅修改部分字段
- updated_by / updated_at 字段支持审计追溯
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op


revision = "20260628_0001"
down_revision = "20260627_0023"
branch_labels = None
depends_on = None


def upgrade() -> None:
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


def downgrade() -> None:
    op.drop_index(op.f("ix_sync_schedule_overrides_updated_at"), table_name="sync_schedule_overrides")
    op.drop_table("sync_schedule_overrides")