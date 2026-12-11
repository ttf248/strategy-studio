"""技术指标与派生重算路由。"""

from __future__ import annotations

from strategy_studio.api.deps import require_worker_queue

from fastapi import APIRouter
from strategy_studio.api._http_errors import raise_http_from_exception
from strategy_studio.api.deps import principal_key_or_default
from strategy_studio.api.schemas import (
    DerivativeRecalculateModel,
    IndicatorBatchRequestModel,
    IndicatorRecalculateModel,
)
from strategy_studio.domains.indicators.service import (
    fetch_indicator_batch,
    fetch_indicator_catalog,
    fetch_indicator_points,
    recalculate_indicators_for_symbol,
)
from strategy_studio.domains.market_data.derivatives import enqueue_derivative_recalculation


router = APIRouter(tags=["indicators"])


@router.get("/api/market-data/indicators/catalog")
def get_indicator_catalog() -> list[dict[str, object]]:
    return fetch_indicator_catalog()


@router.get("/api/market-data/indicators")
def get_indicator_points(
    symbol: str,
    interval: str,
    indicator_key: str,
    start: str | None = None,
    end: str | None = None,
    limit: int = 2000,
) -> dict[str, object]:
    try:
        return fetch_indicator_points(
            symbol=symbol,
            interval=interval,
            indicator_key=indicator_key,
            start=start,
            end=end,
            limit=limit,
        )
    except ValueError as exc:
        raise_http_from_exception(exc)


@router.post("/api/market-data/indicators/batch")
def post_indicator_batch(request: IndicatorBatchRequestModel) -> dict[str, object]:
    try:
        return fetch_indicator_batch(
            symbol=request.symbol,
            interval=request.interval,
            indicator_requests=[item.model_dump() for item in request.indicators],
            provider_key=request.provider,
            adjustment_kind=request.adjustment_kind,
            start=request.start,
            end=request.end,
            limit=request.limit,
        )
    except ValueError as exc:
        raise_http_from_exception(exc)


@router.post("/api/market-data/indicators/recalculate")
def post_indicator_recalculate(request: IndicatorRecalculateModel) -> dict[str, object]:
    try:
        return recalculate_indicators_for_symbol(
            symbol=request.symbol,
            interval=request.interval,
            indicator_keys=request.indicator_keys,
            provider_key=request.provider,
            adjustment_kind=request.adjustment_kind,
        )
    except ValueError as exc:
        raise_http_from_exception(exc)


@router.post("/api/market-data/derivatives/recalculate", dependencies=[require_worker_queue("market_data")])
def post_derivative_recalculate(request: DerivativeRecalculateModel) -> dict[str, object]:
    try:
        return enqueue_derivative_recalculation(
            symbol=request.symbol,
            interval=request.interval,
            provider_key=request.provider,
            adjustment_kind=request.adjustment_kind,
            requested_by=principal_key_or_default(),
        )
    except ValueError as exc:
        raise_http_from_exception(exc)


def get_routers() -> tuple[APIRouter, ...]:
    return router,
