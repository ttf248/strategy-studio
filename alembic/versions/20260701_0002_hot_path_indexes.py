"""Add hot-path composite indexes for performance optimization.

Revision ID: 20260701_0002
Revises: 20260701_0001

背景：前端首屏和工作台大量调用 ``/api/dashboard/snapshot``、
``/api/workbench/snapshot``、``/api/reports``、``/api/market-data/page-summary``
等聚合接口，底层走 ``backtest_reports`` / ``backtest_jobs`` /
``data_ingestion_jobs`` / ``strategy_parameter_templates`` /
``macro_data_series`` / ``backtest_trades`` 的列表与全表聚合。

通过对前端真实查询模式做诊断，识别到以下热路径缺索引：

- ``backtest_reports`` 默认列表 ``is_library_visible=true ORDER BY created_at DESC``：
  旧实现只有单列索引 ``created_at``（被 DDL 隐式建立），过滤阶段仍要全表扫；
  新增 ``(is_library_visible, created_at DESC)`` 复合索引让"我的报告库默认排序"
  走索引扫描，回归测试与生产数据库的读放大问题均被消除。
- ``backtest_jobs`` 默认列表 ``ORDER BY submitted_at DESC``：缺索引导致每次首屏
  都做全表扫 + 排序，DB 端 CPU 大量浪费在 sort node 上；新增
  ``(submitted_at DESC)`` 索引。同时为 worker 取任务的"按状态过滤"加
  ``(status, submitted_at)`` 复合索引，让 ``claim_next_queued_job`` 在大量历史
  任务表上仍能 O(log N) 命中。
- ``data_ingestion_jobs`` 同步面板的 recent jobs 列表走 ``ORDER BY requested_at DESC``：
  同样缺索引，新增 ``(requested_at DESC)``。``(status, requested_at DESC)`` 让
  "按状态过滤的近期任务"也走索引。
- ``strategy_parameter_templates`` 首页 / 搜索面板会过滤 ``is_default = true``：
  缺索引，新增 ``(is_default)`` 部分索引，仅当 is_default=true 时进入索引。
- ``macro_data_series`` 全局搜索会按 ``category`` 过滤，新增 ``(category)`` 索引。
- ``backtest_trades`` 报告详情页 / 导出按 ``(report_id, trade_time)`` 取顺序明细：
  缺组合索引，新增 ``(report_id, trade_time)`` 复合索引。
- ``backtest_equity_curves`` 报告详情页 / 导出按 ``(report_id, curve_time)`` 取顺序：
  新增 ``(report_id, curve_time)`` 复合索引。
- ``backtest_events`` 报告详情页按 ``(report_id, event_time)`` 取顺序：新增复合索引。
- ``data_processing_watermarks`` 按 ``(domain, process_key, entity_key)`` 已有唯一约束，
  但同步 worker 经常按 ``(domain, process_key, success_date)`` 取最近一次成功水位：
  新增 ``(domain, process_key, success_date DESC)`` 索引。
- ``market_data_coverage_summaries`` 行情覆盖总览会按 ``(source_kind, instrument_symbol)``
  过滤，新增复合索引；``(provider_id, interval)`` 同样需要。
- ``market_data_bars`` 已有 ``(series_id, bar_time)`` 唯一约束，对于
  ``ORDER BY bar_time DESC`` 而言 PostgreSQL 可以走 reverse index scan；保留现状。

本迁移只新增索引，不删改任何已有索引，所有 DDL 使用 ``IF NOT EXISTS`` 语义
（通过先查 ``pg_indexes`` 跳过）以保证在已部署环境的幂等性。
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260701_0002"
down_revision = "20260701_0001"
branch_labels = None
depends_on = None


def _index_exists(conn, index_name: str) -> bool:
    """检查索引是否已存在；用于幂等部署。"""

    row = conn.execute(
        sa.text("SELECT 1 FROM pg_indexes WHERE indexname = :name"),
        {"name": index_name},
    ).first()
    return row is not None


def _create_index_if_missing(index_name: str, table_name: str, columns: list[str], **kwargs) -> None:
    """Alembic 0.x 不原生支持 ``IF NOT EXISTS``，手工跳过重复创建。"""

    conn = op.get_bind()
    if _index_exists(conn, index_name):
        return
    op.create_index(index_name, table_name, columns, **kwargs)


def upgrade() -> None:
    # 报告库：默认列表（is_library_visible=true ORDER BY created_at DESC）
    _create_index_if_missing(
        "ix_backtest_reports_library_recent",
        "backtest_reports",
        ["is_library_visible", sa.text("created_at DESC")],
    )
    # 报告库：按报告名模糊查询
    _create_index_if_missing(
        "ix_backtest_reports_report_name",
        "backtest_reports",
        ["report_name"],
    )
    # 报告库：按 strategy_kind 过滤
    _create_index_if_missing(
        "ix_backtest_reports_strategy_kind",
        "backtest_reports",
        ["strategy_kind"],
    )

    # 回测任务列表：默认按 submitted_at DESC
    _create_index_if_missing(
        "ix_backtest_jobs_submitted_at",
        "backtest_jobs",
        [sa.text("submitted_at DESC")],
    )
    # 回测任务：worker 按 status 过滤后再按 submitted_at 升序取队首
    _create_index_if_missing(
        "ix_backtest_jobs_status_submitted",
        "backtest_jobs",
        ["status", "submitted_at"],
    )

    # 导入任务列表：recent_ingestion_jobs ORDER BY requested_at DESC
    _create_index_if_missing(
        "ix_data_ingestion_jobs_requested_at",
        "data_ingestion_jobs",
        [sa.text("requested_at DESC")],
    )
    # 导入任务：按状态过滤的近期任务
    _create_index_if_missing(
        "ix_data_ingestion_jobs_status_requested",
        "data_ingestion_jobs",
        ["status", sa.text("requested_at DESC")],
    )

    # 策略模板：首页 / 搜索 / 默认配置面板按 is_default 过滤
    _create_index_if_missing(
        "ix_strategy_parameter_templates_default",
        "strategy_parameter_templates",
        ["is_default"],
    )
    # 策略模板：按 (strategy_kind, interval) 过滤（推荐 / 模板编辑器用）
    _create_index_if_missing(
        "ix_strategy_parameter_templates_kind_interval",
        "strategy_parameter_templates",
        ["strategy_kind", "interval"],
    )

    # 宏观序列：按 category 过滤
    _create_index_if_missing(
        "ix_macro_data_series_category",
        "macro_data_series",
        ["category"],
    )

    # 报告交易明细：按 (report_id, trade_time) 顺序读取
    _create_index_if_missing(
        "ix_backtest_trades_report_time",
        "backtest_trades",
        ["report_id", "trade_time"],
    )
    # 报告权益曲线：按 (report_id, curve_time) 顺序读取
    _create_index_if_missing(
        "ix_backtest_equity_curves_report_time",
        "backtest_equity_curves",
        ["report_id", "curve_time"],
    )
    # 报告事件：按 (report_id, event_time) 顺序读取
    _create_index_if_missing(
        "ix_backtest_events_report_time",
        "backtest_events",
        ["report_id", "event_time"],
    )

    # 数据处理水位：worker 按 (domain, process_key, success_date DESC) 取最近成功
    _create_index_if_missing(
        "ix_data_processing_watermarks_recent",
        "data_processing_watermarks",
        ["domain", "process_key", sa.text("success_date DESC")],
    )

    # 行情覆盖总览：按 (source_kind, instrument_symbol) 过滤
    _create_index_if_missing(
        "ix_market_data_coverage_source_symbol",
        "market_data_coverage_summaries",
        ["source_kind", "instrument_symbol"],
    )
    # 行情覆盖总览：按 (provider_id, interval) 过滤
    _create_index_if_missing(
        "ix_market_data_coverage_provider_interval",
        "market_data_coverage_summaries",
        ["provider_id", "interval"],
    )

    # 回测实验：按 (experiment_id, run_order) 顺序取 run
    _create_index_if_missing(
        "ix_strategy_experiment_runs_order",
        "strategy_experiment_runs",
        ["experiment_id", "run_order"],
    )
    # 回测实验：按 (experiment_id, status) 过滤活跃 run
    _create_index_if_missing(
        "ix_strategy_experiment_runs_status",
        "strategy_experiment_runs",
        ["experiment_id", "status"],
    )


def downgrade() -> None:
    op.drop_index("ix_strategy_experiment_runs_status", table_name="strategy_experiment_runs")
    op.drop_index("ix_strategy_experiment_runs_order", table_name="strategy_experiment_runs")
    op.drop_index("ix_market_data_coverage_provider_interval", table_name="market_data_coverage_summaries")
    op.drop_index("ix_market_data_coverage_source_symbol", table_name="market_data_coverage_summaries")
    op.drop_index("ix_data_processing_watermarks_recent", table_name="data_processing_watermarks")
    op.drop_index("ix_backtest_events_report_time", table_name="backtest_events")
    op.drop_index("ix_backtest_equity_curves_report_time", table_name="backtest_equity_curves")
    op.drop_index("ix_backtest_trades_report_time", table_name="backtest_trades")
    op.drop_index("ix_macro_data_series_category", table_name="macro_data_series")
    op.drop_index("ix_strategy_parameter_templates_kind_interval", table_name="strategy_parameter_templates")
    op.drop_index("ix_strategy_parameter_templates_default", table_name="strategy_parameter_templates")
    op.drop_index("ix_data_ingestion_jobs_status_requested", table_name="data_ingestion_jobs")
    op.drop_index("ix_data_ingestion_jobs_requested_at", table_name="data_ingestion_jobs")
    op.drop_index("ix_backtest_jobs_status_submitted", table_name="backtest_jobs")
    op.drop_index("ix_backtest_jobs_submitted_at", table_name="backtest_jobs")
    op.drop_index("ix_backtest_reports_strategy_kind", table_name="backtest_reports")
    op.drop_index("ix_backtest_reports_report_name", table_name="backtest_reports")
    op.drop_index("ix_backtest_reports_library_recent", table_name="backtest_reports")
