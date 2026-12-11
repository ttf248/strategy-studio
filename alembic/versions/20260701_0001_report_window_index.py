"""Add backtest report window composite index.

Revision ID: 20260701_0001
Revises: 20260629_0006
Create Date: 2026-07-01

CLI 报告批量入 DB 后，详情页和窗口表会按 (标的, 周期, 窗口起点)
过滤。现有单列索引 (interval) 无法组合命中；新增复合索引
``(instrument_id, interval, validation_start)`` 让"按标的+周期+窗口
起点"查询走索引而非全表扫。

旧索引保留：单列查询仍命中 ``interval`` / ``validation_start`` 列扫。
"""

from __future__ import annotations

from alembic import op


revision = "20260701_0001"
down_revision = "20260629_0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "ix_backtest_reports_window_lookup",
        "backtest_reports",
        ["instrument_id", "interval", "validation_start"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_backtest_reports_window_lookup", table_name="backtest_reports")
