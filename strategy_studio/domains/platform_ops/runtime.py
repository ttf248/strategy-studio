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

from strategy_studio.core.cache import TTLCache
from strategy_studio.core.runtime_config import get_runtime_config
from strategy_studio.persistence.models import (
    BacktestJob,
    DataIngestionJob,
    DataProvider,
    MacroDataIngestionRun,
)
from strategy_studio.persistence.session import open_session, session_scope
from strategy_studio.persistence.settings import is_database_url_explicitly_configured, load_platform_settings

# 注：runtime.py 与 health.py 互相 import 会触发循环导入。
# 这里用延迟导入：仅在 _database_status 实际被调用时才 import health。
# 旧 services/platform.py 是单文件，没有循环问题；拆包后用 _lazy 解决。
from strategy_studio.core.proxy import resolve_yahoo_proxy
from strategy_studio.persistence.repositories.backtests import count_backtest_jobs_by_status
from strategy_studio.persistence.repositories.platform import (
    list_platform_heartbeats,
    upsert_platform_heartbeat,
)
from strategy_studio.domains.symbols.service import default_symbol_pool_key
from strategy_studio.modules import get_active_module_graph, is_module_enabled, is_worker_queue_enabled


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
_STATUS_SEGMENT_CACHE = TTLCache(default_ttl_seconds=20.0)


def _tcp_available(host: str, port: int, timeout_seconds: float = 0.05) -> bool:
    probe_host = "127.0.0.1" if host in {"0.0.0.0", "::", "localhost", ""} else host
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        # 维护页首屏不应因离线端口固定等待 0.5s；服务真实运行时 connect_ex 会立即返回。
        sock.settimeout(timeout_seconds)
        return sock.connect_ex((probe_host, port)) == 0



def _get_status_segment(
    key: str,
    loader,
    *,
    ttl_seconds: float | None = None,
):
    """缓存平台状态冷路径中的重型子聚合，避免总缓存过期后整条链路同时重算。"""

    graph = get_active_module_graph()
    scoped_key = f"{key}:{graph.profile}:{graph.resolved_modules}:{graph.enabled_worker_queues}"
    return _STATUS_SEGMENT_CACHE.cached(scoped_key, loader, ttl_seconds=ttl_seconds)



def _frontend_cache_hit_from_headers(headers: object) -> bool | None:
    """从常见 CDN / Next 响应头识别缓存命中；本地 dev 无该头时返回 None。"""

    def _header(name: str) -> str:
        getter = getattr(headers, "get", None)
        if callable(getter):
            return str(getter(name) or "")
        return ""

    candidates = [
        _header("x-cache"),
        _header("cf-cache-status"),
        _header("x-vercel-cache"),
        _header("x-nextjs-cache"),
    ]
    joined = " ".join(value.upper() for value in candidates if value)
    if not joined:
        return None
    if "HIT" in joined:
        return True
    if any(token in joined for token in ("MISS", "BYPASS", "STALE", "DYNAMIC")):
        return False
    return None



def _frontend_runtime_from_probe(sample: dict[str, object], window_seconds: int = FRONTEND_PROBE_WINDOW_SECONDS) -> dict[str, object]:
    """把单次前端 HTTP 探测合并为滑动窗口指标。"""

    now_ts = time.time()
    _FRONTEND_PROBE_HISTORY.append(sample)
    while _FRONTEND_PROBE_HISTORY and now_ts - float(_FRONTEND_PROBE_HISTORY[0].get("at", now_ts)) > window_seconds:
        _FRONTEND_PROBE_HISTORY.popleft()
    window = list(_FRONTEND_PROBE_HISTORY)
    probe_count = len(window)
    error_count = sum(1 for item in window if not bool(item.get("ok")))
    cache_samples = [item.get("cache_hit") for item in window if item.get("cache_hit") is not None]
    cache_hits = sum(1 for item in cache_samples if item is True)
    # 窗口内所有成功探测的延时，排序后按位次取 P95，与 API 卡一致；
    # 设计稿 ui/运行维护.png 前端卡 "响应时间 186 ms" 是稳定均值，
    # 用 60s 窗口平均更平滑，避免单次抖动让数字跳。
    elapsed_samples = [
        float(item.get("response_time_ms"))
        for item in window
        if isinstance(item.get("response_time_ms"), (int, float))
    ]
    avg_response_time = (
        round(sum(elapsed_samples) / len(elapsed_samples), 1) if elapsed_samples else None
    )
    p95_index = max(0, len(elapsed_samples) - 1)
    if len(elapsed_samples) >= 2:
        sorted_elapsed = sorted(elapsed_samples)
        p95_index = max(0, min(len(sorted_elapsed) - 1, int(round(0.95 * (len(sorted_elapsed) - 1)))))
        p95_response_time = round(sorted_elapsed[p95_index], 1)
    else:
        p95_response_time = avg_response_time
    latest_elapsed = sample.get("response_time_ms")
    return {
        "response_time_ms": latest_elapsed if isinstance(latest_elapsed, (int, float)) else None,
        "avg_response_time_ms": avg_response_time,
        "p95_response_time_ms": p95_response_time,
        "error_rate_pct": round((error_count / probe_count) * 100, 2) if probe_count else 0.0,
        "availability_pct": round(((probe_count - error_count) / probe_count) * 100, 2) if probe_count else 0.0,
        "cdn_hit_rate_pct": round((cache_hits / len(cache_samples)) * 100, 1) if cache_samples else None,
        "status_code": sample.get("status_code"),
        "probe_count": probe_count,
        "recent_error_count": error_count,
        "window_seconds": window_seconds,
        "cache_sample_count": len(cache_samples),
        "last_probe_at": datetime.fromtimestamp(float(sample.get("at", now_ts)), UTC).isoformat(sep=" "),
    }



