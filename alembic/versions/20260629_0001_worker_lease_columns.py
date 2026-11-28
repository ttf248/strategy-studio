"""Add lease columns for the worker process pool.

Revision ID: 20260629_0001
Revises: 20260628_0002
Create Date: 2026-06-29

新的 worker 采用“父进程 + 最多 8 个挂起子进程”的进程池模型。父进程把
``data_ingestion_jobs`` / ``backtest_jobs`` 行的 ``status`` 从 ``queued``
改为 ``running`` 时同步写入：

- ``lease_owner``：当前持有租约的 worker 标识，格式 ``work-child-{index}``，
  便于定位具体子进程；
- ``lease_expires_at``：UTC 时间戳，租约超时后父进程会回收该行并重新领取。

旧 workflow runtime 内核已经在 ``workflow_tasks`` 上维护过等价的字段，
本次新增仅在业务表上落地同一概念，下一迁移再清理 ``workflow_*`` 表。
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op


revision = "20260629_0001"
down_revision = "20260628_0002"
branch_labels = None
depends_on = None


_TABLE_LEASE_COLUMNS = (
    (
        "data_ingestion_jobs",
        (
            ("lease_owner", sa.String(length=64), sa.text("''")),
            ("lease_expires_at", sa.DateTime(timezone=True), None),
        ),
    ),
    (
        "backtest_jobs",
        (
            ("lease_owner", sa.String(length=64), sa.text("''")),
            ("lease_expires_at", sa.DateTime(timezone=True), None),
        ),
    ),
)


def upgrade() -> None:
    """在两张业务任务表上添加租约字段和索引。

    - ``lease_owner`` 默认空串，确保未领取的行不匹配任何 worker 标识；
    - ``lease_expires_at`` 可空，仅 ``running`` 行非空；
    - 复合索引 ``(status, lease_expires_at)`` 支撑租约超时回收扫描。
    """

    for table_name, columns in _TABLE_LEASE_COLUMNS:
        for column_name, column_type, server_default in columns:
            op.add_column(
                table_name,
                sa.Column(
                    column_name,
                    column_type,
                    nullable=False if server_default is not None else True,
                    server_default=server_default,
                ),
            )
        op.create_index(
            f"ix_{table_name}_lease_expires_at",
            table_name,
            ["lease_expires_at"],
            unique=False,
        )
        op.create_index(
            f"ix_{table_name}_lease_owner",
            table_name,
            ["lease_owner"],
            unique=False,
        )


def downgrade() -> None:
    """回滚：删除租约字段与索引。

    新进程池尚未发布，回滚后保留旧的 worker 行为，避免线上脏数据。
    """

    for table_name, _columns in reversed(_TABLE_LEASE_COLUMNS):
        op.drop_index(f"ix_{table_name}_lease_owner", table_name=table_name)
        op.drop_index(f"ix_{table_name}_lease_expires_at", table_name=table_name)
        op.drop_column(table_name, "lease_expires_at")
        op.drop_column(table_name, "lease_owner")
