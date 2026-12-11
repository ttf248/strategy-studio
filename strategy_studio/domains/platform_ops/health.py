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

# 注：health 与 runtime 互相 import 会触发循环导入。health 用到的
# _tcp_available / _get_cached_status / _set_cached_status / invalidate_status_cache
# 都在 runtime.py 中维护，此处用 lazy import 避免循环。
# 旧 services/platform.py 是单文件，没有循环问题；拆包后用 lazy 解决。
from strategy_studio.core.proxy import resolve_yahoo_proxy
from strategy_studio.persistence.repositories.backtests import count_backtest_jobs_by_status
from strategy_studio.persistence.repositories.platform import (
    list_platform_heartbeats,
    upsert_platform_heartbeat,
)
from strategy_studio.domains.symbols.service import default_symbol_pool_key
from strategy_studio.modules import get_active_module_graph, is_worker_queue_enabled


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


def _is_missing_heartbeat_table(exc: Exception) -> bool:
    """识别未执行平台迁移导致的心跳表缺失。"""
    message = str(exc).lower()
    return "platform_heartbeats" in message and (
        "undefinedtable" in message or "does not exist" in message or "不存在" in message
    )



def record_platform_heartbeat(service_name: str, details: dict[str, object] | None = None) -> bool:
    """常驻进程定期写心跳，供前端判断服务是否真实存活。

    开发机第一次启动平台时，数据库可能还没执行最新迁移。心跳只是控制面信息，
    表缺失不应阻断 Worker 主流程，因此这里返回 False 让调用方给出
    一次性初始化提示；其他数据库异常继续抛出，避免掩盖真实故障。
    """
    try:
        with session_scope() as session:
            upsert_platform_heartbeat(
                session,
                service_name,
                status="running",
                pid=os.getpid(),
                details=details,
            )
    except Exception as exc:
        if _is_missing_heartbeat_table(exc):
            return False
        raise
    return True



def _safe_database_url() -> str:
    url = make_url(load_platform_settings().database.url)
    return url.render_as_string(hide_password=True)



def _expected_alembic_head() -> str | None:
    """读取当前代码声明的 Alembic 目标版本，便于诊断数据库是否滞后。"""
    try:
        alembic_ini = PROJECT_ROOT / "alembic.ini"
        config = Config(str(alembic_ini))
        return ScriptDirectory.from_config(config).get_current_head()
    except Exception:
        logger.debug("读取 alembic.ini 失败", exc_info=True)
        return None



def _compute_database_availability_pct(slow_queries: int, replication_lag_seconds: float) -> float:
    """把慢查询 / 复制延迟映射到 0-100 的可用性分数，供 database.runtime.availability_pct 使用。

    设计稿 ui/运行维护.png 数据库卡 footer 需要展示"可用性 X%"——
    慢查询每多 1 个扣 0.5%，复制延迟每多 1s 扣 0.2%，最低 0%，最高 100%。
    当慢查询与复制延迟都为 0 时，返回 100.0 表示完全健康。
    """

    penalty = slow_queries * 0.5 + max(0.0, replication_lag_seconds) * 0.2
    return round(max(0.0, min(100.0, 100.0 - penalty)), 2)



def _compute_database_connection_pool_pct(active_connections: int | None, server_max_connections: int | None) -> float | None:
    """把 active / max_connections 折算成 0-100 的占用率，给运维一眼看出连接池离打满多远。

    设计稿 ui/运行维护.png 数据库卡 "连接数 X / Y" 用绝对数展示，但 footer 只有
    "可用性 X%"。这里补一个 connection_pool_pct 字段，前端若想在详情弹窗或
    tooltip 里展示 pool 占用曲线可以直接读，省去前端再算一次除法。
    当 active 或 max 缺失时返回 None。
    """

    if active_connections is None or server_max_connections is None or server_max_connections <= 0:
        return None
    return round(max(0.0, min(100.0, active_connections * 100.0 / server_max_connections)), 2)