def _http_probe_runtime(base_url: str, timeout_seconds: float = 0.35) -> dict[str, object]:
    """用轻量 HTTP 探测补齐前端运行态，并输出 60 秒滑动窗口质量指标。"""

    started_at = time.perf_counter()
    sampled_at = time.time()
    try:
        request = Request(base_url, method="HEAD")
        with urlopen(request, timeout=timeout_seconds) as response:
            status_code = int(getattr(response, "status", 0) or 0)
            cache_hit = _frontend_cache_hit_from_headers(getattr(response, "headers", None))
        elapsed_ms = round((time.perf_counter() - started_at) * 1000, 1)
        is_available = status_code < 500
        return _frontend_runtime_from_probe({
            "at": sampled_at,
            "ok": is_available,
            "response_time_ms": elapsed_ms,
            "status_code": status_code,
            "cache_hit": cache_hit,
        })
    except HTTPError as exc:
        status_code = int(getattr(exc, "code", 0) or 0)
        elapsed_ms = round((time.perf_counter() - started_at) * 1000, 1)
        return _frontend_runtime_from_probe({
            "at": sampled_at,
            "ok": status_code < 500,
            "response_time_ms": elapsed_ms,
            "status_code": status_code,
            "cache_hit": _frontend_cache_hit_from_headers(getattr(exc, "headers", None)),
        })
    except (OSError, URLError, TimeoutError):
        return _frontend_runtime_from_probe({
            "at": sampled_at,
            "ok": False,
            "response_time_ms": None,
            "status_code": None,
            "cache_hit": None,
        })



def _database_status() -> dict[str, object]:
    # 延迟导入 health 模块避免循环；runtime 与 health 互相依赖。
    from strategy_studio.domains.platform_ops.health import (
        fetch_database_diagnostics as _health_fetch_database_diagnostics,
    )
    diagnostics = _health_fetch_database_diagnostics()
    if isinstance(diagnostics, dict) and diagnostics.get("status") == "ok":
        diagnostics["size"] = _database_size_payload()
    return diagnostics



def _normalize_proxy_candidate(raw_proxy: str) -> str:
    """把系统代理文本归一化成可直接复制给 --proxy 的地址。"""
    normalized = raw_proxy.strip()
    if not normalized:
        return ""
    if ";" in normalized or "=" in normalized:
        segments = [segment.strip() for segment in normalized.split(";") if segment.strip()]
        proxy_pairs: dict[str, str] = {}
        for segment in segments:
            if "=" not in segment:
                continue
            scheme, value = segment.split("=", 1)
            proxy_pairs[scheme.strip().lower()] = value.strip()
        normalized = proxy_pairs.get("https") or proxy_pairs.get("http") or next(iter(proxy_pairs.values()), "")
    if normalized and "://" not in normalized:
        normalized = f"http://{normalized}"
    return normalized



def _detect_windows_system_proxy() -> dict[str, object]:
    """读取 Windows Internet Settings 中的代理候选，供体检命令给出显式提示。"""
    payload = {
        "proxy_candidate": "",
        "proxy_enabled": False,
        "proxy_source": "none",
    }
    if os.name != "nt":
        return payload
    try:
        import winreg
    except ImportError:
        return payload

    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Internet Settings",
        ) as key:
            proxy_enabled, _ = winreg.QueryValueEx(key, "ProxyEnable")
            proxy_server, _ = winreg.QueryValueEx(key, "ProxyServer")
    except OSError:
        return payload

    proxy_candidate = _normalize_proxy_candidate(str(proxy_server or ""))
    if not proxy_candidate:
        return payload
    return {
        "proxy_candidate": proxy_candidate,
        "proxy_enabled": bool(proxy_enabled),
        "proxy_source": "windows_internet_settings",
    }



def _build_yahoo_runtime_payload() -> dict[str, object]:
    if not is_module_enabled("market_data"):
        return {"enabled": False, "status": "disabled_by_profile"}

    from strategy_studio.domains.market_data.runtime_config import load_market_data_runtime_config

    proxy_resolution = resolve_yahoo_proxy(apply_default_env=False)
    runtime_config = load_market_data_runtime_config()
    system_proxy = _detect_windows_system_proxy()
    proxy_configured = bool(proxy_resolution.proxy)
    system_proxy_candidate = str(system_proxy.get("proxy_candidate") or "")
    system_proxy_enabled = bool(system_proxy.get("proxy_enabled"))
    # 设计稿 Yahoo 抓取面板在代理缺失时需要在 status tooltip 给出明确告警；
    # 这里把"未配置代理 / 系统代理候选未启用"两种场景拼成结构化 warning_message，
    # 前端 tooltip 直接展示，避免运维再翻日志。
    if not proxy_configured:
        if system_proxy_candidate and not system_proxy_enabled:
            warning_message = (
                f"未设置 YAML proxy，且 Windows 系统代理 {system_proxy_candidate} 当前未启用；"
                "Yahoo 抓取会被目标站点限流。"
            )
        elif system_proxy_candidate:
            warning_message = (
                f"未设置 YAML proxy，可考虑复用 Windows 系统代理 {system_proxy_candidate}。"
            )
        else:
            warning_message = (
                "未设置 YAML proxy，Yahoo 抓取将使用默认本地代理；跨网络场景请确认代理可用。"
            )
    else:
        warning_message = ""
    return {
        "status": "ok",
        "proxy_configured": proxy_configured,
        "proxy_source": proxy_resolution.source,
        "proxy_config_key": "proxy",
        "system_proxy_candidate": system_proxy_candidate,
        "system_proxy_enabled": system_proxy_enabled,
        "system_proxy_source": str(system_proxy.get("proxy_source") or "none"),
        "warning_message": warning_message,
        "default_symbol_set": default_symbol_pool_key(),
        "workflow_intervals": list(runtime_config.download_intervals),
        "runtime": _yahoo_sync_runtime_stats(),
    }



