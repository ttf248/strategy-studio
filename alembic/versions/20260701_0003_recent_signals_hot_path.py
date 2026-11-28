"""Add recent signal endpoint hot-path indexes.

Revision ID: 20260701_0003
Revises: 20260701_0002
Create Date: 2026-07-01

``/api/signals/recent-buys`` 会按自然日窗口、signal_key 和 event_type
读取稀疏信号事件，再关联最新 K 线和信号回测报告。原有索引要么只按
``bar_time``，要么只按 ``signal_key``，在 EMA 等高频信号上需要做 bitmap
合并并回表扫描大量历史行；报告 lookup 也只有单列索引。

新增两个复合索引：

- ``market_data_signal_events(signal_key, bar_time DESC, event_type, series_id)``
  让指定信号的最近窗口查询直接按时间范围命中，同时满足倒序读取。
- ``backtest_reports(backtest_mode, instrument_id, signal_key,
  signal_parameter_hash, created_at DESC)`` 让近期信号列表只查本批事件相关
  报告 scope，避免按 ``backtest_mode='signal'`` 扫描所有历史报告。
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260701_0003"
down_revision = "20260701_0002"
branch_labels = None
depends_on = None


def _index_exists(conn, index_name: str) -> bool:
    """检查索引是否已存在；用于幂等部署。"""

    row = conn.execute(
        sa.text("SELECT 1 FROM pg_indexes WHERE indexname = :name"),
        {"name": index_name},
    ).first()
    return row is not None


def _create_index_if_missing(index_name: str, table_name: str, columns: list[object], **kwargs) -> None:
    """Alembic 0.x 不原生支持 ``IF NOT EXISTS``，手工跳过重复创建。"""

    conn = op.get_bind()
    if _index_exists(conn, index_name):
        return
    op.create_index(index_name, table_name, columns, **kwargs)


def upgrade() -> None:
    _create_index_if_missing(
        "ix_market_data_signal_events_recent_lookup",
        "market_data_signal_events",
        ["signal_key", sa.text("bar_time DESC"), "event_type", "series_id"],
    )
    _create_index_if_missing(
        "ix_backtest_reports_signal_scope_recent",
        "backtest_reports",
        [
            "backtest_mode",
            "instrument_id",
            "signal_key",
            "signal_parameter_hash",
            sa.text("created_at DESC"),
        ],
    )


def downgrade() -> None:
    op.drop_index("ix_backtest_reports_signal_scope_recent", table_name="backtest_reports")
    op.drop_index("ix_market_data_signal_events_recent_lookup", table_name="market_data_signal_events")