def _database_diagnostic_checks(payload: dict[str, object]) -> tuple[list[dict[str, object]], dict[str, object]]:
    """把数据库诊断原始字段整理成前端可直接渲染的检查项。"""

    checks: list[dict[str, object]] = []

    def add_check(key: str, label: str, status: str, detail: str) -> None:
        checks.append({"key": key, "label": label, "status": status, "detail": detail})

    status = str(payload.get("status") or "failed")
    add_check(
        "target_connectivity",
        "目标库连接",
        "ok" if status == "ok" else "error",
        str(payload.get("current_database") or payload.get("error") or "无法连接目标业务库。"),
    )

    database_exists = payload.get("database_exists")
    if database_exists is True:
        database_detail = f"业务库 {payload.get('configured_database') or payload.get('current_database') or ''} 已存在。"
        database_status = "ok"
    elif database_exists is False:
        database_detail = f"业务库 {payload.get('configured_database') or ''} 不存在。"
        database_status = "error"
    else:
        database_detail = "尚未确认业务库是否存在。"
        database_status = "unknown"
    add_check("database_exists", "业务库存在", database_status, database_detail)

    migration_state = str(payload.get("migration_state") or "")
    if migration_state == "head":
        migration_status = "ok"
        migration_detail = f"当前版本 {payload.get('alembic_revision') or 'unknown'} 已到代码头。"
    elif migration_state == "outdated":
        migration_status = "warning"
        migration_detail = f"当前版本 {payload.get('alembic_revision') or 'unknown'}，代码头 {payload.get('alembic_head') or 'unknown'}。"
    elif migration_state == "uninitialized":
        migration_status = "error"
        migration_detail = "未找到 alembic_version，数据库尚未完成初始化迁移。"
    else:
        migration_status = "unknown"
        migration_detail = "目标库未连接或无法读取迁移状态。"
    add_check("migration_state", "迁移版本", migration_status, migration_detail)

    runtime = payload.get("runtime") if isinstance(payload.get("runtime"), dict) else {}
    slow_queries = runtime.get("slow_queries") if isinstance(runtime, dict) else None
    replication_lag_seconds = runtime.get("replication_lag_seconds") if isinstance(runtime, dict) else None
    if status == "ok":
        runtime_status = "warning" if NumberLike(slow_queries).to_float(default=0.0) > 0 else "ok"
        runtime_detail = f"慢查询 {slow_queries if slow_queries is not None else '—'}，复制延迟 {replication_lag_seconds if replication_lag_seconds is not None else '—'}s。"
    else:
        runtime_status = "unknown"
        runtime_detail = "目标库不可用，运行指标未采集。"
    add_check("runtime_metrics", "运行指标", runtime_status, runtime_detail)

    configuration_warning = payload.get("configuration_warning")
    add_check(
        "configuration",
        "连接配置",
        "warning" if configuration_warning else "ok",
        str(configuration_warning or f"连接串来源：{payload.get('url_source') or 'unknown'}。"),
    )

    summary = {
        "total": len(checks),
        "ok": sum(1 for item in checks if item["status"] == "ok"),
        "warning": sum(1 for item in checks if item["status"] == "warning"),
        "error": sum(1 for item in checks if item["status"] == "error"),
        "unknown": sum(1 for item in checks if item["status"] == "unknown"),
    }
    return checks, summary


class NumberLike:
    """把数据库驱动可能返回的 int / Decimal / str 统一成 float。"""

    def __init__(self, value: object) -> None:
        self.value = value

    def to_float(self, default: float = 0.0) -> float:
        try:
            return float(self.value) if self.value is not None else default
        except (TypeError, ValueError):
            return default



