"""工作台与聚合搜索路由。"""

from __future__ import annotations

import threading
from fastapi import APIRouter
from pydantic import TypeAdapter
from starlette.responses import Response
from strategy_studio.api._response_cache import serialize_cached_response_bytes
from strategy_studio.application.use_cases.dashboard import get_dashboard_snapshot as fetch_dashboard_snapshot
from strategy_studio.application.use_cases.search import search_aggregated as search_aggregated
from strategy_studio.application.use_cases.workbench import get_workbench_snapshot as fetch_workbench_snapshot
from strategy_studio.core.cache import TTLCache


router = APIRouter(tags=["dashboard"])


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


__all__ = ["router"]


def get_routers() -> tuple[APIRouter, ...]:
    return router,
