"""平台运行维护路由。"""

from __future__ import annotations

from fastapi import APIRouter
from starlette.responses import Response
from strategy_studio.api._http_errors import raise_http_from_exception
from strategy_studio.application.use_cases.database_diagnostics import check_database as fetch_database_diagnostics
from strategy_studio.application.use_cases.platform_ops import (
    export_platform_integrity_report as export_platform_integrity_report_uc,
    export_platform_logs as export_platform_logs_uc,
    get_platform_health_check as fetch_platform_health_check,
    get_platform_metadata as fetch_platform_metadata,
    get_platform_queue_timeseries as fetch_queue_timeseries,
    get_platform_status as fetch_platform_status,
    list_platform_processes as fetch_platform_processes_uc,
    fetch_platform_logs as fetch_platform_logs_uc,
    fetch_platform_queue_detail as fetch_platform_queue_detail_uc,
    restart_platform_process as restart_platform_process_uc,
)
from strategy_studio.domains.platform_ops.jobs_cleanup import cleanup_aged_jobs


router = APIRouter(tags=["platform-ops"])


@router.get("/api/platform/health-check")
def get_platform_health_check() -> dict[str, object]:
    return fetch_platform_health_check()


@router.get("/api/platform/status")
def get_platform_status(details: bool = False) -> dict[str, object]:
    return fetch_platform_status(include_diagnostics=details)


@router.get("/api/platform/metadata")
def get_platform_metadata() -> dict[str, object]:
    return fetch_platform_metadata()


@router.get("/api/platform/database-check")
def get_platform_database_check() -> dict[str, object]:
    return fetch_database_diagnostics()


@router.get("/api/platform/processes")
def get_platform_processes() -> list[dict[str, object]]:
    return fetch_platform_processes_uc()


@router.get("/api/platform/logs")
def get_platform_logs(service: str = "api", limit: int = 200, level: str = "all", q: str | None = None) -> dict[str, object]:
    return fetch_platform_logs_uc(service=service, limit=limit, level=level, q=q)


@router.get("/api/platform/logs/export")
def get_platform_logs_export(service: str = "all", limit: int = 500, level: str = "all", q: str | None = None) -> Response:
    payload = export_platform_logs_uc(service=service, limit=limit, level=level, q=q)
    filename = str(payload["filename"])
    return Response(
        content=str(payload["content"]),
        media_type="text/plain; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Log-Line-Count": str(payload["line_count"]),
            "X-Log-Tail-Window-Bytes": str(payload.get("tail_window_bytes", 0)),
            "X-Log-Source-Bytes": str(payload.get("source_bytes", 0)),
        },
    )


@router.get("/api/platform/integrity-report/export")
def get_platform_integrity_report_export(
    range_preset: str | None = None,
    queue_detail_limit: int = 40,
    log_limit: int = 200,
) -> Response:
    payload = export_platform_integrity_report_uc(
        range_preset=range_preset,
        queue_detail_limit=queue_detail_limit,
        log_limit=log_limit,
    )
    filename = str(payload["filename"])
    return Response(
        content=str(payload["content"]),
        media_type="application/json; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Integrity-Section-Count": str(payload["section_count"]),
            "X-Integrity-Range-Preset": str(payload["range_preset"]),
        },
    )


@router.get("/api/platform/queue-detail")
def get_platform_queue_detail(limit: int = 50) -> dict[str, object]:
    return fetch_platform_queue_detail_uc(limit=limit)


@router.post("/api/platform/processes/{service_name}/restart")
def post_platform_process_restart(service_name: str) -> dict[str, object]:
    try:
        return restart_platform_process_uc(service_name)
    except (PermissionError, NotImplementedError) as exc:
        raise_http_from_exception(exc)


@router.post("/api/platform/jobs/cleanup")
def post_platform_jobs_cleanup(older_than_days: int | None = None) -> dict[str, object]:
    """清理平台过期任务与导出文件。"""

    return cleanup_aged_jobs(older_than_days=older_than_days)


@router.get("/api/platform/queue-timeseries")
def get_platform_queue_timeseries(
    window_hours: int | None = None,
    bucket_minutes: int | None = None,
    range_preset: str | None = None,
) -> dict[str, object]:
    """返回队列时序样本，替换前端硬编码 sparkline。"""

    return fetch_queue_timeseries(
        window_hours=window_hours,
        bucket_minutes=bucket_minutes,
        range_preset=range_preset,
    )


def get_routers() -> tuple[APIRouter, ...]:
    return router,