def fetch_database_diagnostics() -> dict[str, object]:
    """返回数据库连通性、建库状态与迁移状态。

    这里把“服务能否访问 PostgreSQL”和“业务库是否存在/是否完成迁移”拆开输出，
    避免只给一个 failed，让运维无法判断是实例未启动、数据库名配置错误，还是迁移未跟上。
    """
    settings = load_platform_settings()
    target_url = make_url(settings.database.url)
    database_name = target_url.database or ""
    result: dict[str, object] = {
        "status": "failed",
        "url": target_url.render_as_string(hide_password=True),
        "url_source": "yaml" if is_database_url_explicitly_configured() else "default",
        "configured_database": database_name,
        "admin_database": settings.database.admin_database,
        "pool": {
            "pool_size": settings.database.pool_size,
            "max_overflow": settings.database.max_overflow,
            "pool_timeout": settings.database.pool_timeout,
            "pool_recycle": settings.database.pool_recycle,
        },
        "database_exists": None,
        "alembic_head": _expected_alembic_head(),
        "runtime": {
            "slow_queries": None,
            "replication_lag_seconds": None,
            "availability_pct": 0.0,
        },
    }
    if not is_database_url_explicitly_configured():
        result["configuration_warning"] = "database.url 使用默认本地连接；生产环境必须在 YAML 中显式配置连接串。"
    try:
        with open_session() as session:
            current_database = session.execute(text("SELECT current_database()")).scalar()
            table_count = session.execute(
                text(
                    """
                    SELECT count(*)
                    FROM information_schema.tables
                    WHERE table_schema='public'
                    """
                )
            ).scalar()
            table_preview = session.execute(
                text(
                    """
                    SELECT table_name
                    FROM information_schema.tables
                    WHERE table_schema='public'
                    ORDER BY table_name
                    LIMIT 20
                    """
                )
            ).scalars().all()
            # 设计稿 ui/运行维护.png 数据库卡里要展示"连接数 X/Y"，
            # 这里通过 pg_stat_activity 查询当前实例上属于本目标库的活跃连接数，
            # 与 pool_size + max_overflow 一起组成前端的"连接池"展示。
            # max_connections 来自 PostgreSQL 服务端配置（缺省 100），用于给出上限参考。
            try:
                active_connections = session.execute(
                    text(
                        """
                        SELECT count(*)
                        FROM pg_stat_activity
                        WHERE datname = current_database()
                          AND state IS NOT NULL
                        """
                    )
                ).scalar()
            except Exception:
                logger.debug("pg_stat_activity 活跃连接查询失败", exc_info=True)
                active_connections = None
            try:
                server_max_connections = session.execute(
                    text("SHOW max_connections")
                ).scalar()
            except Exception:
                logger.debug("max_connections 查询失败", exc_info=True)
                server_max_connections = None
            try:
                slow_queries = session.execute(
                    text(
                        """
                        SELECT count(*)
                        FROM pg_stat_activity
                        WHERE datname = current_database()
                          AND state = 'active'
                          AND now() - query_start > interval '1 second'
                        """
                    )
                ).scalar()
            except Exception:
                logger.debug("慢查询统计失败", exc_info=True)
                slow_queries = None
            try:
                replication_lag_seconds = session.execute(
                    text(
                        """
                        SELECT CASE
                            WHEN pg_is_in_recovery()
                            THEN EXTRACT(EPOCH FROM now() - pg_last_xact_replay_timestamp())
                            ELSE 0
                        END
                        """
                    )
                ).scalar()
            except Exception:
                logger.debug("复制延迟查询失败", exc_info=True)
                replication_lag_seconds = None
            try:
                alembic_revision = session.execute(text("SELECT version_num FROM alembic_version")).scalar()
            except Exception:
                logger.debug("alembic_version 查询失败", exc_info=True)
                alembic_revision = None

        expected_head = result.get("alembic_head")
        if alembic_revision is None:
            migration_state = "uninitialized"
        elif expected_head and alembic_revision != expected_head:
            migration_state = "outdated"
        else:
            migration_state = "head"
        result.update(
            {
                "status": "ok",
                "database_exists": True,
                "current_database": current_database,
                "table_count": int(table_count or 0),
                "table_preview": table_preview,
                "alembic_revision": alembic_revision,
                "migration_state": migration_state,
                "active_connections": int(active_connections) if isinstance(active_connections, int) else active_connections,
                "server_max_connections": int(server_max_connections) if server_max_connections is not None and str(server_max_connections).isdigit() else server_max_connections,
                "runtime": {
                    "slow_queries": int(slow_queries or 0) if slow_queries is not None else None,
                    "replication_lag_seconds": round(float(replication_lag_seconds), 1) if replication_lag_seconds is not None else None,
                    # 设计稿 ui/运行维护.png 数据库卡 footer 是"可用性 100.00%"。
                    # 之前直接硬编码 100.0，会让"慢查询>0 / 复制延迟>10s"的真实
                    # 异常被掩盖成 100% 健康。这里按 slow_queries + replication_lag
                    # 动态降级：慢查询每多 1 个扣 0.5%，复制延迟每多 1s 扣 0.2%，
                    # 最低 0%，最高 100%。
                    "availability_pct": _compute_database_availability_pct(
                        int(slow_queries or 0) if slow_queries is not None else 0,
                        float(replication_lag_seconds) if replication_lag_seconds is not None else 0.0,
                    ),
                    # 设计稿数据库卡 "连接数 42 / 200" 之外还可加连接池占用率，
                    # 用 active_connections / server_max_connections 给运维一眼看出
                    # 连接池离打满还差多少；当 active / max 任一缺失时返回 None。
                    "connection_pool_pct": _compute_database_connection_pool_pct(
                        int(active_connections) if isinstance(active_connections, int) else None,
                        int(server_max_connections) if server_max_connections is not None and str(server_max_connections).isdigit() else None,
                    ),
                },
            }
        )
        checks, summary = _database_diagnostic_checks(result)
        result["checks"] = checks
        result["summary"] = summary
        return result
    except Exception as exc:
        result["error"] = str(exc)
        result["failure_stage"] = "connect_target"

    admin_url = target_url.set(database=settings.database.admin_database)
    try:
        engine = create_engine(admin_url.render_as_string(hide_password=False), future=True, pool_pre_ping=True)
        with engine.connect() as conn:
            databases = conn.execute(
                text(
                    """
                    SELECT datname
                    FROM pg_database
                    ORDER BY datname
                    """
                )
            ).scalars().all()
        result["admin_connectivity"] = "ok"
        result["database_exists"] = database_name in databases
        result["peer_databases"] = databases
        if not result["database_exists"]:
            result["failure_stage"] = "database_missing"
    except Exception as admin_exc:
        result["admin_connectivity"] = "failed"
        result["admin_error"] = str(admin_exc)
        result["failure_stage"] = "connect_admin"
    checks, summary = _database_diagnostic_checks(result)
    result["checks"] = checks
    result["summary"] = summary
    return result



