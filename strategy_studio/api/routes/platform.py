"""平台运维 / 仪表盘 / 搜索 / 资金快照 路由。

子任务 0 从原 ``app.py`` 拆分而来；只搬路由装饰器，业务函数原样留在
``domains/*``。
"""

from __future__ import annotations

import json
import threading
from hashlib import sha256

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import TypeAdapter
from starlette.responses import Response

from strategy_studio.api._response_cache import serialize_cached_response_bytes
from strategy_studio.api.schemas import (
    PortfolioSnapshotRequestModel,
    SignalSegmentEquityQueryModel,
    SignalSegmentFilterPresetPayloadModel,
    SignalSegmentQueryModel,
    SignalSegmentSearchQueryModel,
)
from strategy_studio.api._http_errors import raise_http_from_exception
from strategy_studio.api.deps import principal_key_or_default
from strategy_studio.application.use_cases.dashboard import get_dashboard_snapshot as fetch_dashboard_snapshot
from strategy_studio.application.use_cases.portfolio import build_portfolio_snapshot as portfolio_use_case_build_snapshot
from strategy_studio.application.use_cases.database_diagnostics import (
    check_database as fetch_database_diagnostics,
)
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
from strategy_studio.application.use_cases.search import search_aggregated as search_aggregated
from strategy_studio.application.use_cases.signal_filter_presets import (
    delete_signal_filter_preset as delete_signal_filter_preset_uc,
    upsert_signal_filter_preset as upsert_signal_filter_preset_uc,
)
from strategy_studio.application.use_cases.signals_segments import (
    fetch_signal_segment_equity as fetch_signal_segment_equity_uc,
    fetch_signal_segment_options as fetch_signal_segment_options_uc,
    fetch_signal_segment_search as fetch_signal_segment_search_uc,
    fetch_signal_segment_trades as fetch_signal_segment_trades_uc,
)
from strategy_studio.application.use_cases.strategies import list_strategy_capabilities as list_strategy_capabilities_uc
from strategy_studio.application.use_cases.workbench import get_workbench_snapshot as fetch_workbench_snapshot
from strategy_studio.core.cache import TTLCache
from strategy_studio.domains.platform_ops.jobs_cleanup import cleanup_aged_jobs
from strategy_studio.domains.signals.query_api import StaleSignalDataVersion
from strategy_studio.persistence.session import open_session


router = APIRouter(tags=["platform"])
_WORKBENCH_SNAPSHOT_RESPONSE_ADAPTER = TypeAdapter(dict[str, object])
_WORKBENCH_SNAPSHOT_RESPONSE_BYTES_CACHE = TTLCache(default_ttl_seconds=10.0, max_entries=1)
_WORKBENCH_SNAPSHOT_RESPONSE_BYTES_LOCK = threading.Lock()
_DASHBOARD_SNAPSHOT_RESPONSE_ADAPTER = TypeAdapter(dict[str, object])
_DASHBOARD_SNAPSHOT_RESPONSE_BYTES_CACHE = TTLCache(default_ttl_seconds=15.0, max_entries=1)
_DASHBOARD_SNAPSHOT_RESPONSE_BYTES_LOCK = threading.Lock()


def _serialize_workbench_snapshot_response(payload: dict[str, object]) -> bytes:
    return serialize_cached_response_bytes(
        payload,
        cache=_WORKBENCH_SNAPSHOT_RESPONSE_BYTES_CACHE,
        lock=_WORKBENCH_SNAPSHOT_RESPONSE_BYTES_LOCK,
        adapter=_WORKBENCH_SNAPSHOT_RESPONSE_ADAPTER,
        cache_key="workbench_snapshot",
    )


def _serialize_dashboard_snapshot_response(payload: dict[str, object]) -> bytes:
    return serialize_cached_response_bytes(
        payload,
        cache=_DASHBOARD_SNAPSHOT_RESPONSE_BYTES_CACHE,
        lock=_DASHBOARD_SNAPSHOT_RESPONSE_BYTES_LOCK,
        adapter=_DASHBOARD_SNAPSHOT_RESPONSE_ADAPTER,
        cache_key="dashboard_snapshot",
    )


@router.get("/api/platform/health-check")
def get_platform_health_check() -> dict[str, object]:
    return fetch_platform_health_check()


@router.get("/api/platform/status")
def get_platform_status(details: bool = False) -> dict[str, object]:
    return fetch_platform_status(include_diagnostics=details)


@router.get("/api/platform/metadata")
def get_platform_metadata() -> dict[str, object]:
    return fetch_platform_metadata()


@router.get("/api/strategies/capabilities")
def get_strategy_capabilities() -> list[dict[str, object]]:
    return list_strategy_capabilities_uc()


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


@router.get("/api/search")
def get_search(q: str | None = None, limit: int | None = None) -> dict[str, object]:
    """跨集合聚合检索：报告 / 模板 / 任务 / 标的 / 宏观序列。

    空 ``q`` 返回最近 5 份报告 + 3 份默认模板，避免空页面塌掉。
    """

    return search_aggregated(q=q, limit=limit)


