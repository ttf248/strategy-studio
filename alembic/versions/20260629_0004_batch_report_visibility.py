"""Add report batch metadata and child visibility.

Revision ID: 20260629_0004
Revises: 20260629_0003
"""

from alembic import op
import sqlalchemy as sa

revision = "20260629_0004"
down_revision = "20260629_0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("strategy_experiments", sa.Column("experiment_kind", sa.String(32), nullable=False, server_default="ad_hoc"))
    op.add_column("strategy_experiments", sa.Column("symbol_pool_key", sa.String(64), nullable=False, server_default=""))
    op.add_column("strategy_experiments", sa.Column("is_library_visible", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.create_index("ix_strategy_experiments_experiment_kind", "strategy_experiments", ["experiment_kind"])
    op.create_index("ix_strategy_experiments_symbol_pool_key", "strategy_experiments", ["symbol_pool_key"])
    op.create_index("ix_strategy_experiments_is_library_visible", "strategy_experiments", ["is_library_visible"])
    op.add_column("backtest_reports", sa.Column("is_library_visible", sa.Boolean(), nullable=False, server_default=sa.true()))
    op.create_index("ix_backtest_reports_is_library_visible", "backtest_reports", ["is_library_visible"])


def downgrade() -> None:
    op.drop_index("ix_backtest_reports_is_library_visible", table_name="backtest_reports")
    op.drop_column("backtest_reports", "is_library_visible")
    for name in ("is_library_visible", "symbol_pool_key", "experiment_kind"):
        op.drop_index(f"ix_strategy_experiments_{name}", table_name="strategy_experiments")
        op.drop_column("strategy_experiments", name)