def fetch_platform_status(*, include_diagnostics: bool = False) -> dict[str, object]:
    # 延迟导入 runtime 模块：health 与 runtime 互相依赖。
    from strategy_studio.domains.platform_ops.runtime import (
        _get_cached_status as _runtime_get_cached_status,
        _get_status_segment as _runtime_get_status_segment,
        _set_cached_status as _runtime_set_cached_status,
        _tcp_available as _runtime_tcp_available,
    )
    graph = get_active_module_graph()
    view = "details" if include_diagnostics else "overview"
    cache_key = f"{view}:{graph.profile}:{graph.resolved_modules}:{graph.enabled_worker_queues}"
    # 读缓存：TTL 内直接返回上次结果
    cached = _runtime_get_cached_status(cache_key)
    if cached is not None:
        return cached
    if is_worker_queue_enabled("market_data"):
        from strategy_studio.domains.market_data.job_lifecycle import reconcile_stale_market_data_runtime

        reconcile_stale_market_data_runtime()
    settings = load_platform_settings()
    api_reachable = _runtime_tcp_available(settings.api_host, settings.api_port)
    frontend_base_url = f"http://{settings.frontend_host}:{settings.frontend_port}"
    # 延迟导入 runtime 模块里的工具函数（避免 health <-> runtime 循环导入）
    from strategy_studio.domains.platform_ops.runtime import (
        _http_probe_runtime as _runtime_http_probe_runtime,
        _heartbeat_payload as _runtime_heartbeat_payload,
    )
    frontend_runtime = _runtime_http_probe_runtime(frontend_base_url)
    frontend_status_code = frontend_runtime.get("status_code")
    frontend_reachable = isinstance(frontend_status_code, int) and frontend_status_code < 500
    # 把进程内的请求计数 / P95 延时 / 错误率拼到 api 子对象里，
    # 让运维页"API 服务"卡可以直接读到真实值，无需新增独立接口。
    from strategy_studio.domains.platform_ops.metrics import fetch_runtime_metrics
    # runtime 工具函数众多：health.py 与 runtime.py 互相 import 会循环，因此
    # 全部用 _runtime_xxx 别名在 fetch_platform_status 内一次性延迟导入。
    from strategy_studio.domains.platform_ops.runtime import (
        _build_yahoo_runtime_payload as _build_yahoo_runtime_payload,
        _cache_runtime_stats as _cache_runtime_stats,
        _database_status as _runtime_database_status,
        _feature_flags_stats as _feature_flags_stats,
        _heartbeat_payload as _runtime_heartbeat_payload,
        _market_data_latest_sample_stats as _market_data_latest_sample_stats,
        _market_data_runtime_status as _market_data_runtime_status,
        _market_health_summary as _market_health_summary,
        _monitoring_alerts_stats as _monitoring_alerts_stats,
        _notifications_runtime_stats as _notifications_runtime_stats,
        _queue_runtime_stats as _queue_runtime_stats,
        _queue_stats as _queue_stats,
        _service_monitor_stats as _service_monitor_stats,
        _set_cached_status as _runtime_set_cached_status,
    )
    api_runtime = fetch_runtime_metrics()
    api_runtime["availability_pct"] = round(
        max(0.0, 100.0 - float(api_runtime.get("error_rate_pct") or 0.0)),
        2,
    ) if api_reachable else 0.0
    # 重型子聚合按独立 TTL 缓存，避免 status 总缓存过期后所有冷查询同时重跑。
    heartbeats = _runtime_get_status_segment(
        "heartbeats",
        _runtime_heartbeat_payload,
        ttl_seconds=10.0,
    )
    yahoo_runtime_payload = _runtime_get_status_segment(
        "yahoo_runtime_payload",
        _build_yahoo_runtime_payload,
        ttl_seconds=20.0,
    )
    database_status = _runtime_get_status_segment(
        "database_status",
        _runtime_database_status,
        ttl_seconds=20.0,
    )
    queue_stats = _runtime_get_status_segment(
        "queue_stats",
        _queue_stats,
        ttl_seconds=10.0,
    )
    queue_runtime = _runtime_get_status_segment(
        "queue_runtime",
        _queue_runtime_stats,
        ttl_seconds=10.0,
    )
    result: dict[str, object] = {
        "api": {
            "status": "ok" if api_reachable else "down",
            "host": settings.api_host,
            "port": settings.api_port,
            "base_url": f"http://{settings.api_host}:{settings.api_port}",
            "runtime": api_runtime,
        },
        "frontend": {
            "status": "ok" if frontend_reachable else "down",
            "host": settings.frontend_host,
            "port": settings.frontend_port,
            "base_url": frontend_base_url,
            "runtime": frontend_runtime,
        },
        "database": database_status,
        "market_data_runtime": _market_data_runtime_status(yahoo_runtime_payload),
        "heartbeats": heartbeats,
        "active_profile": graph.profile,
        "enabled_modules": list(graph.resolved_modules),
        "workers": {
            queue: "enabled" if is_worker_queue_enabled(queue) else "disabled_by_profile"
            for queue in ("market_data", "backtest")
        } | {"dca_pool": "enabled" if graph.enable_dca_pool_worker else "disabled_by_profile"},
        "queue": queue_stats,
        "queue_runtime": queue_runtime,
        "process_control_enabled": get_runtime_config().features.process_control,
    }
    if include_diagnostics:
        cache_stats = _runtime_get_status_segment(
            "cache_runtime",
            lambda: _cache_runtime_stats(frontend_runtime, database_status=database_status),
            ttl_seconds=15.0,
        )
        market_health = _runtime_get_status_segment(
            "market_health",
            lambda: _market_health_summary(yahoo_runtime_payload),
            ttl_seconds=20.0,
        ) if graph.is_enabled("market_data") else {}
        market_data_latest_sample = _runtime_get_status_segment(
            "market_data_latest_sample",
            _market_data_latest_sample_stats,
            ttl_seconds=20.0,
        ) if graph.is_enabled("market_data") else {}
        notifications_runtime = _runtime_get_status_segment(
            "notifications_runtime",
            _notifications_runtime_stats,
            ttl_seconds=15.0,
        )
        service_monitor = _runtime_get_status_segment(
            "service_monitor",
            lambda: _service_monitor_stats(heartbeats),
            ttl_seconds=10.0,
        )
        monitoring_alerts = _runtime_get_status_segment(
            "monitoring_alerts",
            _monitoring_alerts_stats,
            ttl_seconds=15.0,
        )
        result.update(
            {
                "market_data_latest_sample": market_data_latest_sample,
                "cache_runtime": cache_stats,
                "notifications_runtime": notifications_runtime,
                "service_monitor": service_monitor,
                "feature_flags": _feature_flags_stats(),
                "market_health": market_health,
                "monitoring_alerts": monitoring_alerts,
            }
        )
    _runtime_set_cached_status(result, cache_key)
    return result



