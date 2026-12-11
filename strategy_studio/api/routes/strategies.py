"""策略能力与模板路由。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from strategy_studio.api._http_errors import raise_http_from_exception
from strategy_studio.application.use_cases.strategies import list_strategy_capabilities as list_strategy_capabilities_uc
from strategy_studio.api._not_found import fetch_template_or_404
from strategy_studio.api.schemas import StrategyTemplateCreateModel, StrategyTemplateUpdateModel
from strategy_studio.application.use_cases.templates import (
    create_strategy_template_entry,
    delete_strategy_template_entry,
    fetch_template_report_context,
    get_strategy_template_detail,
    list_strategy_templates,
    list_template_revisions_entry,
    update_strategy_template_entry,
)


router = APIRouter(tags=["strategies"])


@router.get("/api/strategies/capabilities")
def get_strategy_capabilities() -> list[dict[str, object]]:
    return list_strategy_capabilities_uc()


@router.get("/api/templates")
def get_templates(
    strategy_kind: str | None = None,
    interval: str | None = None,
    active_only: bool = False,
) -> list[dict[str, object]]:
    return list_strategy_templates(
        strategy_kind=strategy_kind, interval=interval, active_only=active_only
    )


@router.get("/api/templates/report-context")
def get_template_report_context() -> list[dict[str, object]]:
    return fetch_template_report_context()


@router.get("/api/templates/{template_id}")
def get_template(template_id: int) -> dict[str, object]:
    return fetch_template_or_404(
        template_id=template_id,
        get_strategy_template_detail=get_strategy_template_detail,
    )


@router.get("/api/templates/{template_id}/revisions")
def get_template_revisions(template_id: int) -> list[dict[str, object]]:
    rows = list_template_revisions_entry(template_id=template_id)
    if not rows and get_strategy_template_detail(template_id=template_id) is None:
        raise HTTPException(status_code=404, detail="模板不存在。")
    return rows


@router.delete("/api/templates/{template_id}")
def delete_template(template_id: int) -> dict[str, object]:
    result = delete_strategy_template_entry(template_id=template_id)
    if result["status"] == "not_found":
        raise HTTPException(status_code=404, detail="模板不存在。")
    if result["status"] == "conflict":
        raise HTTPException(status_code=409, detail=str(result.get("reason") or "模板不可删除。"))
    return result


@router.post("/api/templates")
def post_template(request: StrategyTemplateCreateModel) -> dict[str, object]:
    try:
        return create_strategy_template_entry(payload=request.model_dump())
    except ValueError as exc:
        raise_http_from_exception(exc)


@router.patch("/api/templates/{template_id}")
def patch_template(template_id: int, request: StrategyTemplateUpdateModel) -> dict[str, object]:
    try:
        return update_strategy_template_entry(
            template_id=template_id,
            payload=request.model_dump(exclude_unset=True),
        )
    except ValueError as exc:
        status = 404 if str(exc) == "模板不存在。" else 400
        raise HTTPException(status_code=status, detail=str(exc)) from exc


def get_routers() -> tuple[APIRouter, ...]:
    return router,
