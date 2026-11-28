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


def _tail_text_file(path: Path, limit: int) -> list[str]:
    """按行尾读日志文件。

    平台历史日志可能很大，运维页只需要最近若干行；这里从文件尾部逐块读取，
    避免把十几 MB 的日志完整载入内存。
    """

    return list(_tail_text_file_window(path, limit)["lines"])



def _tail_text_file_window(path: Path, limit: int) -> dict[str, object]:
    """按行尾读取日志并返回字节窗口元数据。

    运维页的“最新 200 条 / 自动滚动”需要知道本次响应确实来自文件尾部。
    ``start_byte`` 用保留换行符的 bytes 切片计算，能标出本次 tail 窗口在
    原始日志文件中的位置；前端据此说明是否截断了更早日志。
    """

    if limit <= 0:
        return {
            "lines": [],
            "start_byte": 0,
            "end_byte": 0,
            "file_size_bytes": 0,
            "is_tail": True,
            "truncated_head": False,
        }
    chunk_size = 8192
    chunks: list[bytes] = []
    remaining = b""
    file_size = 0
    position = 0
    with path.open("rb") as file_obj:
        file_obj.seek(0, os.SEEK_END)
        file_size = file_obj.tell()
        position = file_size
        while position > 0 and len(remaining.splitlines()) <= limit:
            read_size = min(chunk_size, position)
            position -= read_size
            file_obj.seek(position)
            chunks.append(file_obj.read(read_size))
            remaining = b"".join(reversed(chunks))
    line_chunks = remaining.splitlines(keepends=True)[-limit:]
    window_size = sum(len(line) for line in line_chunks)
    start_byte = max(0, file_size - window_size)
    lines = [line.rstrip(b"\r\n").decode("utf-8", errors="replace") for line in line_chunks]
    return {
        "lines": lines,
        "start_byte": start_byte,
        "end_byte": file_size,
        "file_size_bytes": file_size,
        "is_tail": True,
        "truncated_head": start_byte > 0,
    }



def _find_latest_log_file(service: str) -> Path | None:
    """按服务名选择最近更新的日志文件，范围限定在仓库 log/ 目录。"""

    if not LOG_DIR.exists():
        return None
    candidates: list[Path] = []
    for pattern in SERVICE_LOG_PATTERNS.get(service, SERVICE_LOG_PATTERNS["api"]):
        candidates.extend(path for path in LOG_DIR.glob(pattern) if path.is_file())
    if not candidates:
        return None
    return max(candidates, key=lambda path: path.stat().st_mtime)



def _find_latest_log_files(service: str) -> list[tuple[str, Path]]:
    """返回服务对应的日志文件；service=all 时合并各服务最近日志。"""

    if service == "all":
        files: list[tuple[str, Path]] = []
        for service_name in SERVICE_LOG_PATTERNS:
            latest = _find_latest_log_file(service_name)
            if latest is not None:
                files.append((service_name, latest))
        return files
    latest_log = _find_latest_log_file(service)
    return [(service, latest_log)] if latest_log is not None else []



def _display_path(path: Path) -> str:
    try:
        return str(path.relative_to(PROJECT_ROOT))
    except ValueError:
        return str(path)



def _log_file_descriptor(service: str, path: Path, tail_window: dict[str, object] | None = None) -> dict[str, object]:
    """返回日志源文件元数据，供前端展示"最新 N 条"的真实来源。"""

    try:
        stat = path.stat()
        updated_at = datetime.fromtimestamp(stat.st_mtime, UTC).isoformat(sep=" ")
        size_bytes = stat.st_size
    except OSError:
        updated_at = ""
        size_bytes = None
    descriptor = {
        "service": service,
        "path": _display_path(path),
        "updated_at": updated_at,
        "size_bytes": size_bytes,
    }
    if tail_window is not None:
        descriptor["tail_start_byte"] = tail_window.get("start_byte")
        descriptor["tail_end_byte"] = tail_window.get("end_byte")
        descriptor["tail_line_count"] = len(tail_window.get("lines", []))
        descriptor["tail_truncated_head"] = bool(tail_window.get("truncated_head"))
    return descriptor



def _parse_log_entry(raw_line: str, service: str) -> dict[str, object]:
    """把一行日志解析为前端可筛选的结构化条目，保留 raw 便于兜底展示。"""

    match = LOG_ENTRY_RE.match(raw_line.strip())
    timestamp = ""
    level = "LOG"
    message = raw_line.strip()
    component = service
    if match:
        timestamp = str(match.group("timestamp") or "")
        matched_level = str(match.group("level") or "").upper()
        if matched_level == "WARNING":
            matched_level = "WARN"
        level = matched_level if matched_level in LOG_LEVELS else "LOG"
        message = str(match.group("message") or raw_line).strip()
    component_match = LOG_COMPONENT_RE.match(message)
    if component_match:
        component = str(component_match.group("component") or service).strip()
        message = str(component_match.group("message") or "").strip()
    upper_raw = raw_line.upper()
    if level == "LOG":
        if "ERROR" in upper_raw:
            level = "ERROR"
        elif "WARN" in upper_raw:
            level = "WARN"
        elif "INFO" in upper_raw:
            level = "INFO"
    return {
        "timestamp": timestamp,
        "level": level,
        "service": service,
        "component": component,
        "message": message,
        "raw": raw_line,
    }



