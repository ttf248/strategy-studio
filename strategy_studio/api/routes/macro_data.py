"""宏观数据路由。"""

from __future__ import annotations

from strategy_studio.api.deps import require_worker_queue

from fastapi import APIRouter
from strategy_studio.api._http_errors import raise_http_from_exception
from strategy_studio.api.schemas import (
    MacroDataBatchPointsModel,
    MacroDataBatchSyncModel,
    MacroDataSyncModel,
)
from strategy_studio.application.use_cases import macro_data as macro_data_use_cases


router = APIRouter(tags=["macro-data"])


@router.get("/api/macro-data/series")
def get_macro_data_series() -> list[dict[str, object]]:
    return macro_data_use_cases.get_macro_series_catalog()


@router.get("/api/macro-data/workspace")
def get_macro_data_workspace() -> dict[str, object]:
    return macro_data_use_cases.get_macro_workspace()


@router.get("/api/macro-data/chart-summary")
def get_macro_data_chart_summary() -> dict[str, object]:
    return macro_data_use_cases.get_macro_chart_summary()


@router.get("/api/macro-data/points")
def get_macro_data_points(
    series_key: str,
    start: str | None = None,
    end: str | None = None,
    limit: int = 2000,
) -> dict[str, object]:
    return macro_data_use_cases.get_macro_points(
        series_key=series_key, start=start, end=end, limit=limit
    )


@router.post("/api/macro-data/points/batch")
def post_macro_data_points_batch(request: MacroDataBatchPointsModel) -> dict[str, object]:
    try:
        return macro_data_use_cases.fetch_macro_points_batch(
            series_keys=request.series_keys,
            start=request.start,
            end=request.end,
            limit=request.limit,
        )
    except ValueError as exc:
        raise_http_from_exception(exc)


@router.post("/api/macro-data/sync", dependencies=[require_worker_queue("market_data")])
def post_macro_data_sync(request: MacroDataSyncModel) -> dict[str, object]:
    try:
        # ``sync_macro_series`` 接受 ``series_keys=[key]`` 形式入参
        return macro_data_use_cases.sync_macro_series_via_sync_batch(
            series_keys=[request.series_key]
        )
    except ValueError as exc:
        raise_http_from_exception(exc)
    except Exception as exc:
        raise_http_from_exception(exc)


@router.post("/api/macro-data/sync-batch", dependencies=[require_worker_queue("market_data")])
def post_macro_data_sync_batch(request: MacroDataBatchSyncModel) -> dict[str, object]:
    """宏观全量同步：异步入队，Worker 后台逐序列执行。"""
    try:
        return macro_data_use_cases.enqueue_macro_sync(category=request.category)
    except ValueError as exc:
        raise_http_from_exception(exc)
    except Exception as exc:
        raise_http_from_exception(exc)


def get_routers() -> tuple[APIRouter, ...]:
    return router,