def fetch_platform_health_check() -> dict[str, object]:
    """执行平台级系统自检，返回各子系统健康状态。

    设计稿 ui/运行维护.png 顶部操作区包含"系统自检"按钮；本接口把 API、前端、
    数据库、队列、Yahoo 代理、调度 Worker 等关键健康信号汇总为检查项列表，
    前端点击按钮后直接弹窗展示，无需反复轮询 /api/platform/status 再二次计算。
    """

    status = fetch_platform_status()
    checks: list[dict[str, object]] = []

    def add_check(key: str, label: str, item_status: str, detail: str) -> None:
        checks.append({"key": key, "label": label, "status": item_status, "detail": detail})

    # API 服务
    api_status = str(status["api"].get("status") or "unknown")
    api_runtime = status["api"].get("runtime") or {}
    api_ok = api_status == "ok"
    add_check(
        "api",
        "API 服务",
        "ok" if api_ok else "error",
        f"{'可达' if api_ok else '不可达'}；RPS {api_runtime.get('rps', 0):.2f}，错误率 {api_runtime.get('error_rate_pct', 0):.2f}%。",
    )

    # 前端页面
    frontend_status = str(status["frontend"].get("status") or "unknown")
    frontend_runtime = status["frontend"].get("runtime") or {}
    frontend_ok = frontend_status == "ok"
    add_check(
        "frontend",
        "前端页面",
        "ok" if frontend_ok else "error",
        f"{'可达' if frontend_ok else '不可达'}；响应 {frontend_runtime.get('response_time_ms') or '—'} ms。",
    )

    # 数据库
    database = status.get("database") or {}
    db_status = str(database.get("status") or "unknown")
    db_runtime = database.get("runtime") or {}
    migration_state = str(database.get("migration_state") or "unknown")
    if db_status != "ok":
        db_check_status = "error"
        db_detail = database.get("error") or "数据库连接异常。"
    elif migration_state != "head":
        db_check_status = "warning"
        db_detail = f"数据库可连接，但迁移状态为 {migration_state}。"
    else:
        db_check_status = "ok"
        db_detail = (
            f"连接 {database.get('active_connections') or '—'} / "
            f"{database.get('server_max_connections') or '—'}，"
            f"慢查询 {db_runtime.get('slow_queries') or 0}，"
            f"复制延迟 {db_runtime.get('replication_lag_seconds') or 0}s。"
        )
    add_check("database", "数据库", db_check_status, db_detail)

    # 队列积压
    queue = status.get("queue") or {}
    queued = int(queue.get("queued") or 0)
    running = int(queue.get("running") or 0)
    failed = int(queue.get("failed") or 0)
    graph = get_active_module_graph()
    if not graph.enabled_worker_queues:
        queue_status = "disabled_by_profile"
    elif failed > 0:
        queue_status = "warning"
    elif queued > 50:
        queue_status = "warning"
    else:
        queue_status = "ok"
    add_check(
        "queue",
        "数据刷新",
        queue_status,
        f"等待 {queued} / 运行 {running} / 失败 {failed}。" if graph.enabled_worker_queues else "当前模式未装载后台队列。",
    )

    # Yahoo 代理
    yahoo = (status.get("market_data_runtime") or {}).get("yahoo") or {}
    yahoo_ok = bool(yahoo.get("proxy_configured"))
    yahoo_runtime = yahoo.get("runtime") or {}
    add_check(
        "yahoo_proxy",
        "Yahoo 代理",
        ("ok" if yahoo_ok else "warning") if graph.is_enabled("market_data") else "disabled_by_profile",
        f"{'代理已就绪' if yahoo_ok else yahoo.get('warning_message') or '未配置代理'}；"
        f"成功率 {yahoo_runtime.get('success_rate_pct') or '—'}%。" if graph.is_enabled("market_data") else "当前模式未装载行情模块。",
    )

    # Worker 进程心跳
    heartbeats = status.get("heartbeats") or []
    worker_heartbeats = [item for item in heartbeats if str(item.get("service_name") or "") == "worker"]

    def _heartbeat_online(item: dict[str, object]) -> bool:
        status_value = str(item.get("status") or "")
        age = item.get("age_seconds")
        return status_value in {"ok", "running", "active", "ready"} and isinstance(age, (int, float)) and int(age) <= 60

    worker_count = len(worker_heartbeats)
    online_count = sum(1 for item in worker_heartbeats if _heartbeat_online(item))
    if not graph.enabled_worker_queues:
        worker_status = "disabled_by_profile"
    elif worker_count == 0:
        worker_status = "warning"
    elif online_count < worker_count:
        worker_status = "warning"
    else:
        worker_status = "ok"
    add_check(
        "worker_pool",
        "Worker 进程",
        worker_status,
        f"Worker {worker_count} 个，在线 {online_count} 个。" if graph.enabled_worker_queues else "当前模式未启动 WorkPool。",
    )

    summary = {
        "total": len(checks),
        "ok": sum(1 for item in checks if item["status"] == "ok"),
        "warning": sum(1 for item in checks if item["status"] == "warning"),
        "error": sum(1 for item in checks if item["status"] == "error"),
    }
    overall = "ok" if summary["error"] == 0 and summary["warning"] == 0 else "warning" if summary["error"] == 0 else "error"

    return {
        "status": overall,
        "checked_at": datetime.now(UTC).isoformat(),
        "summary": summary,
        "checks": checks,
    }



