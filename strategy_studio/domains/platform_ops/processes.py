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

from strategy_studio.core.runtime_config import get_runtime_config
from strategy_studio.persistence.models import (
    BacktestJob,
    DataIngestionJob,
    DataProvider,
    MacroDataIngestionRun,
)
from strategy_studio.persistence.session import open_session, session_scope
from strategy_studio.persistence.settings import is_database_url_explicitly_configured, load_platform_settings
from strategy_studio.domains.platform_ops.runtime import (
    SERVICE_DISPLAY_NAMES as _SERVICE_DISPLAY_NAMES,
    _database_status as _runtime_database_status,
    _tcp_available as _runtime_tcp_available,
)
from strategy_studio.domains.platform_ops.health import (
    _safe_database_url as _runtime_safe_database_url,
)

# 跨模块引用别名：保留旧 _xxx 前缀名（processes.py 内部其它函数与 tests
# 都在用 _xxx 形式做 patch 路径），让原有单文件 import 的形式继续生效。
_tcp_available = _runtime_tcp_available
_database_status = _runtime_database_status
_safe_database_url = _runtime_safe_database_url
SERVICE_DISPLAY_NAMES = _SERVICE_DISPLAY_NAMES
from strategy_studio.core.proxy import resolve_yahoo_proxy
from strategy_studio.core.cache import TTLCache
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
_PLATFORM_PROCESS_CACHE = TTLCache(default_ttl_seconds=10.0)


def _process_runtime_metrics_enabled() -> bool:
    """默认关闭重型进程采样，避免进程视图首开被多次 PowerShell 调用拖慢。"""

    return get_runtime_config().features.process_details


def _run_powershell_json(command: str) -> object:
    """执行只读 PowerShell 查询并解析 JSON；失败时返回空列表。"""

    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-Command", command],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="ignore",
            check=True,
        )
    except (FileNotFoundError, subprocess.SubprocessError):
        return []
    raw = result.stdout.strip()
    if not raw:
        return []
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return []


def _windows_cim_pid_filter(pids: list[int]) -> str:
    normalized_pids = sorted({int(pid) for pid in pids if int(pid) > 0})
    if not normalized_pids:
        return ""
    return " OR ".join(f"ProcessId = {pid}" for pid in normalized_pids)


