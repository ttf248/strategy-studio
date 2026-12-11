"""信号计算、预览和闭环信号段路由。"""

from __future__ import annotations

import json
from fastapi import APIRouter, HTTPException, Request
from starlette.responses import Response
from strategy_studio.api._http_errors import raise_http_from_exception
from strategy_studio.api.schemas import (
    SignalBatchRequestModel,
    SignalSegmentEquityQueryModel,
    SignalSegmentFilterPresetPayloadModel,
    SignalSegmentQueryModel,
    SignalSegmentSearchQueryModel,
)
from strategy_studio.domains.indicators.service import fetch_indicator_catalog
from strategy_studio.domains.signals.recent_events import fetch_recent_signal_events
from strategy_studio.domains.signals.service import fetch_signal_batch
from strategy_studio.domains.signals.query_cache import list_signal_definitions
from hashlib import sha256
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
from strategy_studio.domains.signals.query_api import StaleSignalDataVersion


router = APIRouter(tags=["signals"])


@router.get("/api/market-data/research-catalog")
def get_research_catalog() -> dict[str, object]:
    return {
        "indicators": fetch_indicator_catalog(),
        "signals": list_signal_definitions(),
    }


@router.get("/api/market-data/signals/catalog")
def get_signal_catalog() -> list[dict[str, object]]:
    return list_signal_definitions()


@router.get("/api/signals/recent-buys")
def get_recent_buy_signals(
    days: int = 20,
    signal_key: str | None = None,
    market: str | None = None,
    sort_by: str | None = "direction_return_pct",
    sort_order: str | None = "desc",
) -> dict[str, object]:
    """首页"近期信号"轻量回测收益预览；按合约 / 信号 / 参数哈希聚合。"""
    try:
        return fetch_recent_signal_events(
            days=days,
            signal_keys=[signal_key] if signal_key else None,
            market=market,
            sort_by=sort_by,
            sort_order=sort_order,
        )
    except ValueError as exc:
        raise_http_from_exception(exc)


@router.post("/api/market-data/signals/batch")
def post_signal_batch(request: SignalBatchRequestModel) -> dict[str, object]:
    try:
        return fetch_signal_batch(
            symbol=request.symbol,
            interval=request.interval,
            signal_requests=[item.model_dump() for item in request.signals],
            provider_key=request.provider,
            adjustment_kind=request.adjustment_kind,
            start=request.start,
            end=request.end,
            limit=request.limit,
        )
    except ValueError as exc:
        raise_http_from_exception(exc)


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


def get_routers() -> tuple[APIRouter, ...]:
    return router,
