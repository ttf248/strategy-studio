"""Add data processing watermarks.

Revision ID: 20260626_0021
Revises: 20260625_0020
Create Date: 2026-06-26

记录行情和宏观同步的最后一次业务处理成功日期，用于同一业务日内跳过重复处理。
K 线按合约记录，宏观按序列记录；任务表仍只负责单次执行审计。
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "20260626_0021"
down_revision = "20260625_0020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "data_processing_watermarks",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("domain", sa.String(length=32), nullable=False),
        sa.Column("process_key", sa.String(length=64), nullable=False),
        sa.Column("entity_key", sa.String(length=128), nullable=False),
        sa.Column("entity_label", sa.String(length=256), nullable=False, server_default=""),
        sa.Column("provider_key", sa.String(length=32), nullable=False, server_default=""),
        sa.Column("source_key", sa.String(length=32), nullable=False, server_default=""),
        sa.Column("market", sa.String(length=32), nullable=False, server_default=""),
        sa.Column("success_date", sa.Date(), nullable=False),
        sa.Column("last_success_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("summary_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("domain", "process_key", "entity_key", name="uq_data_processing_watermarks_scope"),
    )
    op.create_index("ix_data_processing_watermarks_domain", "data_processing_watermarks", ["domain"])
    op.create_index("ix_data_processing_watermarks_process_key", "data_processing_watermarks", ["process_key"])
    op.create_index("ix_data_processing_watermarks_entity_key", "data_processing_watermarks", ["entity_key"])
    op.create_index("ix_data_processing_watermarks_success_date", "data_processing_watermarks", ["success_date"])


def downgrade() -> None:
    op.drop_index("ix_data_processing_watermarks_success_date", table_name="data_processing_watermarks")
    op.drop_index("ix_data_processing_watermarks_entity_key", table_name="data_processing_watermarks")
    op.drop_index("ix_data_processing_watermarks_process_key", table_name="data_processing_watermarks")
    op.drop_index("ix_data_processing_watermarks_domain", table_name="data_processing_watermarks")
    op.drop_table("data_processing_watermarks")