def _extract_job_target_label(job: DataIngestionJob) -> str:
    """从任务载荷中抽取维护页可读的同步目标。"""

    target_scope = dict(job.target_scope_json or {})
    summary_json = dict(job.summary_json or {})
    for key in ("symbol_set", "target_symbol_set", "requested_symbol_set"):
        value = target_scope.get(key) or summary_json.get(key)
        if value:
            return str(value)
    for key in ("symbol", "target_symbol", "requested_symbol"):
        value = target_scope.get(key) or summary_json.get(key)
        if value:
            return str(value)
    return default_symbol_pool_key()



def _yahoo_sync_runtime_stats() -> dict[str, object]:
    """聚合 Yahoo 同步首屏指标，避免前端从计划列表里反推。"""

    now = datetime.now(UTC)
    today = now.date()
    default_payload: dict[str, object] = {
        "latest_sync_at": "",
        "latest_sync_age_seconds": None,
        "today_processed_symbols": 0,
        "success_rate_pct": None,
        "current_sync_target": default_symbol_pool_key(),
        "recent_job_count": 0,
        "recent_failed_jobs": 0,
    }
    try:
        with open_session() as session:
            rows = session.execute(
                select(DataIngestionJob, DataProvider.provider_key)
                .outerjoin(DataProvider, DataProvider.id == DataIngestionJob.provider_id)
                .order_by(DataIngestionJob.requested_at.desc(), DataIngestionJob.id.desc())
                .limit(120)
            ).all()
    except Exception:
        logger.warning("队列详情查询失败，返回默认空载荷", exc_info=True)
        return default_payload

    yahoo_jobs: list[DataIngestionJob] = []
    for job, provider_key in rows:
        target_scope = dict(job.target_scope_json or {})
        summary_json = dict(job.summary_json or {})
        provider_candidate = str(provider_key or target_scope.get("provider") or summary_json.get("provider") or "")
        if provider_candidate in {"", "yahoo"} or str(job.job_type).startswith("yahoo"):
            yahoo_jobs.append(job)

    if not yahoo_jobs:
        return default_payload

    latest_job = next(
        (job for job in yahoo_jobs if job.completed_at or job.started_at or job.requested_at),
        yahoo_jobs[0],
    )
    latest_at = latest_job.completed_at or latest_job.started_at or latest_job.requested_at
    finished_jobs = [job for job in yahoo_jobs if job.status in TERMINAL_SUCCESS_STATUSES | TERMINAL_FAILURE_STATUSES]
    success_jobs = [job for job in finished_jobs if job.status in TERMINAL_SUCCESS_STATUSES and int(job.error_count or 0) == 0]
    today_processed = sum(
        max(int(job.targets_completed or 0), int(dict(job.summary_json or {}).get("symbols_count") or 0))
        for job in yahoo_jobs
        if job.completed_at is not None and job.completed_at.date() == today and job.status in TERMINAL_SUCCESS_STATUSES
    )
    active_job = next((job for job in yahoo_jobs if job.status in RUNNING_JOB_STATUSES), None)
    target_job = active_job or latest_job
    return {
        "latest_sync_at": latest_at.isoformat(sep=" ") if latest_at else "",
        "latest_sync_age_seconds": max(0, int((now - latest_at).total_seconds())) if latest_at else None,
        "today_processed_symbols": today_processed,
        "success_rate_pct": round(len(success_jobs) * 100.0 / len(finished_jobs), 2) if finished_jobs else None,
        "current_sync_target": _extract_job_target_label(target_job),
        "recent_job_count": len(yahoo_jobs),
        "recent_failed_jobs": len([job for job in yahoo_jobs if job.status in TERMINAL_FAILURE_STATUSES or int(job.error_count or 0) > 0]),
    }



def _market_data_runtime_status(yahoo_payload: dict[str, object] | None = None) -> dict[str, object]:
    """汇总当前唯一维护的数据链路运行前提。"""
    return {"yahoo": yahoo_payload if yahoo_payload is not None else _build_yahoo_runtime_payload()}



def _database_size_payload() -> dict[str, object]:
    """为数据库卡片补齐"数据大小"指标。

    通过 pg_database_size 取当前数据库字节数（包含表、索引、TOAST）。
    失败时返回 size_bytes=0，size_mb=None，让前端按"—"展示而非抛错。
    """
    size_bytes = 0
    try:
        with open_session() as session:
            raw = session.execute(text("SELECT pg_database_size(current_database())")).scalar()
            if raw is not None:
                size_bytes = int(raw)
    except Exception:
        size_bytes = 0
    size_mb = round(size_bytes / 1024 / 1024, 2) if size_bytes > 0 else None
    size_human = _format_bytes_human(size_bytes)
    return {
        "size_bytes": size_bytes,
        "size_mb": size_mb,
        "size_human": size_human,
    }



def _format_bytes_human(size_bytes: int) -> str:
    if size_bytes <= 0:
        return "—"
    if size_bytes >= 1024 ** 3:
        return f"{size_bytes / 1024 ** 3:.2f} GB"
    if size_bytes >= 1024 ** 2:
        return f"{size_bytes / 1024 ** 2:.2f} MB"
    if size_bytes >= 1024:
        return f"{size_bytes / 1024:.2f} KB"
    return f"{size_bytes} B"