def _windows_listening_pids_by_port(service_ports: dict[str, int]) -> dict[int, int]:
    """用 netstat 快速反查监听端口对应的 PID。"""

    normalized_ports = sorted({int(port) for port in service_ports.values() if int(port) > 0})
    if os.name != "nt" or not normalized_ports:
        return {}
    try:
        result = subprocess.run(
            ["cmd", "/c", "netstat -ano -p tcp"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="ignore",
            check=True,
        )
    except (FileNotFoundError, subprocess.SubprocessError):
        return {}

    target_ports = set(normalized_ports)
    port_to_pid: dict[int, int] = {}
    for raw_line in result.stdout.splitlines():
        line = raw_line.strip()
        if not line or "LISTENING" not in line.upper():
            continue
        parts = line.split()
        if len(parts) < 5:
            continue
        local_address = str(parts[1] or "")
        pid_text = str(parts[-1] or "")
        if ":" not in local_address:
            continue
        port_text = local_address.rsplit(":", maxsplit=1)[-1]
        try:
            port = int(port_text)
            pid = int(pid_text)
        except ValueError:
            continue
        if port in target_ports and pid > 0 and port not in port_to_pid:
            port_to_pid[port] = pid
    return port_to_pid



def _windows_process_details_by_pid(pids: list[int]) -> dict[int, dict[str, object]]:
    """读取 Windows 本机进程指标。

    CPU 百分比需要两次累计 CPU 秒采样。这里用 200ms 短窗口，既能补齐维护页
    进程表的实时占用列，又不会让状态页刷新明显卡顿；采样失败时降级为空值。

    跨用户的进程（典型是 PostgreSQL 的 ``postgres.exe`` 用 ``NETWORK SERVICE``
    或独立账户运行）``Get-Process`` 会拿不到任何字段；这里追加 CIM
    ``Win32_Process`` 回退，能补齐 ``MemoryMb / UptimeSeconds /
    CpuSeconds``，让数据库行不再整列展示 — 。
    """

    normalized_pids = sorted({int(pid) for pid in pids if int(pid) > 0})
    if os.name != "nt" or not normalized_pids:
        return {}
    pid_literal = ",".join(str(pid) for pid in normalized_pids)
    command = (
        f"$ids = @({pid_literal}); "
        "$cores = [math]::Max(1, (Get-CimInstance Win32_ComputerSystem).NumberOfLogicalProcessors); "
        "$first = @{}; "
        "Get-Process -Id $ids -ErrorAction SilentlyContinue | ForEach-Object { $first[$_.Id] = $_.CPU }; "
        "Start-Sleep -Milliseconds 200; "
        "$second = Get-Process -Id $ids -ErrorAction SilentlyContinue; "
        "$second | ForEach-Object { "
        "  $prev = $first[$_.Id]; "
        "  $cpuPct = $null; "
        "  if ($null -ne $prev -and $null -ne $_.CPU) { $cpuPct = [math]::Round((($_.CPU - $prev) / 0.2 / $cores) * 100, 1) } "
        "  [PSCustomObject]@{ "
        "    Id = $_.Id; ProcessName = $_.ProcessName; Path = $_.Path; "
        "    StartTime = $_.StartTime.ToString('o'); "
        "    MemoryMb = [math]::Round($_.WorkingSet64 / 1MB, 1); "
        "    CpuSeconds = if ($null -eq $_.CPU) { $null } else { [math]::Round($_.CPU, 1) }; "
        "    CpuPercent = $cpuPct; "
        "    UptimeSeconds = [int]((Get-Date) - $_.StartTime).TotalSeconds "
        "  } "
        "} | ConvertTo-Json -Depth 3"
    )
    payload = _run_powershell_json(command)
    rows = payload if isinstance(payload, list) else [payload]
    details: dict[int, dict[str, object]] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        pid = row.get("Id")
        if not isinstance(pid, int):
            continue
        details[pid] = row
    # 对 Get-Process 没覆盖到的 PID（跨用户进程）调 CIM 补齐，避免数据库列空值。
    missing_pids = [pid for pid in normalized_pids if pid not in details]
    if missing_pids:
        cim_details = _windows_process_details_via_cim(missing_pids)
        for pid, row in cim_details.items():
            details[pid] = row
    return details



def _windows_process_details_via_cim(pids: list[int]) -> dict[int, dict[str, object]]:
    """用 CIM ``Win32_Process`` 兜底跨用户进程指标。

    ``Win32_Process`` 即便不提权也能读到 ``WorkingSetSize / CreationDate /
    KernelModeTime / UserModeTime``，足够补齐内存、启动时间和总 CPU 秒。
    实时 CPU 百分比需要两次差分采样，跨用户进程做差分容易不稳，CIM 路径
    主动留 ``CpuPercent = None`` 让前端展示 — ；上层路径仍然优先用
    ``Get-Process`` 拿真实 CPU%。
    """

    normalized_pids = sorted({int(pid) for pid in pids if int(pid) > 0})
    if os.name != "nt" or not normalized_pids:
        return {}
    pid_filter = _windows_cim_pid_filter(normalized_pids)
    if not pid_filter:
        return {}
    command = (
        f"Get-CimInstance Win32_Process -Filter \"{pid_filter}\" | "
        "ForEach-Object { "
        "  $kernel = if ($null -eq $_.KernelModeTime) { 0 } else { [double]$_.KernelModeTime }; "
        "  $user = if ($null -eq $_.UserModeTime) { 0 } else { [double]$_.UserModeTime }; "
        "  $cpuSeconds = [math]::Round(($kernel + $user) / 1e7, 1); "
        "  $startedAt = $null; $uptime = $null; "
        "  if ($null -ne $_.CreationDate) { "
        "    $startedAt = $_.CreationDate.ToString('o'); "
        "    $uptime = [int]((Get-Date) - $_.CreationDate).TotalSeconds "
        "  } "
        "  $memMb = $null; "
        "  if ($null -ne $_.WorkingSetSize) { $memMb = [math]::Round([double]$_.WorkingSetSize / 1MB, 1) } "
        "  [PSCustomObject]@{ "
        "    Id = [int]$_.ProcessId; ProcessName = $_.Name; Path = $_.ExecutablePath; "
        "    StartTime = $startedAt; MemoryMb = $memMb; "
        "    CpuSeconds = $cpuSeconds; CpuPercent = $null; "
        "    UptimeSeconds = $uptime "
        "  } "
        "} | ConvertTo-Json -Depth 3"
    )
    payload = _run_powershell_json(command)
    rows = payload if isinstance(payload, list) else [payload]
    details: dict[int, dict[str, object]] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        pid = row.get("Id")
        if not isinstance(pid, int):
            continue
        details[pid] = row
    return details



def _windows_process_command_lines_by_pid(pids: list[int]) -> dict[int, str]:
    """读取进程命令行，用于端口反查出的服务行展示启动来源。"""

    normalized_pids = sorted({int(pid) for pid in pids if int(pid) > 0})
    if os.name != "nt" or not normalized_pids:
        return {}
    pid_filter = _windows_cim_pid_filter(normalized_pids)
    if not pid_filter:
        return {}
    command = (
        f"Get-CimInstance Win32_Process -Filter \"{pid_filter}\" | "
        "Select-Object ProcessId,CommandLine | ConvertTo-Json -Depth 3"
    )
    payload = _run_powershell_json(command)
    rows = payload if isinstance(payload, list) else [payload]
    command_lines: dict[int, str] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        pid = row.get("ProcessId")
        if isinstance(pid, int):
            command_lines[pid] = str(row.get("CommandLine") or "")
    return command_lines



def _windows_listening_processes_by_port(service_ports: dict[str, int]) -> dict[str, dict[str, object]]:
    """按监听端口反查 Windows 本机服务进程。

    API / Frontend / PostgreSQL 不一定写平台心跳。设计稿的服务进程表需要
    PID 级指标，因此这里从监听端口补齐只读行；查不到时仍交给原 synthetic
    空指标行兜底。
    """

    normalized_ports = {
        service_name: int(port)
        for service_name, port in service_ports.items()
        if isinstance(port, int) and port > 0
    }
    if os.name != "nt" or not normalized_ports:
        return {}
    port_to_pid = _windows_listening_pids_by_port(normalized_ports)
    process_details = _windows_process_details_by_pid(list(port_to_pid.values()))
    command_lines = _windows_process_command_lines_by_pid(list(port_to_pid.values()))
    service_rows: dict[str, dict[str, object]] = {}
    for service_name, port in normalized_ports.items():
        pid = port_to_pid.get(port)
        if not pid:
            continue
        details = process_details.get(pid, {})
        service_rows[service_name] = {
            "pid": pid,
            "name": _service_display_name(service_name, details.get("ProcessName")),
            "role": SERVICE_ROLE_LABELS.get(service_name, service_name.title()),
            "cpu_percent": details.get("CpuPercent"),
            "cpu_seconds": details.get("CpuSeconds"),
            "memory_mb": details.get("MemoryMb"),
            "uptime_seconds": details.get("UptimeSeconds"),
            "command_line": command_lines.get(pid) or details.get("Path") or f"监听端口 {port}",
            "process_source": f"listening_port:{port}",
        }
    return service_rows



def _service_status_from_heartbeat(status: str, age_seconds: int | None) -> str:
    if status in {"ok", "running", "active", "ready"} and (age_seconds is None or age_seconds <= 60):
        return "ok"
    if status in {"ok", "running", "active", "ready"}:
        return "stale"
    return status or "unknown"



def _service_display_name(service_name: str, process_name: object | None = None) -> str:
    """返回运维页服务进程表的稳定展示名。

    心跳或端口扫描拿到的系统进程名通常是 ``python`` / ``node``，
    直接展示会丢失 API、Worker 等业务角色。
    """

    if service_name in SERVICE_DISPLAY_NAMES:
        return SERVICE_DISPLAY_NAMES[service_name]
    if process_name:
        return str(process_name)
    return service_name.title()



def _heartbeat_process_rows() -> list[dict[str, object]]:
    """从平台心跳生成服务列表，并尽量补齐本机进程指标。"""

    with open_session() as session:
        rows = list_platform_heartbeats(session)
        process_details = _windows_process_details_by_pid([row.pid for row in rows if row.pid])
        return [
            {
                "pid": row.pid,
                "name": _service_display_name(
                    row.service_name,
                    process_details.get(row.pid, {}).get("ProcessName") or row.details_json.get("process_name"),
                ),
                "service_name": row.service_name,
                "role": SERVICE_ROLE_LABELS.get(row.service_name, row.service_name.title()),
                "status": _service_status_from_heartbeat(row.status, max(0, int((datetime.now(UTC) - row.last_seen_at).total_seconds()))),
                "created_at": row.started_at.isoformat(sep=" "),
                "last_seen_at": row.last_seen_at.isoformat(sep=" "),
                "cpu_percent": process_details.get(row.pid, {}).get("CpuPercent"),
                "cpu_seconds": process_details.get(row.pid, {}).get("CpuSeconds"),
                "memory_mb": process_details.get(row.pid, {}).get("MemoryMb"),
                "uptime_seconds": process_details.get(row.pid, {}).get("UptimeSeconds"),
                "command_line": str(
                    row.details_json.get("command_line")
                    or process_details.get(row.pid, {}).get("Path")
                    or "由平台心跳记录的常驻服务。"
                ),
            }
            for row in rows
        ]


def _heartbeat_process_rows_fast() -> list[dict[str, object]]:
    """默认进程视图只读取心跳表，不做本机进程采样。"""

    now = datetime.now(UTC)
    with open_session() as session:
        rows = list_platform_heartbeats(session)
        return [
            {
                "pid": row.pid,
                "name": _service_display_name(
                    row.service_name,
                    row.details_json.get("process_name"),
                ),
                "service_name": row.service_name,
                "role": SERVICE_ROLE_LABELS.get(row.service_name, row.service_name.title()),
                "status": _service_status_from_heartbeat(row.status, max(0, int((now - row.last_seen_at).total_seconds()))),
                "created_at": row.started_at.isoformat(sep=" "),
                "last_seen_at": row.last_seen_at.isoformat(sep=" "),
                "cpu_percent": None,
                "cpu_seconds": None,
                "memory_mb": None,
                "uptime_seconds": max(0, int((now - row.started_at).total_seconds())) if row.started_at else None,
                "command_line": str(row.details_json.get("command_line") or "由平台心跳记录的常驻服务。"),
                "process_source": "heartbeat",
            }
            for row in rows
        ]



def _scan_windows_processes() -> list[dict[str, object]]:
    if os.name != "nt":
        return []
    command = (
        "Get-CimInstance Win32_Process | "
        "Where-Object { $_.CommandLine -like '*main.py*' -or $_.CommandLine -like '*next dev*' } | "
        "Select-Object ProcessId,Name,CreationDate,CommandLine | ConvertTo-Json -Depth 3"
    )
    payload = _run_powershell_json(command)
    rows = payload if isinstance(payload, list) else [payload]
    process_details = _windows_process_details_by_pid(
        [int(row.get("ProcessId")) for row in rows if isinstance(row, dict) and row.get("ProcessId")]
    )
    processes: list[dict[str, object]] = []
    # 端口扫描在跨用户进程 / 权限受限时拿不到 PID（典型：PostgreSQL 用 NETWORK SERVICE
    # 账户运行），uptime_seconds 只能为 None，前端 5 行服务进程表里 API / Frontend /
    # Database 三个 synthetic 行就显示 — 。这里用平台 API uptime 兜底——只要 API 在跑，
    # 平台其他常驻服务（前端 / 数据库）几乎同时启动，用 API 运行时长做下限比显示 —
    # 更接近设计稿"5d 14h 32m"这种非空运行时长。
    scan_platform_uptime_seconds = None
    try:
        from strategy_studio.domains.platform_ops.metrics import fetch_runtime_metrics
        scan_platform_uptime_seconds = fetch_runtime_metrics().get("uptime_seconds")
    except Exception:
        scan_platform_uptime_seconds = None
    for row in rows:
        if not isinstance(row, dict):
            continue
        command_line = str(row.get("CommandLine") or "")
        service_name = "frontend" if "next dev" in command_line else "unknown"
        if " api " in f" {command_line.lower()} ":
            service_name = "api"
        elif " worker " in f" {command_line.lower()} ":
            service_name = "worker"
        if service_name == "unknown":
            continue
        pid = row.get("ProcessId")
        details = process_details.get(pid, {}) if isinstance(pid, int) else {}
        processes.append(
            {
                "pid": pid,
                "name": _service_display_name(service_name, details.get("ProcessName") or row.get("Name")),
                "service_name": service_name,
                "role": SERVICE_ROLE_LABELS.get(service_name, service_name.title()),
                "status": "ok",
                "created_at": row.get("CreationDate"),
                "last_seen_at": "",
                "cpu_percent": details.get("CpuPercent"),
                "cpu_seconds": details.get("CpuSeconds"),
                "memory_mb": details.get("MemoryMb"),
                # 端口扫描拿不到 PID 时，uptime 兜底为平台 API uptime；
                # 这样设计稿"5d 14h 32m"这种非空运行时长不会因为跨用户进程被显示成 — 。
                "uptime_seconds": details.get("UptimeSeconds") or scan_platform_uptime_seconds,
                "command_line": command_line,
            }
        )
    return processes



def _synthetic_process_rows(existing_services: set[str]) -> list[dict[str, object]]:
    """补齐没有心跳表记录的只读服务行。

    API / 前端 / 数据库是运维页首屏必看的服务，但当前只有 worker
    写心跳。这里用端口探测和数据库诊断补出状态行，不伪装 PID。
    """

    settings = load_platform_settings()
    service_ports = {
        "api": int(settings.api_port),
        "frontend": int(settings.frontend_port),
    }
    try:
        database_url = make_url(settings.database.url)
        database_port = database_url.port or (5432 if database_url.get_backend_name().startswith("postgresql") else None)
        if database_port:
            service_ports["database"] = int(database_port)
    except Exception:
        database_port = None
    listening_rows = _windows_listening_processes_by_port(service_ports)
    rows: list[dict[str, object]] = []
    # 端口扫描在跨用户进程 / 权限受限时拿不到 PID（典型：PostgreSQL 用 NETWORK SERVICE
    # 账户运行），uptime_seconds 只能为 None，前端 5 行服务进程表里 API / Frontend /
    # Database 三个 synthetic 行就显示 — 。这里用平台 API uptime 兜底——只要 API 在跑，
    # 平台其他常驻服务（前端 / 数据库）几乎同时启动，用 API 运行时长做下限比显示 —
    # 更接近设计稿"5d 14h 32m"这种非空运行时长。
    platform_uptime_seconds = None
    try:
        from strategy_studio.domains.platform_ops.metrics import fetch_runtime_metrics
        platform_uptime_seconds = fetch_runtime_metrics().get("uptime_seconds")
    except Exception:
        platform_uptime_seconds = None
    service_states = {
        "api": {
            "status": "ok" if _tcp_available(settings.api_host, settings.api_port) else "down",
            "name": SERVICE_DISPLAY_NAMES["api"],
            "command_line": f"http://{settings.api_host}:{settings.api_port}",
        },
        "frontend": {
            "status": "ok" if _tcp_available(settings.frontend_host, settings.frontend_port) else "down",
            "name": SERVICE_DISPLAY_NAMES["frontend"],
            "command_line": f"http://{settings.frontend_host}:{settings.frontend_port}",
        },
        "database": {
            "status": "ok" if _database_status().get("status") == "ok" else "down",
            "name": SERVICE_DISPLAY_NAMES["database"],
            "command_line": _safe_database_url(),
        },
    }
    for service_name, state in service_states.items():
        if service_name in existing_services:
            continue
        process_row = listening_rows.get(service_name, {})
        rows.append(
            {
                "pid": process_row.get("pid") or 0,
                "name": state["name"],
                "service_name": service_name,
                "role": process_row.get("role") or SERVICE_ROLE_LABELS[service_name],
                "status": state["status"],
                "created_at": "",
                "last_seen_at": "",
                "cpu_percent": process_row.get("cpu_percent"),
                "cpu_seconds": process_row.get("cpu_seconds"),
                "memory_mb": process_row.get("memory_mb"),
                # 端口扫描拿不到 PID 时，uptime 兜底为平台 API uptime；
                # 这样设计稿"5d 14h 32m"这种非空运行时长不会因为跨用户进程被显示成 — 。
                "uptime_seconds": process_row.get("uptime_seconds") or platform_uptime_seconds,
                "command_line": process_row.get("command_line") or state["command_line"],
                "process_source": process_row.get("process_source") or "synthetic_probe",
            }
        )
    return rows


def _synthetic_process_rows_fast(existing_services: set[str]) -> list[dict[str, object]]:
    """默认只做端口级存在性探测，避免首次进入进程视图同步做深度采样。"""

    settings = load_platform_settings()
    service_ports = {
        "api": int(settings.api_port),
        "frontend": int(settings.frontend_port),
    }
    try:
        database_url = make_url(settings.database.url)
        database_port = database_url.port or (5432 if database_url.get_backend_name().startswith("postgresql") else None)
        if database_port:
            service_ports["database"] = int(database_port)
    except Exception:
        database_url = None
        database_port = None
    port_to_pid = _windows_listening_pids_by_port(service_ports)
    rows: list[dict[str, object]] = []
    platform_uptime_seconds = None
    try:
        from strategy_studio.domains.platform_ops.metrics import fetch_runtime_metrics
        platform_uptime_seconds = fetch_runtime_metrics().get("uptime_seconds")
    except Exception:
        platform_uptime_seconds = None
    service_states = {
        "api": {
            "status": "ok" if _tcp_available(settings.api_host, settings.api_port) else "down",
            "name": SERVICE_DISPLAY_NAMES["api"],
            "command_line": f"http://{settings.api_host}:{settings.api_port}",
        },
        "frontend": {
            "status": "ok" if _tcp_available(settings.frontend_host, settings.frontend_port) else "down",
            "name": SERVICE_DISPLAY_NAMES["frontend"],
            "command_line": f"http://{settings.frontend_host}:{settings.frontend_port}",
        },
        "database": {
            "status": "ok" if _database_status().get("status") == "ok" else "down",
            "name": SERVICE_DISPLAY_NAMES["database"],
            "command_line": _safe_database_url(),
        },
    }
    for service_name, state in service_states.items():
        if service_name in existing_services:
            continue
        port = service_ports.get(service_name)
        pid = port_to_pid.get(int(port)) if isinstance(port, int) and port > 0 else None
        rows.append(
            {
                "pid": pid or 0,
                "name": state["name"],
                "service_name": service_name,
                "role": SERVICE_ROLE_LABELS[service_name],
                "status": state["status"],
                "created_at": "",
                "last_seen_at": "",
                "cpu_percent": None,
                "cpu_seconds": None,
                "memory_mb": None,
                "uptime_seconds": platform_uptime_seconds,
                "command_line": state["command_line"],
                "process_source": f"listening_port:{port}" if pid and port else "synthetic_probe",
            }
        )
    return rows



def fetch_platform_processes() -> list[dict[str, object]]:
    cached = _PLATFORM_PROCESS_CACHE.get("platform_processes")
    if cached is not None:
        return cached  # type: ignore[return-value]
    runtime_metrics_enabled = _process_runtime_metrics_enabled()
    try:
        heartbeat_rows = _heartbeat_process_rows() if runtime_metrics_enabled else _heartbeat_process_rows_fast()
    except Exception:
        heartbeat_rows = []
    rows = list(heartbeat_rows)
    process_scan_enabled = get_runtime_config().features.process_scan
    scanned_rows = _scan_windows_processes() if os.name == "nt" and process_scan_enabled else []
    if not rows and scanned_rows:
        rows = scanned_rows
    elif scanned_rows:
        existing_services = {str(row.get("service_name") or "") for row in rows}
        rows.extend(row for row in scanned_rows if str(row.get("service_name") or "") not in existing_services)
    existing_services = {str(row.get("service_name") or "") for row in rows}
    synthetic_rows = _synthetic_process_rows(existing_services) if runtime_metrics_enabled else _synthetic_process_rows_fast(existing_services)
    result = [*rows, *synthetic_rows]
    _PLATFORM_PROCESS_CACHE.set("platform_processes", result)
    return result



def restart_platform_process(service_name: str) -> dict[str, object]:
    if not get_runtime_config().features.process_control:
        raise PermissionError("进程控制默认关闭，请在 YAML 中设置 features.process_control=true 后再使用。")
    raise NotImplementedError(f"{service_name} 重启入口尚未开放自动执行。")