def fetch_platform_logs(service: str = "api", limit: int = 200, level: str = "all", q: str | None = None) -> dict[str, object]:
    normalized_service = service if service in {**SERVICE_LOG_KEYWORDS, "all": ()} else "api"
    bounded_limit = min(max(limit, 1), 500)
    normalized_level = level.upper() if level else "ALL"
    if normalized_level == "WARNING":
        normalized_level = "WARN"
    keyword = (q or "").strip().lower()
    files = _find_latest_log_files(normalized_service)
    generated_at = datetime.now(UTC).isoformat(sep=" ")
    if not files:
        message = f"未找到 {normalized_service} 服务日志文件；当前平台可能仍在终端窗口输出日志。"
        return {
            "service": normalized_service,
            "source": "",
            "lines": [message],
            "entries": [_parse_log_entry(message, normalized_service)],
            "level": normalized_level,
            "q": q or "",
            "source_files": [],
            "window": {
                "requested_limit": limit,
                "limit": bounded_limit,
                "max_limit": 500,
                "returned_count": 1,
                "source_count": 0,
                "generated_at": generated_at,
                "empty_reason": "no_log_file",
                "tail": True,
                "tail_window_bytes": 0,
                "source_bytes": 0,
                "truncated_head": False,
            },
        }

    entries: list[dict[str, object]] = []
    sources: list[str] = []
    source_files: list[dict[str, object]] = []
    source_bytes = 0
    tail_window_bytes = 0
    truncated_head = False
    per_file_limit = bounded_limit if normalized_service != "all" else max(20, bounded_limit // max(1, len(files)))
    for service_name, path in files:
        tail_window = _tail_text_file_window(path, per_file_limit)
        sources.append(_display_path(path))
        source_files.append(_log_file_descriptor(service_name, path, tail_window))
        source_bytes += int(tail_window.get("file_size_bytes") or 0)
        tail_window_bytes += max(0, int(tail_window.get("end_byte") or 0) - int(tail_window.get("start_byte") or 0))
        truncated_head = truncated_head or bool(tail_window.get("truncated_head"))
        entries.extend(_parse_log_entry(line, service_name) for line in tail_window.get("lines", []))
    filtered_entries = []
    for entry in entries:
        entry_level = str(entry["level"]).upper()
        raw_text = str(entry["raw"]).lower()
        if normalized_level not in {"ALL", ""} and entry_level != normalized_level:
            continue
        if keyword and keyword not in raw_text:
            continue
        filtered_entries.append(entry)
    filtered_entries = filtered_entries[-bounded_limit:]
    return {
        "service": normalized_service,
        "source": "；".join(sources),
        "lines": [str(entry["raw"]) for entry in filtered_entries],
        "entries": filtered_entries,
        "level": normalized_level,
        "q": q or "",
        "source_files": source_files,
        "window": {
            "requested_limit": limit,
            "limit": bounded_limit,
            "max_limit": 500,
            "returned_count": len(filtered_entries),
            "source_count": len(source_files),
            "generated_at": generated_at,
            "empty_reason": "" if filtered_entries else "filtered_empty",
            "tail": True,
            "tail_window_bytes": tail_window_bytes,
            "source_bytes": source_bytes,
            "truncated_head": truncated_head,
        },
    }



def export_platform_logs(service: str = "all", limit: int = 500, level: str = "all", q: str | None = None) -> dict[str, object]:
    """导出当前日志视图为纯文本。

    后端统一复用 ``fetch_platform_logs`` 的服务 / 级别 / 关键字过滤逻辑，避免
    前端只能导出已经加载到浏览器里的 200 行。
    """

    payload = fetch_platform_logs(service=service, limit=limit, level=level, q=q)
    lines = [str(line) for line in payload.get("lines", [])]
    normalized_service = str(payload.get("service") or service or "all")
    normalized_level = str(payload.get("level") or level or "all").lower()
    generated_at = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    filename = f"platform-{normalized_service}-{normalized_level}-{generated_at}.log"
    source = str(payload.get("source") or "")
    window = dict(payload.get("window") or {})
    source_files = [item for item in payload.get("source_files", []) if isinstance(item, dict)]
    tail_window_bytes = int(window.get("tail_window_bytes") or 0)
    source_bytes = int(window.get("source_bytes") or 0)
    source_file_headers = [
        "# source_file="
        + " ".join(
            [
                str(item.get("service") or ""),
                str(item.get("path") or ""),
                f"size={item.get('size_bytes') if item.get('size_bytes') is not None else ''}",
                f"tail={item.get('tail_start_byte') if item.get('tail_start_byte') is not None else ''}-{item.get('tail_end_byte') if item.get('tail_end_byte') is not None else ''}",
                f"lines={item.get('tail_line_count') if item.get('tail_line_count') is not None else ''}",
                f"truncated={bool(item.get('tail_truncated_head'))}",
            ]
        )
        for item in source_files
    ]
    header = [
        f"# service={normalized_service}",
        f"# level={normalized_level}",
        f"# q={q or ''}",
        f"# source={source}",
        f"# requested_limit={window.get('requested_limit', limit)}",
        f"# returned_count={len(lines)}",
        f"# source_count={window.get('source_count', len(source_files))}",
        f"# tail={bool(window.get('tail', True))}",
        f"# tail_window_bytes={tail_window_bytes}",
        f"# source_bytes={source_bytes}",
        f"# truncated_head={bool(window.get('truncated_head', False))}",
        *source_file_headers,
        f"# exported_at={datetime.now(UTC).isoformat(sep=' ')}",
        "",
    ]
    body = "\n".join([*header, *lines])
    if body and not body.endswith("\n"):
        body += "\n"
    return {
        "filename": filename,
        "content": body,
        "line_count": len(lines),
        "service": normalized_service,
        "level": normalized_level,
        "source": source,
        "window": window,
        "source_files": source_files,
        "tail_window_bytes": tail_window_bytes,
        "source_bytes": source_bytes,
    }



