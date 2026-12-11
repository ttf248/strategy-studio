"""Add database-backed symbol pools.

Revision ID: 20260627_0022
Revises: 20260626_0021
Create Date: 2026-06-27

把指数成分股从代码内静态 SYMBOL_SETS 迁移到数据库，支持后台统一维护
纳指 100、沪深 300、恒生科技和标普 500 等有业务含义的标的池。
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision = "20260627_0022"
down_revision = "20260626_0021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "symbol_pools",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("pool_key", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("market_code", sa.String(length=8), nullable=False, server_default=""),
        sa.Column("index_provider", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("source_name", sa.String(length=128), nullable=False, server_default=""),
        sa.Column("source_url", sa.String(length=512), nullable=False, server_default=""),
        sa.Column("source_date", sa.Date(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("metadata_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("pool_key", name="uq_symbol_pools_key"),
    )
    op.create_index(op.f("ix_symbol_pools_pool_key"), "symbol_pools", ["pool_key"], unique=False)

    op.create_table(
        "symbol_pool_members",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("pool_id", sa.Integer(), nullable=False),
        sa.Column("symbol", sa.String(length=32), nullable=False),
        sa.Column("source_symbol", sa.String(length=32), nullable=False, server_default=""),
        sa.Column("name", sa.String(length=256), nullable=False, server_default=""),
        sa.Column("market_code", sa.String(length=8), nullable=False, server_default=""),
        sa.Column("exchange", sa.String(length=32), nullable=False, server_default=""),
        sa.Column("rank", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("metadata_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["pool_id"], ["symbol_pools.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("pool_id", "symbol", name="uq_symbol_pool_members_pool_symbol"),
    )
    op.create_index(op.f("ix_symbol_pool_members_pool_id"), "symbol_pool_members", ["pool_id"], unique=False)
    op.create_index(op.f("ix_symbol_pool_members_symbol"), "symbol_pool_members", ["symbol"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_symbol_pool_members_symbol"), table_name="symbol_pool_members")
    op.drop_index(op.f("ix_symbol_pool_members_pool_id"), table_name="symbol_pool_members")
    op.drop_table("symbol_pool_members")
    op.drop_index(op.f("ix_symbol_pools_pool_key"), table_name="symbol_pools")
    op.drop_table("symbol_pools")