def _market_data_latest_sample_stats() -> dict[str, object]:
    """为"行情接入"卡片补充最近一次同步样本的"价/量"信息。

    设计稿卡片右侧展示 `$50.92 / 30` 这种"<价格> / <数量>"组合，对应
    "最新一次 Yahoo 同步里某一根 bar 的收盘价 / 同步标的数"。
    这里聚合：
    - latest_close_price: 最近一根 bar 的 close
    - latest_bar_count: 最近 24h 写入的 bar 总数
    - latest_symbol_count: 最近 24h 写入的 distinct symbol 数
    - latest_bar_at: 最近一根 bar 的时间戳
    - price_currency: 货币单位（默认 USD）

    数据不可用时所有数值字段返回 None，UI 显示 "—"。
    """
    latest_close_price: float | None = None
    latest_bar_at: str | None = None
    latest_bar_count = 0
    latest_symbol_count = 0
    try:
        with open_session() as session:
            row = session.execute(
                text(
                    "SELECT close, ts FROM market_data_bars "
                    "ORDER BY ts DESC LIMIT 1"
                )
            ).first()
            if row is not None:
                if row[0] is not None:
                    latest_close_price = float(row[0])
                if row[1] is not None:
                    latest_bar_at = str(row[1])
            window_start = datetime.now(UTC) - timedelta(hours=24)
            latest_bar_count = int(
                session.execute(
                    text("SELECT COUNT(*) FROM market_data_bars WHERE ts >= :start"),
                    {"start": window_start},
                ).scalar()
                or 0
            )
            latest_symbol_count = int(
                session.execute(
                    text(
                        "SELECT COUNT(DISTINCT symbol) FROM market_data_bars "
                        "WHERE ts >= :start"
                    ),
                    {"start": window_start},
                ).scalar()
                or 0
            )
    except Exception:
        logger.debug("行情样本统计查询失败", exc_info=True)
    return {
        "latest_close_price": latest_close_price,
        "latest_bar_at": latest_bar_at,
        "latest_bar_count": latest_bar_count,
        "latest_symbol_count": latest_symbol_count,
        "price_currency": "USD",
    }



def _cache_runtime_stats(
    frontend_runtime: dict[str, object] | None = None,
    database_status: dict[str, object] | None = None,
) -> dict[str, object]:
    """聚合运维页"缓存"卡片所需指标。

    当前平台没有独立的 Redis/Memcached 缓存层；这里把"前端 CDN 缓存"和
    "数据库连接池"两类高频读路径视作缓存层，组合出命中率 / 样本数 / 容量：
    - 命中率：来自 _frontend_runtime_from_probe 的 cdn_hit_rate_pct；
    - 样本数：来自前端探测的 cache_sample_count；
    - 数据：dbPool 占用 = active / max_connections，作为"当前缓存容量"代理；
    - 状态：命中率 ≥ 50% 或样本数 < 5（无数据）记为"待观察"，其余"健康"。

    这个口径会随平台引入真实缓存层后平滑升级，不必改前端卡片结构。
    """
    if frontend_runtime is None:
        settings = load_platform_settings()
        frontend_base_url = f"http://{settings.frontend_host}:{settings.frontend_port}"
        frontend_runtime = _http_probe_runtime(frontend_base_url) or {}
    else:
        frontend_runtime = frontend_runtime or {}
    cache_hit_rate = frontend_runtime.get("cdn_hit_rate_pct")
    sample_count = frontend_runtime.get("cache_sample_count") or 0
    window_seconds = frontend_runtime.get("window_seconds") or FRONTEND_PROBE_WINDOW_SECONDS
    db_active = None
    db_max = None
    if isinstance(database_status, dict):
        db_active = database_status.get("active_connections")
        db_max = database_status.get("server_max_connections")
    if db_active is None or db_max is None:
        try:
            with open_session() as session:
                db_active = session.execute(text("SELECT count(*) FROM pg_stat_activity")).scalar() or 0
                db_max = session.execute(text("SHOW max_connections")).scalar() or ""
        except Exception:
            # 数据库不可达时不暴露容量数据，命中率/样本数仍能展示
            logger.debug("缓存运行时统计数据库查询失败", exc_info=True)
            db_active = None
            db_max = None
    capacity_pct = (
        round(db_active / float(db_max) * 100, 1)
        if isinstance(db_active, int) and db_max and str(db_max).isdigit() and int(db_max) > 0
        else None
    )
    if cache_hit_rate is None or sample_count < 5:
        health = "warning"
        health_label = "待观察"
    elif cache_hit_rate >= 50.0:
        health = "ok"
        health_label = "健康"
    else:
        health = "warning"
        health_label = "命中率偏低"
    return {
        "cache_layer": "frontend_cdn + db_pool",
        "hit_rate_pct": cache_hit_rate,
        "sample_count": sample_count,
        "window_seconds": window_seconds,
        "capacity_pct": capacity_pct,
        "active_connections": db_active if isinstance(db_active, int) else None,
        "max_connections": int(db_max) if db_max and str(db_max).isdigit() else None,
        "health": health,
        "health_label": health_label,
    }



def _service_monitor_stats(heartbeats: list[dict[str, object]]) -> dict[str, object]:
    """为"服务监控"卡片补充实时指标。

    与 fetch_platform_processes 相比，这里在 status 接口层面聚合：
    - process_count: 心跳 / 进程 总数
    - online_count: 最近 60s 内有心跳且 status=ok 的服务数
    - max_concurrent_jobs: worker 报告的最大并发数（用于容量）
    - aggregated_cpu_pct / aggregated_memory_mb: 本机进程 CPU/内存汇总（可选）
    - threads_total: 本机进程线程数（可选）

    本机进程指标走 psutil；psutil 不可用时回退到心跳统计，行为同 fetch_platform_processes。
    """
    online_count = 0
    max_concurrent_jobs: int | None = None
    for item in heartbeats:
        age = item.get("age_seconds")
        status_value = str(item.get("status") or "")
        if status_value in {"ok", "running", "active", "ready"} and isinstance(age, (int, float)) and age <= 60:
            online_count += 1
        details = item.get("details") or {}
        if str(item.get("service_name") or "") == "worker":
            value = details.get("max_concurrent_jobs")
            if isinstance(value, (int, float)):
                max_concurrent_jobs = int(value)
    aggregated_cpu_pct: float | None = None
    aggregated_memory_mb: float | None = None
    threads_total: int | None = None
    try:
        import psutil  # type: ignore[import-not-found]  # 平台未安装时跳过
        cpu = psutil.cpu_percent(interval=None)
        mem = psutil.virtual_memory()
        aggregated_cpu_pct = float(cpu)
        aggregated_memory_mb = round(mem.used / 1024 / 1024, 1)
        threads_total = sum(proc.num_threads() for proc in psutil.process_iter(["num_threads"]))
    except Exception:
        pass
    return {
        "process_count": len(heartbeats),
        "online_count": online_count,
        "max_concurrent_jobs": max_concurrent_jobs,
        "aggregated_cpu_pct": aggregated_cpu_pct,
        "aggregated_memory_mb": aggregated_memory_mb,
        "threads_total": threads_total,
    }



