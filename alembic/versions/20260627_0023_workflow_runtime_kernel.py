"""Add workflow runtime kernel tables.

Revision ID: 20260627_0023
Revises: 20260627_0022
Create Date: 2026-06-27

为 work 架构重构引入统一工作流、任务、任务尝试和资源租约表。
旧的行情任务和回测任务通过可空 workflow_run_id 关联到新内核，便于
后续一次性切换执行器，同时保持现有任务表兼容。
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


revision = "20260627_0023"
down_revision = "20260627_0022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "workflow_runs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("run_type", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="queued"),
        sa.Column("priority", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("requested_by", sa.String(length=64), nullable=False, server_default="system"),
        sa.Column("requested_via", sa.String(length=16), nullable=False, server_default="api"),
        sa.Column("external_job_kind", sa.String(length=32), nullable=False, server_default=""),
        sa.Column("external_job_id", sa.Integer(), nullable=True),
        sa.Column(
            "summary_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("error_message", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_workflow_runs_run_type"), "workflow_runs", ["run_type"], unique=False)
    op.create_index(op.f("ix_workflow_runs_status"), "workflow_runs", ["status"], unique=False)
    op.create_index(op.f("ix_workflow_runs_external_job_kind"), "workflow_runs", ["external_job_kind"], unique=False)
    op.create_index(op.f("ix_workflow_runs_external_job_id"), "workflow_runs", ["external_job_id"], unique=False)
    op.create_index("ix_workflow_runs_status_created", "workflow_runs", ["status", "created_at"], unique=False)

    op.create_table(
        "workflow_tasks",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("run_id", sa.Integer(), nullable=False),
        sa.Column("task_type", sa.String(length=64), nullable=False),
        sa.Column("queue_name", sa.String(length=64), nullable=False),
        sa.Column("resource_class", sa.String(length=32), nullable=False, server_default=""),
        sa.Column("state", sa.String(length=16), nullable=False, server_default="blocked"),
        sa.Column("priority", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("scheduled_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "payload_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("payload_ref", sa.String(length=512), nullable=False, server_default=""),
        sa.Column(
            "result_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "depends_on_task_ids",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("attempt", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="3"),
        sa.Column("lease_owner", sa.String(length=128), nullable=False, server_default=""),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["run_id"], ["workflow_runs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_workflow_tasks_run_id"), "workflow_tasks", ["run_id"], unique=False)
    op.create_index(op.f("ix_workflow_tasks_task_type"), "workflow_tasks", ["task_type"], unique=False)
    op.create_index(op.f("ix_workflow_tasks_queue_name"), "workflow_tasks", ["queue_name"], unique=False)
    op.create_index(op.f("ix_workflow_tasks_resource_class"), "workflow_tasks", ["resource_class"], unique=False)
    op.create_index(op.f("ix_workflow_tasks_state"), "workflow_tasks", ["state"], unique=False)
    op.create_index(op.f("ix_workflow_tasks_scheduled_at"), "workflow_tasks", ["scheduled_at"], unique=False)
    op.create_index(op.f("ix_workflow_tasks_lease_owner"), "workflow_tasks", ["lease_owner"], unique=False)
    op.create_index(op.f("ix_workflow_tasks_lease_expires_at"), "workflow_tasks", ["lease_expires_at"], unique=False)
    op.create_index(
        "ix_workflow_tasks_queue_state_schedule_priority",
        "workflow_tasks",
        ["queue_name", "state", "scheduled_at", "priority", "id"],
        unique=False,
    )
    op.create_index("ix_workflow_tasks_run_state", "workflow_tasks", ["run_id", "state"], unique=False)

    op.create_table(
        "workflow_task_attempts",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("task_id", sa.Integer(), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("worker_name", sa.String(length=128), nullable=False, server_default=""),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="running"),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("exit_code", sa.Integer(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=False, server_default=""),
        sa.Column(
            "metrics_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.ForeignKeyConstraint(["task_id"], ["workflow_tasks.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("task_id", "attempt", name="uq_workflow_task_attempts_task_attempt"),
    )
    op.create_index(op.f("ix_workflow_task_attempts_task_id"), "workflow_task_attempts", ["task_id"], unique=False)
    op.create_index(op.f("ix_workflow_task_attempts_worker_name"), "workflow_task_attempts", ["worker_name"], unique=False)
    op.create_index(op.f("ix_workflow_task_attempts_status"), "workflow_task_attempts", ["status"], unique=False)

    op.create_table(
        "resource_leases",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("resource_key", sa.String(length=128), nullable=False),
        sa.Column("capacity", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("allocated", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "details_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("resource_key"),
    )
    op.create_index(op.f("ix_resource_leases_resource_key"), "resource_leases", ["resource_key"], unique=False)

    op.add_column("data_ingestion_jobs", sa.Column("workflow_run_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "fk_data_ingestion_jobs_workflow_run_id_workflow_runs",
        "data_ingestion_jobs",
        "workflow_runs",
        ["workflow_run_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(op.f("ix_data_ingestion_jobs_workflow_run_id"), "data_ingestion_jobs", ["workflow_run_id"], unique=False)

    op.add_column("backtest_jobs", sa.Column("workflow_run_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "fk_backtest_jobs_workflow_run_id_workflow_runs",
        "backtest_jobs",
        "workflow_runs",
        ["workflow_run_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(op.f("ix_backtest_jobs_workflow_run_id"), "backtest_jobs", ["workflow_run_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_backtest_jobs_workflow_run_id"), table_name="backtest_jobs")
    op.drop_constraint("fk_backtest_jobs_workflow_run_id_workflow_runs", "backtest_jobs", type_="foreignkey")
    op.drop_column("backtest_jobs", "workflow_run_id")

    op.drop_index(op.f("ix_data_ingestion_jobs_workflow_run_id"), table_name="data_ingestion_jobs")
    op.drop_constraint(
        "fk_data_ingestion_jobs_workflow_run_id_workflow_runs",
        "data_ingestion_jobs",
        type_="foreignkey",
    )
    op.drop_column("data_ingestion_jobs", "workflow_run_id")

    op.drop_index(op.f("ix_resource_leases_resource_key"), table_name="resource_leases")
    op.drop_table("resource_leases")

    op.drop_index(op.f("ix_workflow_task_attempts_status"), table_name="workflow_task_attempts")
    op.drop_index(op.f("ix_workflow_task_attempts_worker_name"), table_name="workflow_task_attempts")
    op.drop_index(op.f("ix_workflow_task_attempts_task_id"), table_name="workflow_task_attempts")
    op.drop_table("workflow_task_attempts")

    op.drop_index("ix_workflow_tasks_run_state", table_name="workflow_tasks")
    op.drop_index("ix_workflow_tasks_queue_state_schedule_priority", table_name="workflow_tasks")
    op.drop_index(op.f("ix_workflow_tasks_lease_expires_at"), table_name="workflow_tasks")
    op.drop_index(op.f("ix_workflow_tasks_lease_owner"), table_name="workflow_tasks")
    op.drop_index(op.f("ix_workflow_tasks_scheduled_at"), table_name="workflow_tasks")
    op.drop_index(op.f("ix_workflow_tasks_state"), table_name="workflow_tasks")
    op.drop_index(op.f("ix_workflow_tasks_resource_class"), table_name="workflow_tasks")
    op.drop_index(op.f("ix_workflow_tasks_queue_name"), table_name="workflow_tasks")
    op.drop_index(op.f("ix_workflow_tasks_task_type"), table_name="workflow_tasks")
    op.drop_index(op.f("ix_workflow_tasks_run_id"), table_name="workflow_tasks")
    op.drop_table("workflow_tasks")

    op.drop_index("ix_workflow_runs_status_created", table_name="workflow_runs")
    op.drop_index(op.f("ix_workflow_runs_external_job_id"), table_name="workflow_runs")
    op.drop_index(op.f("ix_workflow_runs_external_job_kind"), table_name="workflow_runs")
    op.drop_index(op.f("ix_workflow_runs_status"), table_name="workflow_runs")
    op.drop_index(op.f("ix_workflow_runs_run_type"), table_name="workflow_runs")
    op.drop_table("workflow_runs")