@router.get("/api/dashboard/snapshot", response_model=dict[str, object])
def get_dashboard_snapshot(job_limit: int = 8, report_limit: int = 8) -> Response:
    payload = fetch_dashboard_snapshot(job_limit=job_limit, report_limit=report_limit)
    return Response(
        content=_serialize_dashboard_snapshot_response(payload),
        media_type="application/json",
    )


@router.get("/api/signals/segments/options")
def get_signal_segment_options(request: Request, response: Response):
    """按内容验证筛选元数据，方案或合约池变更不被浏览器缓存遮蔽。"""
    payload = fetch_signal_segment_options_uc()
    etag = '"signals-options-' + sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest() + '"'
    headers = {"Cache-Control": "private, no-cache", "ETag": etag}
    supplied = [item.strip().removeprefix("W/") for item in request.headers.get("if-none-match", "").split(",")]
    if etag in supplied or "*" in supplied:
        return Response(status_code=304, headers=headers)
    response.headers.update(headers)
    return payload


@router.post("/api/signals/segments/search")
def post_signal_segment_search(request: SignalSegmentSearchQueryModel) -> dict[str, object]:
    """一次返回分页列表和同口径 KPI，避免 recent/summary 重复请求。"""

    try:
        return fetch_signal_segment_search_uc(**request.model_dump(exclude_none=True))
    except StaleSignalDataVersion as exc:
        raise_http_from_exception(exc, status_code=409)
    except ValueError as exc:
        raise_http_from_exception(exc)


@router.post("/api/signals/segments/equity-curve/query")
def post_signal_segment_equity_curve(request: SignalSegmentEquityQueryModel) -> Response:
    try:
        payload = fetch_signal_segment_equity_uc(**request.model_dump(exclude_none=True))
    except StaleSignalDataVersion as exc:
        raise_http_from_exception(exc, status_code=409)
    except ValueError as exc:
        raise_http_from_exception(exc)
    return Response(
        content=json.dumps(payload, ensure_ascii=False),
        media_type="application/json; charset=utf-8",
    )


@router.post("/api/signals/segments/trade-records/query")
def post_signal_segment_trade_records(request: SignalSegmentQueryModel) -> dict[str, object]:
    try:
        return fetch_signal_segment_trades_uc(**request.model_dump(exclude_none=True))
    except StaleSignalDataVersion as exc:
        raise_http_from_exception(exc, status_code=409)
    except ValueError as exc:
        raise_http_from_exception(exc)


def _preset_payload_to_dict(payload: SignalSegmentFilterPresetPayloadModel) -> dict[str, object]:
    """把 Pydantic payload 拍成 dict，未填字段剔除；extras 平铺到顶层。"""

    data = payload.model_dump(exclude_none=True)
    extras = data.pop("extras", None) or {}
    data.update(extras)
    return data


@router.post("/api/signals/segments/presets", status_code=200)
def create_signal_segment_filter_preset(
    name: str,
    payload: SignalSegmentFilterPresetPayloadModel,
    scope: str | None = None,
) -> dict[str, object]:
    """新建 / 覆盖同名方案。同名保存返回 ``overwritten=true``。"""

    normalized_name = str(name or "").strip()
    if not normalized_name:
        raise HTTPException(status_code=400, detail="方案名称不能为空。")
    normalized_scope = str(scope or "global").strip() or "global"
    payload_dict = _preset_payload_to_dict(payload)
    try:
        saved = upsert_signal_filter_preset_uc(
            name=normalized_name,
            payload=payload_dict,
            scope=normalized_scope,
        )
    except ValueError as exc:
        raise_http_from_exception(exc)
    return saved


@router.delete("/api/signals/segments/presets/{preset_id}")
def delete_signal_segment_filter_preset(preset_id: int) -> dict[str, object]:
    """按 ID 删除方案；不存在时返回 ``deleted=false``。"""

    deleted = delete_signal_filter_preset_uc(preset_id=int(preset_id))
    return {"id": int(preset_id), "deleted": bool(deleted)}


@router.get("/api/workbench/snapshot", response_model=dict[str, object])
def get_workbench_snapshot(
    coverage_limit: int = 80,
    job_limit: int = 20,
    report_limit: int = 20,
    template_limit: int = 80,
    compact: bool = False,
) -> Response:
    payload = fetch_workbench_snapshot(
        coverage_limit=coverage_limit,
        job_limit=job_limit,
        report_limit=report_limit,
        template_limit=template_limit,
        compact=compact,
    )
    return Response(
        content=_serialize_workbench_snapshot_response(payload),
        media_type="application/json",
    )


@router.post("/api/principal/portfolio/snapshot")
def post_portfolio_snapshot(
    request: PortfolioSnapshotRequestModel | None = None,
) -> dict[str, object]:
    """顶栏资金条快照；缺失焦点报告时返回 ``source="default"`` 占位。"""

    focus_id = request.focus_report_id if request is not None else None
    return portfolio_use_case_build_snapshot(focus_report_id=focus_id)


__all__ = ["router"]