def _monitoring_alerts_stats() -> dict[str, object]:
    """为"监控告警"面板补充告警级别/计数聚合。

    与 _notifications_runtime_stats（粗粒度日志尾部扫描）相比，这里更细：
    - error_1h / warn_1h: 最近 1 小时 ERROR / WARN 行数
    - error_24h / warn_24h: 最近 24 小时 ERROR / WARN 行数
    - top_error_patterns: ERROR 行的高频特征（前 16 字符小写化后聚合）
    - severity_breakdown: critical=ERROR, warning=WARN, info=INFO 三档计数
    - last_critical_at: 最近一次 ERROR 的时间戳
    """
    snapshot = _recent_log_alert_snapshot()
    return {
        "severity_breakdown": dict(snapshot.get("severity_breakdown") or {}),
        "error_24h": int(snapshot.get("error_24h") or 0),
        "warn_24h": int(snapshot.get("warn_24h") or 0),
        "error_1h": int(snapshot.get("error_1h") or 0),
        "warn_1h": int(snapshot.get("warn_1h") or 0),
        "top_error_patterns": list(snapshot.get("top_error_patterns") or []),
        "last_critical_at": snapshot.get("last_critical_at"),
    }



def _market_health_summary(yahoo_payload: dict[str, object] | None = None) -> dict[str, object]:
    """为"行情健康"面板补充聚合指标。

    - symbol_coverage: 行情表中已落盘的 distinct symbol 数
    - bar_coverage: 行情表中总 bar 数
    - interval_distribution: 行情数据按 interval 分布
    - sync_success_rate_pct: _build_yahoo_runtime_payload.success_rate_pct 透传
    - sync_throughput_per_hour: 行情 ingestion job 最近 24h 完成数 / 24
    - latest_sync_at / latest_sync_age_seconds: 最近一次 Yahoo 同步时间
    - health_label / health_score: 0-100 健康度分数（基于成功率和新鲜度）
    """
    symbol_coverage = 0
    bar_coverage = 0
    interval_distribution: dict[str, int] = {}
    try:
        with open_session() as session:
            symbol_coverage = session.execute(text("SELECT COUNT(DISTINCT symbol) FROM market_data_bars")).scalar() or 0
            bar_coverage = session.execute(text("SELECT COUNT(*) FROM market_data_bars")).scalar() or 0
            rows = session.execute(text("SELECT interval, COUNT(*) FROM market_data_bars GROUP BY interval")).all()
            interval_distribution = {str(row[0]): int(row[1]) for row in rows}
    except Exception:
        pass
    sync_success_rate_pct: float | None = None
    sync_throughput_per_hour = 0
    latest_sync_at: str | None = None
    latest_sync_age_seconds: int | None = None
    try:
        if yahoo_payload is None:
            yahoo_payload = _build_yahoo_runtime_payload()
        sync_success_rate_pct = yahoo_payload.get("success_rate_pct")
        latest_sync_at = yahoo_payload.get("latest_sync_at")
        latest_sync_age_seconds = yahoo_payload.get("latest_sync_age_seconds")
    except Exception:
        pass
    now = datetime.now(UTC)
    try:
        with open_session() as session:
            from sqlalchemy import select as _select
            window_start = now - timedelta(hours=24)
            completed = session.execute(
                _select(DataIngestionJob).where(
                    DataIngestionJob.requested_at >= window_start,
                    DataIngestionJob.status.in_(["completed", "succeeded"]),
                )
            ).scalars().all()
            sync_throughput_per_hour = round(len(completed) / 24, 1)
    except Exception:
        sync_throughput_per_hour = 0
    # 健康度：成功率权重 60% + 新鲜度权重 40%
    score = 0.0
    if sync_success_rate_pct is not None:
        score += sync_success_rate_pct * 0.6
    if latest_sync_age_seconds is not None and latest_sync_age_seconds >= 0:
        # 新鲜度：1 小时以内 100，每多 6h 衰减 25
        freshness = max(0.0, 100.0 - max(0, latest_sync_age_seconds - 3600) / 21600 * 25.0)
        score += freshness * 0.4
    health_score = round(score, 1)
    if health_score >= 80:
        health_label = "健康"
    elif health_score >= 50:
        health_label = "待观察"
    elif health_score > 0:
        health_label = "异常"
    else:
        health_label = "无数据"
    return {
        "symbol_coverage": symbol_coverage,
        "bar_coverage": bar_coverage,
        "interval_distribution": interval_distribution,
        "sync_success_rate_pct": sync_success_rate_pct,
        "sync_throughput_per_hour": sync_throughput_per_hour,
        "latest_sync_at": latest_sync_at,
        "latest_sync_age_seconds": latest_sync_age_seconds,
        "health_score": health_score,
        "health_label": health_label,
    }



