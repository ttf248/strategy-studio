"""Add signal backtest report metadata.

Revision ID: 20260624_0016
Revises: 20260623_0015
Create Date: 2026-06-24

回测报告从单一策略口径扩展为策略/信号两种研究输入。旧报告统一标记为
strategy，新信号回测报告额外保存 signal_key 与参数哈希，便于列表筛选和详情解释。
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260624_0016"
down_revision = "20260623_0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("backtest_reports", sa.Column("backtest_mode", sa.String(length=16), nullable=False, server_default="strategy"))
    op.add_column("backtest_reports", sa.Column("signal_key", sa.String(length=64), nullable=False, server_default=""))
    op.add_column("backtest_reports", sa.Column("signal_parameter_hash", sa.String(length=40), nullable=False, server_default=""))
    op.create_index("ix_backtest_reports_backtest_mode", "backtest_reports", ["backtest_mode"], unique=False)
    op.create_index("ix_backtest_reports_signal_key", "backtest_reports", ["signal_key"], unique=False)
    op.create_index("ix_backtest_reports_signal_parameter_hash", "backtest_reports", ["signal_parameter_hash"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_backtest_reports_signal_parameter_hash", table_name="backtest_reports")
    op.drop_index("ix_backtest_reports_signal_key", table_name="backtest_reports")
    op.drop_index("ix_backtest_reports_backtest_mode", table_name="backtest_reports")
    op.drop_column("backtest_reports", "signal_parameter_hash")
    op.drop_column("backtest_reports", "signal_key")
    op.drop_column("backtest_reports", "backtest_mode")
