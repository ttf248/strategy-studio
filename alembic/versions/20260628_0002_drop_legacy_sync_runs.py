"""Drop legacy data_sync_runs tables.

Revision ID: 20260628_0002
Revises: 20260628_0001
Create Date: 2026-06-28

旧的 ``data_sync_runs`` / ``data_sync_run_items`` 已被统一导入任务表
``data_ingestion_jobs`` / ``data_ingestion_job_items`` 完全替代。
本迁移删除遗留结构，避免后台继续维护两套口径。
"""
from __future__ import annotations

from alembic import op


revision = "20260628_0002"
down_revision = "20260628_0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_index("ix_data_sync_run_items_run_id", table_name="data_sync_run_items")
    op.drop_table("data_sync_run_items")
    op.drop_table("data_sync_runs")


def downgrade() -> None:
    raise NotImplementedError("该迁移不可逆：旧 data_sync_runs 已由统一 data_ingestion_jobs 替代。")
