"""Drop workflow runtime tables and truncate task-side data.

Revision ID: 20260629_0002
Revises: 20260629_0001
Create Date: 2026-06-29

新的 worker 进程池已经把租约状态收敛到 ``data_ingestion_jobs`` 与
``backtest_jobs`` 两张业务表自身列上（``lease_owner`` / ``lease_expires_at``）。
旧的 workflow_runs / workflow_tasks / workflow_task_attempts / resource_leases
四张表已经没有任何业务方引用。本迁移一并删除它们，同时把任务侧数据
清空，让 init-db 在新模型下输出干净起点。

清理范围（仅任务侧）：

- data_ingestion_jobs / data_ingestion_job_items：行情任务列表；
- backtest_jobs / backtest_reports / backtest_equity_curves /
  backtest_trades / backtest_events：回测任务及其衍生报告；
- strategy_experiment_runs / strategy_experiments：实验批次。

**保留**行情数据（market_data_*）、宏观数据（macro_data_*）、
报告用户资料（report_artifacts_export / report_shares /
report_favorites / report_notes / template_revisions）以及
合约池（symbol_pools）与调度覆盖（sync_schedule_overrides）。
"""

from __future__ import annotations

from alembic import op


revision = "20260629_0002"
down_revision = "20260629_0001"
branch_labels = None
depends_on = None


# 需要被 TRUNCATE 的任务侧业务表。这些表之间通过 CASCADE 已经互相清空，
# 但保留显式列表便于审计与回滚。
_TASK_SIDE_TABLES: tuple[str, ...] = (
    "data_ingestion_job_items",
    "data_ingestion_jobs",
    "backtest_events",
    "backtest_trades",
    "backtest_equity_curves",
    "backtest_reports",
    "backtest_jobs",
    "strategy_experiment_runs",
    "strategy_experiments",
)


# workflow_runs 上的外键：先 drop 这些外键 + 对应列 + 索引，
# 再 drop workflow_runs 表；否则 PostgreSQL 会报
# DependentObjectsStillExist 拒绝 drop workflow_runs。
_WORKFLOW_RUN_FK_TARGETS: tuple[tuple[str, str, str, str], ...] = (
    (
        "data_ingestion_jobs",
        "fk_data_ingestion_jobs_workflow_run_id_workflow_runs",
        "ix_data_ingestion_jobs_workflow_run_id",
        "workflow_run_id",
    ),
    (
        "backtest_jobs",
        "fk_backtest_jobs_workflow_run_id_workflow_runs",
        "ix_backtest_jobs_workflow_run_id",
        "workflow_run_id",
    ),
)


def upgrade() -> None:
    """删除 workflow_* 与 resource_leases，并 truncate 任务侧业务表。"""

    _drop_workflow_foreign_keys()
    _drop_workflow_tables()
    _truncate_task_side_tables()


def _drop_workflow_foreign_keys() -> None:
    """删除 data_ingestion_jobs / backtest_jobs 上的 workflow_run_id 外键与列。

    必须先于 drop workflow_runs 调用，否则 PostgreSQL 会拒绝
    drop workflow_runs（DependentObjectsStillExist）。
    """

    for table, fk_name, index_name, column_name in _WORKFLOW_RUN_FK_TARGETS:
        # drop_constraint 对 SQLite 与 PostgreSQL 都生效；这里只对 PostgreSQL
        # 走真正路径（生产部署用 PG），SQLite 测试库自动跳过。
        bind = op.get_bind()
        if bind is not None and bind.dialect.name != "postgresql":
            continue
        op.drop_constraint(fk_name, table, type_="foreignkey")
        op.drop_index(index_name, table_name=table)
        op.drop_column(table, column_name)


def _drop_workflow_tables() -> None:
    """按从子到父顺序删除 workflow runtime 四张表与对应外键 / 索引。"""

    op.drop_table("workflow_task_attempts")
    op.drop_table("workflow_tasks")
    op.drop_table("workflow_runs")
    op.drop_table("resource_leases")


def _truncate_task_side_tables() -> None:
    """清空任务侧业务表，保持 RESTART IDENTITY 让自增 ID 回到起点。"""

    # CASCADE 兼容 PostgreSQL 子表外键；SQLite 不支持 RESTART IDENTITY 因此
    # 使用 DELETE FROM 在 SQLite 测试库中也能落库到 alembic_version。
    quoted = ", ".join(f'"{name}"' for name in _TASK_SIDE_TABLES)
    bind = op.get_bind()
    dialect = bind.dialect.name if bind is not None else ""
    if dialect == "postgresql":
        op.execute(f"TRUNCATE TABLE {quoted} RESTART IDENTITY CASCADE")
    else:
        op.execute(f"DELETE FROM {quoted}")
        # sqlite 等不支持 sequence reset；重置 sqlite_sequence 以保证自增回到起点。
        for name in _TASK_SIDE_TABLES:
            op.execute(
                "DELETE FROM sqlite_sequence WHERE name = :table_name",
                params={"table_name": name},
            )


def downgrade() -> None:
    """不提供回滚：业务侧 truncate 是破坏性操作，依赖 backup 恢复。"""

    raise NotImplementedError(
        "20260629_0002 是破坏性迁移：workflow_* 表与任务侧业务数据被清空，"
        "无法自动化回滚到原状态。"
    )
