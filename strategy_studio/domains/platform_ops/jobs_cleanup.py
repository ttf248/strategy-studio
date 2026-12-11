from __future__ import annotations

"""平台级过期任务清理服务。

约定：
- 删除 ``backtest_jobs`` 中已终态（succeeded / failed / cancelled）且
  ``submitted_at`` 早于 ``older_than_days`` 天的记录；
- 删除 ``data_ingestion_jobs`` 中已终态且 ``submitted_at`` 早于同样窗口
  的记录；
- 删除 ``report_artifacts_export`` 关联的落盘文件（如果还存在）；
- 返回 ``deleted_backtest_jobs / deleted_ingestion_jobs / deleted_files``
  三段计数，前端可展示清理结果。

默认 90 天；可通过 ``older_than_days`` 覆盖，最小 1 天、最大 365 天。
"""

import os
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete

from strategy_studio.persistence.models import (
    BacktestJob,
    DataIngestionJob,
    ReportArtifactExport,
)
from strategy_studio.persistence.session import open_session


TERMINAL_BACKTEST_STATUSES = ("succeeded", "failed", "cancelled")
TERMINAL_INGESTION_STATUSES = ("succeeded", "failed", "cancelled", "completed", "skipped")


def _normalize_days(older_than_days: int | None) -> int:
    if not older_than_days or older_than_days < 1:
        return 90
    if older_than_days > 365:
        return 365
    return int(older_than_days)


def cleanup_aged_jobs(older_than_days: int | None = None) -> dict[str, Any]:
    """清理过期任务与导出文件；返回三段计数。"""

    days = _normalize_days(older_than_days)
    cutoff = datetime.now(UTC) - timedelta(days=days)
    deleted_files: list[str] = []

    with open_session() as session:
        # 删除过期 report_artifacts_export 记录并尽量落盘清理
        export_rows = session.scalars(
            delete(ReportArtifactExport)
            .where(ReportArtifactExport.created_at < cutoff)
            .returning(ReportArtifactExport.payload_path)
        ).all() if hasattr(delete(ReportArtifactExport), "returning") else []
        # SQLite 不支持 RETURNING 时降级：先查再删
        if not export_rows:
            from sqlalchemy import select
            stale_rows = session.scalars(
                select(ReportArtifactExport).where(ReportArtifactExport.created_at < cutoff)
            ).all()
            for row in stale_rows:
                if row.payload_path and os.path.exists(row.payload_path):
                    try:
                        os.remove(row.payload_path)
                        deleted_files.append(row.payload_path)
                    except OSError:
                        pass
            session.execute(
                delete(ReportArtifactExport).where(ReportArtifactExport.created_at < cutoff)
            )
            deleted_export_count = len(stale_rows)
        else:
            for path in export_rows:
                if path and os.path.exists(path):
                    try:
                        os.remove(path)
                        deleted_files.append(path)
                    except OSError:
                        pass
            deleted_export_count = len(export_rows)

        deleted_backtest = session.execute(
            delete(BacktestJob).where(
                BacktestJob.status.in_(TERMINAL_BACKTEST_STATUSES),
                BacktestJob.submitted_at < cutoff,
            )
        ).rowcount or 0

        deleted_ingestion = session.execute(
            delete(DataIngestionJob).where(
                DataIngestionJob.status.in_(TERMINAL_INGESTION_STATUSES),
                DataIngestionJob.requested_at < cutoff,
            )
        ).rowcount or 0

        session.commit()

    return {
        "older_than_days": days,
        "cutoff_at": cutoff.isoformat(sep=" "),
        "deleted_backtest_jobs": int(deleted_backtest),
        "deleted_ingestion_jobs": int(deleted_ingestion),
        "deleted_export_records": int(deleted_export_count),
        "deleted_files": deleted_files,
        "summary": _build_cleanup_summary(
            deleted_backtest=int(deleted_backtest),
            deleted_ingestion=int(deleted_ingestion),
            deleted_export_records=int(deleted_export_count),
            deleted_file_count=len(deleted_files),
        ),
        "scope": {
            "retention_days": days,
            "terminal_backtest_statuses": list(TERMINAL_BACKTEST_STATUSES),
            "terminal_ingestion_statuses": list(TERMINAL_INGESTION_STATUSES),
            "includes_report_exports": True,
        },
    }


def _build_cleanup_summary(
    *,
    deleted_backtest: int,
    deleted_ingestion: int,
    deleted_export_records: int,
    deleted_file_count: int,
) -> dict[str, int]:
    """聚合本次清理的 4 段计数供前端"清理过期任务"弹窗展示。

    口径约定：
    - ``deleted_jobs``：回测任务 + 数据导入任务两类记录之和；
    - ``deleted_records``：再叠加 ``report_artifacts_export`` 行数；
    - ``deleted_files``：实际从磁盘移除的文件计数（是 export_records 的子集）；
    - ``total_deleted``：``deleted_records + 落盘文件 - 落盘文件``，避免与
      ``deleted_export_records`` 中"已落盘的那部分"重复计数，最终等于
      ``deleted_records``；命名保留是为了前端弹窗顶部展示"总计"语义。
    """

    deleted_records = deleted_backtest + deleted_ingestion + deleted_export_records
    return {
        "deleted_jobs": deleted_backtest + deleted_ingestion,
        "deleted_records": deleted_records,
        "deleted_files": deleted_file_count,
        # 文件已被 export_records 计入，避免重复计数；明确语义为"被影响行 + 落盘清理"。
        "total_deleted": deleted_records,
    }
