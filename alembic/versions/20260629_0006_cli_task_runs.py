"""Add CLI task run orchestration tables.

Revision ID: 20260629_0006
Revises: 20260629_0005
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "20260629_0006"
down_revision = "20260629_0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "task_runs",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("run_key", sa.String(64), nullable=False),
        sa.Column("source_path", sa.Text(), nullable=False, server_default=""),
        sa.Column("source_hash", sa.String(64), nullable=False, server_default=""),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("status", sa.String(16), nullable=False, server_default="queued"),
        sa.Column("requested_by", sa.String(64), nullable=False, server_default="cli"),
        sa.Column("config_json", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("runtime_config_json", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("summary_json", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("total_items", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("completed_items", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("failed_items", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error_message", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("run_key", name="uq_task_runs_key"),
    )
    op.create_index("ix_task_runs_run_key", "task_runs", ["run_key"], unique=True)
    op.create_index("ix_task_runs_source_hash", "task_runs", ["source_hash"])
    op.create_index("ix_task_runs_status", "task_runs", ["status"])
    op.create_table(
        "task_run_items",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("run_id", sa.Integer(), sa.ForeignKey("task_runs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("item_order", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("name", sa.String(128), nullable=False, server_default=""),
        sa.Column("status", sa.String(16), nullable=False, server_default="queued"),
        sa.Column("progress_pct", sa.Float(), nullable=False, server_default="0"),
        sa.Column("stage_key", sa.String(32), nullable=False, server_default="queued"),
        sa.Column("stage_message", sa.Text(), nullable=False, server_default=""),
        sa.Column("job_kind", sa.String(32), nullable=False, server_default=""),
        sa.Column("job_id", sa.Integer(), nullable=True),
        sa.Column("report_id", sa.Integer(), nullable=True),
        sa.Column("export_path", sa.Text(), nullable=False, server_default=""),
        sa.Column("config_json", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("result_json", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("error_message", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("run_id", "item_order", name="uq_task_run_items_order"),
    )
    op.create_index("ix_task_run_items_run_id", "task_run_items", ["run_id"])
    op.create_index("ix_task_run_items_kind", "task_run_items", ["kind"])
    op.create_index("ix_task_run_items_status", "task_run_items", ["status"])
    op.create_index("ix_task_run_items_job_kind", "task_run_items", ["job_kind"])
    op.create_index("ix_task_run_items_job_id", "task_run_items", ["job_id"])
    op.create_index("ix_task_run_items_report_id", "task_run_items", ["report_id"])
    op.create_index("ix_task_run_items_job", "task_run_items", ["job_kind", "job_id"])


def downgrade() -> None:
    op.drop_table("task_run_items")
    op.drop_table("task_runs")