def _feature_flags_stats() -> dict[str, object]:
    """为"Feature Flags"卡片补充开关/特性统计。

    当前没有独立 feature_flags 表，这里把"平台已经实现的特性"作为静态
    flag 列表暴露给前端，并按 YAML / 状态字段判断 enabled 状态：
    - 进程控制：features.process_control
    - 邮件上报：features.email_alerts（默认 False）
    - 行情代理：_build_yahoo_runtime_payload.proxy_configured
    - 实验性回测：features.experimental_backtest（默认 False）
    - 数据完整报告：API 已有 /api/platform/status 即可，固定 True

    后续接入 feature_flags 表后，这段会改为查表，前端卡片结构无需变化。
    """
    features = get_runtime_config().features
    flags: list[dict[str, object]] = [
        {
            "key": "process_control",
            "label": "进程控制",
            "enabled": features.process_control,
            "description": "允许通过 API 重启/停止平台进程",
        },
        {
            "key": "email_alerts",
            "label": "邮件告警",
            "enabled": features.email_alerts,
            "description": "把 ERROR/WARN 通过 SMTP 推送给收件人",
        },
        {
            "key": "experimental_backtest",
            "label": "实验性回测",
            "enabled": features.experimental_backtest,
            "description": "启用未稳定的回测模板/参数寻优",
        },
        {
            "key": "integrity_report",
            "label": "数据完整报告",
            "enabled": True,
            "description": "聚合 status/processes/queue-timeseries 一键下载",
        },
    ]
    enabled_count = sum(1 for flag in flags if flag["enabled"])
    return {
        "total": len(flags),
        "enabled": enabled_count,
        "disabled": len(flags) - enabled_count,
        "flags": flags,
    }



def _notifications_runtime_stats() -> dict[str, object]:
    """为"通知与上报"卡片补充告警/上报指标。

    当前平台没有独立的事件总线/通知中心，告警全部通过日志 + 数据完整报告体现。
    这里聚合日志目录中"最近 24 小时 ERROR / WARN 行数"作为告警量：
    - error_count / warn_count：按级别统计的告警数；
    - source_files：日志源文件数；
    - channels：当前支持的告警渠道（这里固定返回"log"+"report"两项，避免误导）；
    - last_error_at / last_error_age_seconds：最近一次 ERROR 的时间戳和新鲜度。
    """
    now = datetime.now(UTC)
    snapshot = _recent_log_alert_snapshot()
    last_error_at = snapshot.get("last_error_at")
    last_error_ts = None
    if isinstance(last_error_at, str) and last_error_at:
        try:
            parsed = datetime.fromisoformat(last_error_at.replace("T", " "))
            last_error_ts = parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)
        except ValueError:
            last_error_ts = None
    return {
        "error_count": int(snapshot.get("error_count") or 0),
        "warn_count": int(snapshot.get("warn_count") or 0),
        "source_files": list(snapshot.get("source_files") or []),
        "channels": ["log", "report"],
        "last_error_at": last_error_ts.isoformat(sep=" ") if last_error_ts else None,
        "last_error_age_seconds": int((now - last_error_ts).total_seconds()) if last_error_ts else None,
    }


def _build_recent_log_alert_snapshot() -> dict[str, object]:
    """单次扫描日志尾部，生成 status 面板和通知卡共享的告警聚合。"""

    from collections import Counter

    now = datetime.now(UTC)
    severity_breakdown = {"critical": 0, "warning": 0, "info": 0}
    error_count = 0
    warn_count = 0
    error_1h = 0
    error_24h = 0
    warn_1h = 0
    warn_24h = 0
    source_files: list[str] = []
    pattern_counter: Counter[str] = Counter()
    last_error_ts: datetime | None = None
    last_critical_ts: datetime | None = None
    ts_pattern = re.compile(r"(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2})")

    if LOG_DIR.exists():
        for path in LOG_DIR.glob("*.log"):
            if not path.is_file():
                continue
            source_files.append(path.name)
            try:
                with path.open("rb") as fp:
                    fp.seek(0, os.SEEK_END)
                    size = fp.tell()
                    fp.seek(max(0, size - 32768))
                    tail = fp.read().decode("utf-8", errors="replace")
            except OSError:
                continue
            for line in tail.splitlines():
                upper = line.upper()
                is_error = "ERROR" in upper
                is_warn = "WARN" in upper and not is_error
                is_info = "INFO" in upper and not is_error and not is_warn
                parsed_ts: datetime | None = None

                if is_error:
                    error_count += 1
                    severity_breakdown["critical"] += 1
                    pattern_counter[line[:32].lower().strip()] += 1
                elif is_warn:
                    warn_count += 1
                    severity_breakdown["warning"] += 1
                elif is_info:
                    severity_breakdown["info"] += 1

                if is_error or is_warn:
                    match = ts_pattern.search(line)
                    if match:
                        try:
                            parsed_ts = datetime.fromisoformat(match.group(1).replace("T", " "))
                            if parsed_ts.tzinfo is None:
                                parsed_ts = parsed_ts.replace(tzinfo=UTC)
                        except ValueError:
                            parsed_ts = None
                    if parsed_ts is not None:
                        delta = now - parsed_ts
                        if delta.total_seconds() < 3600:
                            if is_error:
                                error_1h += 1
                            else:
                                warn_1h += 1
                        if delta.total_seconds() < 86400:
                            if is_error:
                                error_24h += 1
                            else:
                                warn_24h += 1
                        if is_error and (last_error_ts is None or parsed_ts > last_error_ts):
                            last_error_ts = parsed_ts
                        if is_error and (last_critical_ts is None or parsed_ts > last_critical_ts):
                            last_critical_ts = parsed_ts
                    else:
                        if is_error:
                            error_24h += 1
                        else:
                            warn_24h += 1

    return {
        "severity_breakdown": severity_breakdown,
        "error_count": error_count,
        "warn_count": warn_count,
        "error_24h": error_24h,
        "warn_24h": warn_24h,
        "error_1h": error_1h,
        "warn_1h": warn_1h,
        "top_error_patterns": [
            {"pattern": pattern, "count": count}
            for pattern, count in pattern_counter.most_common(5)
        ],
        "source_files": source_files,
        "last_error_at": last_error_ts.isoformat(sep=" ") if last_error_ts else None,
        "last_critical_at": last_critical_ts.isoformat(sep=" ") if last_critical_ts else None,
    }


def _recent_log_alert_snapshot() -> dict[str, object]:
    return _get_status_segment(
        "log_alert_snapshot",
        _build_recent_log_alert_snapshot,
        ttl_seconds=15.0,
    )



