from __future__ import annotations

import os
import socket
import subprocess
import json
import re
import threading
import time
from collections import deque
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from alembic.config import Config
from alembic.script import ScriptDirectory
from loguru import logger
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.engine import make_url

from strategy_studio.persistence.models import (
    BacktestJob,
    DataIngestionJob,
    DataProvider,
    MacroDataIngestionRun,
)
from strategy_studio.persistence.session import open_session, session_scope
from strategy_studio.persistence.settings import is_database_url_explicitly_configured, load_platform_settings
from strategy_studio.core.proxy import resolve_yahoo_proxy
from strategy_studio.persistence.repositories.backtests import count_backtest_jobs_by_status
from strategy_studio.persistence.repositories.platform import (
    list_platform_heartbeats,
    upsert_platform_heartbeat,
)
from strategy_studio.domains.symbols.service import default_symbol_pool_key
from strategy_studio.domains.market_data.job_lifecycle import reconcile_stale_market_data_runtime
# 拆分后 integrity 依赖同包其他子模块；通过包级 __init__ 的导入顺序确保
# health/processes/logs/queue_metrics/runtime 在 integrity 之前完成加载。
from strategy_studio.domains.platform_ops.health import fetch_platform_status
from strategy_studio.domains.platform_ops.processes import fetch_platform_processes
from strategy_studio.domains.platform_ops.runtime import fetch_platform_queue_detail
from strategy_studio.domains.platform_ops.logs import fetch_platform_logs
from strategy_studio.domains.platform_ops.queue_metrics import fetch_queue_timeseries


SERVICE_LOG_KEYWORDS = {
    "api": ("api", "uvicorn", "fastapi"),
    "worker": ("worker", "backtest"),
    "frontend": ("frontend", "next"),
}
RUNNING_JOB_STATUSES = {"queued", "running", "cancel_requested"}
TERMINAL_SUCCESS_STATUSES = {"succeeded", "completed", "skipped"}
TERMINAL_FAILURE_STATUSES = {"failed", "error", "partially_failed"}
PROJECT_ROOT = Path(__file__).resolve().parents[2]
LOG_DIR = PROJECT_ROOT / "logs"
SERVICE_LOG_PATTERNS = {
    "api": ("*/http*.log", "http*.log", "api*.log", "platform_api*.log", "smoke-api*.log"),
    "worker": ("*/worker*.log", "worker*.log", "platform_worker*.log", "*worker*.log"),
    "frontend": ("*/frontend*.log", "frontend*.log", "platform_frontend*.log", "smoke-frontend*.log"),
}
LOG_LEVELS = {"DEBUG", "INFO", "WARN", "WARNING", "ERROR", "CRITICAL"}
LOG_ENTRY_RE = re.compile(
    r"^(?P<timestamp>\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?)?\s*"
    r"(?P<level>DEBUG|INFO|WARN|WARNING|ERROR|CRITICAL)?\s*(?P<message>.*)$",
    re.IGNORECASE,
)
LOG_COMPONENT_RE = re.compile(r"^\[(?P<component>[^\]]{1,48})\]\s*(?P<message>.*)$")
SERVICE_ROLE_LABELS = {
    "api": "API",
    "worker": "Worker",
    "frontend": "Proxy",
    "database": "Database",
}
SERVICE_DISPLAY_NAMES = {
    "api": "API Service",
    "worker": "Worker Service",
    "frontend": "Frontend Proxy",
    "database": "Database (PostgreSQL)",
}
FRONTEND_PROBE_WINDOW_SECONDS = 60
_FRONTEND_PROBE_HISTORY: deque[dict[str, object]] = deque(maxlen=240)


def export_platform_integrity_report(
    range_preset: str | None = None,
    queue_detail_limit: int = 40,
    log_limit: int = 200,
) -> dict[str, object]:
    """导出运维页数据完整报告。

    前端更多菜单里的“数据完整报告”需要拿到同一时刻的健康状态、服务进程、
    队列曲线和最近日志。统一放在后端生成，避免浏览器端分别请求多个接口时
    出现时间窗口不一致，也让下载附件的文件名和字段结构可被接口测试覆盖。
    """

    generated_at = datetime.now(UTC)
    safe_queue_limit = max(1, min(int(queue_detail_limit or 40), 200))
    safe_log_limit = max(1, min(int(log_limit or 200), 500))
    normalized_range = str(range_preset or "6h")
    status_payload = fetch_platform_status(include_diagnostics=True)
    processes_payload = fetch_platform_processes()
    queue_timeseries_payload = fetch_queue_timeseries(range_preset=normalized_range)
    queue_detail_payload = fetch_platform_queue_detail(limit=safe_queue_limit)
    logs_payload = fetch_platform_logs(service="all", limit=safe_log_limit, level="all", q=None)
    report = {
        "generated_at": generated_at.isoformat(sep=" "),
        "range_preset": queue_timeseries_payload.get("range_preset", normalized_range),
        "summary": {
            "api_status": status_payload.get("api", {}).get("status") if isinstance(status_payload.get("api"), dict) else None,
            "frontend_status": status_payload.get("frontend", {}).get("status") if isinstance(status_payload.get("frontend"), dict) else None,
            "database_status": status_payload.get("database", {}).get("status") if isinstance(status_payload.get("database"), dict) else None,
            "process_count": len(processes_payload),
            "queue_items": len(queue_detail_payload.get("items", [])),
            "log_lines": len(logs_payload.get("lines", [])),
        },
        "status": status_payload,
        "processes": processes_payload,
        "queue_timeseries": queue_timeseries_payload,
        "queue_detail": queue_detail_payload,
        "logs": logs_payload,
    }
    content = json.dumps(report, ensure_ascii=False, indent=2, default=str)
    if not content.endswith("\n"):
        content += "\n"
    filename = f"platform-integrity-report-{generated_at.strftime('%Y%m%d-%H%M%S')}.json"
    return {
        "filename": filename,
        "content": content,
        "generated_at": report["generated_at"],
        "range_preset": report["range_preset"],
        "section_count": 5,
        "summary": report["summary"],
    }



