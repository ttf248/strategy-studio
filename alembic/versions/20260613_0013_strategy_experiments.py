"""Add strategy experiment orchestration tables.

Revision ID: 20260613_0013
Revises: 20260613_0012
Create Date: 2026-06-13
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "20260613_0013"
down_revision = "20260613_0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "strategy_experiments",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("experiment_key", sa.String(length=64), nullable=False),
        sa.Column("experiment_name", sa.String(length=128), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("requested_by", sa.String(length=64), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("tags_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("config_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("summary_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("experiment_key", name="uq_strategy_experiments_key"),
    )
    op.create_index("ix_strategy_experiments_experiment_key", "strategy_experiments", ["experiment_key"], unique=False)
    op.create_index("ix_strategy_experiments_status", "strategy_experiments", ["status"], unique=False)

    op.create_table(
        "strategy_experiment_runs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("experiment_id", sa.Integer(), nullable=False),
        sa.Column("run_order", sa.Integer(), nullable=False),
        sa.Column("run_label", sa.String(length=128), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("symbol", sa.String(length=32), nullable=False),
        sa.Column("interval", sa.String(length=16), nullable=False),
        sa.Column("strategy_kind", sa.String(length=64), nullable=False),
        sa.Column("backtest_job_id", sa.Integer(), nullable=True),
        sa.Column("report_id", sa.Integer(), nullable=True),
        sa.Column("request_payload_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("result_summary_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["backtest_job_id"], ["backtest_jobs.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["experiment_id"], ["strategy_experiments.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["report_id"], ["backtest_reports.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("backtest_job_id", name="uq_strategy_experiment_runs_job"),
        sa.UniqueConstraint("experiment_id", "run_order", name="uq_strategy_experiment_runs_order"),
    )
    op.create_index("ix_strategy_experiment_runs_experiment_id", "strategy_experiment_runs", ["experiment_id"], unique=False)
    op.create_index("ix_strategy_experiment_runs_status", "strategy_experiment_runs", ["status"], unique=False)
    op.create_index("ix_strategy_experiment_runs_symbol", "strategy_experiment_runs", ["symbol"], unique=False)
    op.create_index("ix_strategy_experiment_runs_interval", "strategy_experiment_runs", ["interval"], unique=False)
    op.create_index("ix_strategy_experiment_runs_strategy_kind", "strategy_experiment_runs", ["strategy_kind"], unique=False)
    op.create_index("ix_strategy_experiment_runs_backtest_job_id", "strategy_experiment_runs", ["backtest_job_id"], unique=False)
    op.create_index("ix_strategy_experiment_runs_report_id", "strategy_experiment_runs", ["report_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_strategy_experiment_runs_report_id", table_name="strategy_experiment_runs")
    op.drop_index("ix_strategy_experiment_runs_backtest_job_id", table_name="strategy_experiment_runs")
    op.drop_index("ix_strategy_experiment_runs_strategy_kind", table_name="strategy_experiment_runs")
    op.drop_index("ix_strategy_experiment_runs_interval", table_name="strategy_experiment_runs")
    op.drop_index("ix_strategy_experiment_runs_symbol", table_name="strategy_experiment_runs")
    op.drop_index("ix_strategy_experiment_runs_status", table_name="strategy_experiment_runs")
    op.drop_index("ix_strategy_experiment_runs_experiment_id", table_name="strategy_experiment_runs")
    op.drop_table("strategy_experiment_runs")

    op.drop_index("ix_strategy_experiments_status", table_name="strategy_experiments")
    op.drop_index("ix_strategy_experiments_experiment_key", table_name="strategy_experiments")
    op.drop_table("strategy_experiments")
