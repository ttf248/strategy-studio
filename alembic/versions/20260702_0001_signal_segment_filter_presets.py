"""Add signal segment filter preset persistence.

Revision ID: 20260702_0001
Revises: 20260701_0004
Create Date: 2026-07-02

把 signals 页面的查询条件（时间窗口、信号、市场、合约池、闭合状态、
方向、排序）打包成可命名的方案，方便前端做"快速切换 / 保存"。

- ``name`` 全局唯一；同名保存即覆盖。
- ``scope`` 字段保留扩展位（未来可接入 user / team 维度），
  当前只支持 ``global``。
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "20260702_0001"
down_revision = "20260701_0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "signal_segment_filter_presets",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("scope", sa.String(length=32), nullable=False, server_default="global"),
        sa.Column("payload_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name", name="uq_signal_segment_filter_presets_name"),
    )
    op.create_index(
        "ix_signal_segment_filter_presets_name",
        "signal_segment_filter_presets",
        ["name"],
        unique=False,
    )
    op.create_index(
        "ix_signal_segment_filter_presets_scope",
        "signal_segment_filter_presets",
        ["scope"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_signal_segment_filter_presets_scope", table_name="signal_segment_filter_presets")
    op.drop_index("ix_signal_segment_filter_presets_name", table_name="signal_segment_filter_presets")
    op.drop_table("signal_segment_filter_presets")