def _heartbeat_payload() -> list[dict[str, object]]:
    now = datetime.now(UTC)
    try:
        with open_session() as session:
            rows = list_platform_heartbeats(session)
            return [
                {
                    "service_name": row.service_name,
                    "status": row.status,
                    "pid": row.pid,
                    "started_at": row.started_at.isoformat(sep=" "),
                    "last_seen_at": row.last_seen_at.isoformat(sep=" "),
                    "age_seconds": max(0, int((now - row.last_seen_at).total_seconds())),
                    "details": row.details_json,
                }
                for row in rows
            ]
    except Exception:
        logger.warning("进程心跳数据查询失败，返回空列表", exc_info=True)
        return []



def _queue_stats() -> dict[str, int]:
    try:
        with open_session() as session:
            stats = count_backtest_jobs_by_status(session) if is_worker_queue_enabled("backtest") else {}
            ingestion_rows = session.execute(select(DataIngestionJob.status)).scalars().all() if is_worker_queue_enabled("market_data") else []
    except Exception:
        stats = {}
        ingestion_rows = []
    for status in ingestion_rows:
        normalized_status = str(status or "")
        if normalized_status in {"pending"}:
            normalized_status = "queued"
        elif normalized_status in {"completed"}:
            normalized_status = "succeeded"
        elif normalized_status in {"error"}:
            normalized_status = "failed"
        if not normalized_status:
            continue
        stats[normalized_status] = int(stats.get(normalized_status, 0)) + 1
    for status in ("queued", "running", "cancel_requested", "cancelled", "succeeded", "failed"):
        stats.setdefault(status, 0)
    return stats



def _queue_runtime_stats() -> dict[str, object]:
    """聚合真实队列运行指标，供维护页首屏卡片展示。

    吞吐和等待耗时使用近一小时窗口；“今日完成 / 今日失败”按服务本地自然日
    统计所有回测任务和行情导入任务的终态记录，避免前端用调度计划样本替代真实队列。
    """

    now = datetime.now(UTC)
    window_start = now - timedelta(hours=1)
    local_today_start = datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
    today_start_utc = local_today_start.astimezone(UTC)
    try:
        with open_session() as session:
            backtests = session.execute(
                select(BacktestJob.submitted_at, BacktestJob.started_at, BacktestJob.completed_at)
                .where(BacktestJob.submitted_at >= window_start)
            ).all() if is_worker_queue_enabled("backtest") else []
            ingestion_jobs = session.execute(
                select(DataIngestionJob.requested_at, DataIngestionJob.started_at, DataIngestionJob.completed_at)
                .where(DataIngestionJob.requested_at >= window_start)
            ).all() if is_worker_queue_enabled("market_data") else []
            today_backtests = session.execute(
                select(BacktestJob.status, BacktestJob.completed_at)
                .where(BacktestJob.completed_at >= today_start_utc)
            ).all() if is_worker_queue_enabled("backtest") else []
            today_ingestion_jobs = session.execute(
                select(DataIngestionJob.status, DataIngestionJob.completed_at)
                .where(DataIngestionJob.completed_at >= today_start_utc)
            ).all() if is_worker_queue_enabled("market_data") else []
    except Exception:
        return {
            "throughput_per_minute": None,
            "avg_wait_seconds": None,
            "latency_seconds": None,
            "window_minutes": 60,
            "completed_today": 0,
            "failed_today": 0,
            "today_start_at": today_start_utc.isoformat(sep=" "),
        }

    completed_count = 0
    wait_seconds: list[float] = []
    latency_seconds: list[float] = []
    for submitted_at, started_at, completed_at in [*backtests, *ingestion_jobs]:
        if completed_at is not None:
            completed_count += 1
        if submitted_at is not None and started_at is not None:
            wait_seconds.append(max(0.0, (started_at - submitted_at).total_seconds()))
        # 真正"执行延迟"应该是任务从启动到完成的耗时（started → completed），
        # 之前 _queue_runtime_stats() 把它和 wait 混成同一个值，前端 footer 的
        # "延迟 Xs" 展示的是排队耗时而不是执行耗时；这里拆成两个独立字段。
        if started_at is not None and completed_at is not None:
            latency_seconds.append(max(0.0, (completed_at - started_at).total_seconds()))
    completed_today = 0
    failed_today = 0
    for status, completed_at in [*today_backtests, *today_ingestion_jobs]:
        if completed_at is None:
            continue
        normalized_status = str(status or "")
        if normalized_status in TERMINAL_SUCCESS_STATUSES:
            completed_today += 1
        elif normalized_status in TERMINAL_FAILURE_STATUSES:
            failed_today += 1
    avg_wait = round(sum(wait_seconds) / len(wait_seconds), 1) if wait_seconds else None
    avg_latency = round(sum(latency_seconds) / len(latency_seconds), 1) if latency_seconds else None
    return {
        "throughput_per_minute": round(completed_count / 60.0, 2),
        "avg_wait_seconds": avg_wait,
        "latency_seconds": avg_latency,
        "wait_seconds": avg_wait,
        "window_minutes": 60,
        "completed_today": completed_today,
        "failed_today": failed_today,
        "today_start_at": today_start_utc.isoformat(sep=" "),
    }



def _format_job_datetime(value: datetime | None) -> str:
    return value.isoformat(sep=" ") if value else ""



def _normalize_queue_status(status: str | None) -> str:
    value = str(status or "")
    if value == "pending":
        return "queued"
    if value == "completed":
        return "succeeded"
    if value == "error":
        return "failed"
    return value or "unknown"



def _backtest_target_label(job: BacktestJob) -> str:
    payload = dict(job.request_payload_json or {})
    symbol = str(payload.get("symbol") or payload.get("target_symbol") or "backtest")
    interval = str(payload.get("interval") or "—")
    strategy = str(payload.get("strategy_kind") or payload.get("strategy") or payload.get("mode") or "")
    return " · ".join(part for part in (symbol, interval, strategy) if part)



