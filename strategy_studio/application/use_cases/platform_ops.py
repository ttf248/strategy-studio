"""平台运维用例：状态 / 健康检查 / 进程 / 日志 / 元数据 / 队列时序。

薄包装 ``strategy_studio.domains.platform_ops`` 的核心读取函数。
"""

from __future__ import annotations

from strategy_studio.domains.platform_ops import (
    export_platform_integrity_report as _domain_export_integrity_report,
)
from strategy_studio.domains.platform_ops import (
    export_platform_logs as _domain_export_logs,
)
from strategy_studio.domains.platform_ops import (
    fetch_platform_health_check as _domain_fetch_health_check,
)
from strategy_studio.domains.platform_ops import (
    fetch_platform_logs as _domain_fetch_logs,
)
from strategy_studio.domains.platform_ops import (
    fetch_platform_processes as _domain_fetch_processes,
)
from strategy_studio.domains.platform_ops import (
    fetch_platform_queue_detail as _domain_fetch_queue_detail,
)
from strategy_studio.domains.platform_ops import (
    fetch_platform_status as _domain_fetch_status,
)
from strategy_studio.domains.platform_ops import (
    restart_platform_process as _domain_restart_process,
)
from strategy_studio.domains.platform_ops.jobs_cleanup import cleanup_aged_jobs
from strategy_studio.domains.platform_ops.metadata import (
    fetch_platform_metadata as _domain_fetch_metadata,
)
from strategy_studio.domains.platform_ops.metrics import (
    record_request as _domain_record_request,
)
from strategy_studio.domains.platform_ops.queue_metrics import (
    fetch_queue_timeseries as _domain_fetch_queue_timeseries,
)


__all__ = [
    "get_platform_status",
    "get_platform_health_check",
    "cleanup_aged_platform_jobs",
    "get_platform_metadata",
    "get_platform_queue_timeseries",
    "record_request",
    "list_platform_processes",
    "fetch_platform_logs",
    "export_platform_logs",
    "export_platform_integrity_report",
    "fetch_platform_queue_detail",
    "restart_platform_process",
]


def get_platform_status(*, include_diagnostics: bool = False) -> dict[str, object]:
    return _domain_fetch_status(include_diagnostics=include_diagnostics)


def get_platform_health_check() -> dict[str, object]:
    return _domain_fetch_health_check()


def cleanup_aged_platform_jobs(*, older_than_days: int) -> dict[str, object]:
    return cleanup_aged_jobs(older_than_days=older_than_days)


def get_platform_metadata() -> dict[str, object]:
    """读取平台元数据（版本 / git_sha / runtime 信息等）。"""

    return _domain_fetch_metadata()


def get_platform_queue_timeseries(
    *,
    window_hours: int | None = None,
    bucket_minutes: int | None = None,
    range_preset: str | None = None,
) -> dict[str, object]:
    """返回队列时序样本；前端 dashboard 用。"""

    return _domain_fetch_queue_timeseries(
        window_hours=window_hours,
        bucket_minutes=bucket_minutes,
        range_preset=range_preset,
    )


def record_request(
    *,
    endpoint: str,
    status_code: int,
    latency_ms: float,
    principal_key: str | None = None,
) -> dict[str, object]:
    """记录一次 HTTP 请求 metric，便于运维时序分析。"""

    return _domain_record_request(
        endpoint=endpoint,
        status_code=status_code,
        latency_ms=latency_ms,
        principal_key=principal_key,
    )


# --- 进程 / 日志 / 完整性 --------------------------------------------


def list_platform_processes() -> list[dict[str, object]]:
    """列出平台所有进程快照。"""

    return _domain_fetch_processes()


def fetch_platform_logs(
    *,
    service: str = "api",
    limit: int = 200,
    level: str = "all",
    q: str | None = None,
) -> dict[str, object]:
    """拉取指定服务的运行日志。"""

    return _domain_fetch_logs(service=service, limit=limit, level=level, q=q)


def export_platform_logs(
    *,
    service: str = "all",
    limit: int = 500,
    level: str = "all",
    q: str | None = None,
) -> dict[str, object]:
    """打包日志到 ``filename / content / line_count`` 的 dict，便于 HTTP 响应附件。"""

    return _domain_export_logs(service=service, limit=limit, level=level, q=q)


def export_platform_integrity_report(
    *,
    range_preset: str | None = None,
    queue_detail_limit: int = 40,
    log_limit: int = 200,
) -> dict[str, object]:
    """导出平台完整性报告（队列 / 日志 / 元数据汇总）。"""

    return _domain_export_integrity_report(
        range_preset=range_preset,
        queue_detail_limit=queue_detail_limit,
        log_limit=log_limit,
    )


def fetch_platform_queue_detail(*, limit: int = 50) -> dict[str, object]:
    """读取后台队列详情（按 status 汇总 + history 样本）。"""

    return _domain_fetch_queue_detail(limit=limit)


def restart_platform_process(service_name: str) -> dict[str, object]:
    """触发一次服务重启（仍走 ``restart_platform_process`` domain）。"""

    return _domain_restart_process(service_name)