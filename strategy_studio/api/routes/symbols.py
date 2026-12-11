"""研究合约池路由。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from strategy_studio.api._http_errors import raise_http_from_exception
from strategy_studio.api.schemas import (
    SymbolPoolCreateModel,
    SymbolPoolMemberCreateModel,
    SymbolPoolMemberUpdateModel,
    SymbolPoolUpdateModel,
)
from strategy_studio.application.use_cases import symbols as symbols_use_cases


router = APIRouter(tags=["symbols"])


@router.get("/api/symbol-pools")
def get_symbol_pools(active_only: bool = True) -> dict[str, object]:
    """返回数据库维护的标的池选项。"""
    return symbols_use_cases.list_symbol_pool_options(active_only=active_only)


@router.get("/api/symbol-pools/{pool_key}")
def get_symbol_pool_detail_endpoint(pool_key: str, version_date: str | None = None) -> dict[str, object]:
    try:
        return symbols_use_cases.fetch_symbol_pool_detail(pool_key, version_date=version_date)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/api/symbol-pools", status_code=201)
def post_symbol_pool(request: SymbolPoolCreateModel) -> dict[str, object]:
    try:
        return symbols_use_cases.create_symbol_pool(payload=request.model_dump())
    except ValueError as exc:
        raise_http_from_exception(exc)


@router.put("/api/symbol-pools/{pool_key}")
def put_symbol_pool(pool_key: str, request: SymbolPoolUpdateModel) -> dict[str, object]:
    try:
        return symbols_use_cases.update_symbol_pool(
            pool_key, payload=request.model_dump(exclude_unset=True)
        )
    except ValueError as exc:
        raise_http_from_exception(exc)


@router.delete("/api/symbol-pools/{pool_key}")
def delete_symbol_pool(pool_key: str) -> dict[str, object]:
    try:
        return symbols_use_cases.delete_symbol_pool(pool_key)
    except ValueError as exc:
        raise_http_from_exception(exc)


@router.post("/api/symbol-pools/{pool_key}/members", status_code=201)
def post_symbol_pool_member(pool_key: str, request: SymbolPoolMemberCreateModel) -> dict[str, object]:
    try:
        return symbols_use_cases.add_symbol_pool_member(
            pool_key, payload=request.model_dump()
        )
    except ValueError as exc:
        raise_http_from_exception(exc)


@router.put("/api/symbol-pools/{pool_key}/members/{symbol}")
def put_symbol_pool_member(
    pool_key: str,
    symbol: str,
    request: SymbolPoolMemberUpdateModel,
) -> dict[str, object]:
    try:
        return symbols_use_cases.update_symbol_pool_member(
            pool_key,
            symbol,
            payload=request.model_dump(exclude_unset=True),
        )
    except ValueError as exc:
        raise_http_from_exception(exc)


@router.delete("/api/symbol-pools/{pool_key}/members/{symbol}")
def delete_symbol_pool_member(pool_key: str, symbol: str) -> dict[str, object]:
    try:
        return symbols_use_cases.delete_symbol_pool_member(pool_key, symbol)
    except ValueError as exc:
        raise_http_from_exception(exc)


def get_routers() -> tuple[APIRouter, ...]:
    return router,