def _queue_backtest_payload(job: BacktestJob, now: datetime) -> dict[str, object]:
    started_at = job.started_at
    completed_at = job.completed_at
    requested_at = job.submitted_at
    elapsed_seconds = None
    if started_at is not None:
        elapsed_seconds = max(0, int(((completed_at or now) - started_at).total_seconds()))
    return {
        "id": job.id,
        "kind": "backtest",
        "label": f"回测任务 #{job.id}",
        "target": _backtest_target_label(job),
        "status": _normalize_queue_status(job.status),
        "progress_percent": round(float(job.progress_pct or 0.0), 1),
        "requested_at": _format_job_datetime(requested_at),
        "started_at": _format_job_datetime(started_at),
        "completed_at": _format_job_datetime(completed_at),
        "elapsed_seconds": elapsed_seconds,
        "error_message": job.error_message or "",
        "source": "backtests",
    }



def _queue_ingestion_payload(job: DataIngestionJob, provider_key: str | None, now: datetime) -> dict[str, object]:
    started_at = job.started_at
    completed_at = job.completed_at
    requested_at = job.requested_at
    elapsed_seconds = None
    if started_at is not None:
        elapsed_seconds = max(0, int(((completed_at or now) - started_at).total_seconds()))
    progress_percent = 0.0
    if job.status in TERMINAL_SUCCESS_STATUSES:
        progress_percent = 100.0
    elif job.targets_total > 0:
        progress_percent = round(min(100.0, max(0.0, job.targets_completed / job.targets_total * 100)), 1)
    target_scope = dict(job.target_scope_json or {})
    summary_json = dict(job.summary_json or {})
    symbol = str(target_scope.get("symbol") or summary_json.get("requested_symbol") or target_scope.get("symbol_set") or summary_json.get("symbol_set") or "batch")
    interval = str(target_scope.get("interval") or summary_json.get("requested_interval") or "")
    return {
        "id": job.id,
        "kind": "ingestion",
        "label": f"行情导入 #{job.id}",
        "target": " · ".join(part for part in (symbol, interval) if part),
        "status": _normalize_queue_status(job.status),
        "progress_percent": progress_percent,
        "requested_at": _format_job_datetime(requested_at),
        "started_at": _format_job_datetime(started_at),
        "completed_at": _format_job_datetime(completed_at),
        "elapsed_seconds": elapsed_seconds,
        "error_message": job.error_message or "",
        "source": str(provider_key or job.requested_via or "ingestion"),
        "targets_total": job.targets_total,
        "targets_completed": job.targets_completed,
        "rows_inserted": job.rows_inserted,
        "rows_updated": job.rows_updated,
        "error_count": job.error_count,
    }



def fetch_platform_queue_detail(limit: int = 50) -> dict[str, object]:
    """返回运维页统一队列明细，合并回测任务和行情导入任务。

    队列概览卡的计数来自两类后台任务；详情如果只跳到回测列表会遗漏 Yahoo
    导入队列。这里按请求时间合并最近任务，前端可直接展示同一张运维队列表。
    """

    safe_limit = max(1, min(int(limit or 50), 200))
    now = datetime.now(UTC)
    rows: list[dict[str, object]] = []
    try:
        with open_session() as session:
            backtests = session.execute(
                select(BacktestJob)
                .order_by(BacktestJob.submitted_at.desc(), BacktestJob.id.desc())
                .limit(safe_limit)
            ).scalars().all() if is_worker_queue_enabled("backtest") else []
            ingestion_jobs = session.execute(
                select(DataIngestionJob, DataProvider.provider_key)
                .outerjoin(DataProvider, DataProvider.id == DataIngestionJob.provider_id)
                .order_by(DataIngestionJob.requested_at.desc(), DataIngestionJob.id.desc())
                .limit(safe_limit)
            ).all() if is_worker_queue_enabled("market_data") else []
        rows.extend(_queue_backtest_payload(job, now) for job in backtests)
        rows.extend(_queue_ingestion_payload(job, provider_key, now) for job, provider_key in ingestion_jobs)
    except Exception as exc:
        return {
            "summary": _queue_stats(),
            "runtime": _queue_runtime_stats(),
            "items": [],
            "window": {"limit": safe_limit, "returned_count": 0, "generated_at": now.isoformat(sep=" "), "error": str(exc)},
        }

    rows.sort(key=lambda item: str(item.get("requested_at") or ""), reverse=True)
    limited_rows = rows[:safe_limit]
    return {
        "summary": _queue_stats(),
        "runtime": _queue_runtime_stats(),
        "items": limited_rows,
        "window": {
            "limit": safe_limit,
            "returned_count": len(limited_rows),
            "generated_at": now.isoformat(sep=" "),
        },
    }


# 平台状态 TTL 缓存：避免前端 5 秒轮询每次都触发 10+ 个 DB session、
# HTTP 探测和日志文件扫描。缓存命中时直接返回上次结果，减少后端负载。
_STATUS_CACHE_TTL_SECONDS = 30
_status_cache_lock = threading.Lock()
_status_cache_entries: dict[str, tuple[float, dict[str, object]]] = {}


def _get_cached_status(cache_key: str = "overview") -> dict[str, object] | None:
    """返回未过期的缓存状态，过期返回 None。"""
    with _status_cache_lock:
        cached = _status_cache_entries.get(str(cache_key or "overview"))
        if cached is None:
            return None
        cached_at, payload = cached
        if (time.monotonic() - cached_at) < _STATUS_CACHE_TTL_SECONDS:
            return payload
    return None



def _set_cached_status(data: dict[str, object], cache_key: str = "overview") -> None:
    """写入缓存。"""
    with _status_cache_lock:
        _status_cache_entries[str(cache_key or "overview")] = (time.monotonic(), data)



def invalidate_status_cache() -> None:
    """手动失效缓存（写操作后调用）。"""
    with _status_cache_lock:
        _status_cache_entries.clear()
    _STATUS_SEGMENT_CACHE.invalidate()



