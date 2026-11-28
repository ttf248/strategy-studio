"""Store symbol-pool constituent snapshots by business date.

Revision ID: 20260722_0001
Revises: 20260717_0004
Create Date: 2026-07-22
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op


revision = "20260722_0001"
down_revision = "20260720_0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("symbol_pools", sa.Column("version_date", sa.Date(), nullable=True))
    # 旧行沿用来源业务日；手工池回填创建日，确保迁移后每行都有版本。
    op.execute(
        sa.text(
            "UPDATE symbol_pools SET version_date = COALESCE(source_date, created_at::date, CURRENT_DATE) "
            "WHERE version_date IS NULL"
        )
    )
    op.alter_column("symbol_pools", "version_date", nullable=False)
    op.drop_constraint("uq_symbol_pools_key", "symbol_pools", type_="unique")
    op.create_unique_constraint("uq_symbol_pools_key_version", "symbol_pools", ["pool_key", "version_date"])
    op.create_index(op.f("ix_symbol_pools_version_date"), "symbol_pools", ["version_date"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_symbol_pools_version_date"), table_name="symbol_pools")
    op.drop_constraint("uq_symbol_pools_key_version", "symbol_pools", type_="unique")
    op.create_unique_constraint("uq_symbol_pools_key", "symbol_pools", ["pool_key"])
    op.drop_column("symbol_pools", "version_date")
