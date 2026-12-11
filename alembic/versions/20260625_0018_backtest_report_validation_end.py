"""Add validation_end to backtest_reports.

Revision ID: 20260625_0018
Revises: 20260625_0017
Create Date: 2026-06-25

回测页升级"验证窗口"控件时，把用户输入的 ``validation_end`` 一并写入报告，
方便报告中心 / 详情页按窗口起止对齐解释。老报告保持空字符串，按 ``dataset_end``
回退展示。
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260625_0018"
down_revision = "20260625_0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "backtest_reports",
        sa.Column("validation_end", sa.String(length=32), nullable=False, server_default=""),
    )


def downgrade() -> None:
    op.drop_column("backtest_reports", "validation_end")
