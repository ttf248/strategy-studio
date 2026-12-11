"""报告、批次、分享和资金快照路由。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from loguru import logger
from starlette.responses import Response, StreamingResponse
from strategy_studio.api.schemas import (
    FavoriteListResponseModel,
    FavoriteToggleResponseModel,
    NoteResponseModel,
    NoteUpsertModel,
    ReportShareRequestModel,
    ReportShareResponseModel,
    ReportsExportRequestModel,
    PortfolioSnapshotRequestModel,
)
from strategy_studio.application.use_cases.reports import (
    add_favorite_for_report,
    create_share_for_report,
    delete_backtest_report,
    fetch_report_initial_detail,
    fetch_shared_report,
    fetch_symbol_reports,
    get_note_for_report,
    get_report_detail as fetch_report_detail,
    get_report_library_summary as fetch_report_library_summary,
    list_favorites_for_principal,
    list_reports as fetch_reports,
    remove_favorite_for_report,
    render_reports_csv,
    revoke_share_by_token,
    upsert_note_for_report,
)
from strategy_studio.domains.reports.queries import fetch_report_batch_detail, fetch_report_batches
from strategy_studio.api.deps import principal_key_or_default
from strategy_studio.application.use_cases.portfolio import build_portfolio_snapshot as portfolio_use_case_build_snapshot


router = APIRouter(tags=["reports"])


@router.get("/api/reports")
def get_reports(
    limit: int = 100,
    sort: str = "latest",
    order: str = "desc",
    search: str | None = None,
    favorite_only: bool = False,
    principal: str | None = None,
    symbol: str | None = None,
    interval: str | None = None,
    experiment_id: int | None = None,
) -> list[dict[str, object]]:
    # 子任务 4：扩 3 个过滤参数（symbol / interval / experiment_id），
    # 方便前端按"标的+周期"或"批量任务批次"过滤报告。``experiment_id``
    # 直接关联到子任务 3 的 StrategyExperiment。
    return fetch_reports(
        limit=limit,
        sort=sort,
        order=order,
        search=search,
        favorite_only=favorite_only,
        principal_key=principal,
        symbol=symbol,
        interval=interval,
        experiment_id=experiment_id,
    )


@router.get("/api/report-batches")
def get_report_batches(limit: int = 50) -> list[dict[str, object]]:
    return fetch_report_batches(limit=limit)


@router.get("/api/report-batches/{batch_id}")
def get_report_batch(batch_id: int) -> dict[str, object]:
    payload = fetch_report_batch_detail(batch_id)
    if payload is None:
        raise HTTPException(status_code=404, detail="合约池汇总报告不存在。")
    return payload


@router.get("/api/market-data/instruments/{symbol}/reports")
def get_symbol_reports(symbol: str, limit: int = 8) -> list[dict[str, object]]:
    return fetch_symbol_reports(symbol=symbol, limit=limit)


@router.get("/api/reports/export.csv")
def get_reports_csv(
    limit: int = 500,
    sort: str = "latest",
    order: str = "desc",
    search: str | None = None,
    favorite_only: bool = False,
    principal: str | None = None,
) -> Response:
    """按当前过滤条件导出报告库 CSV。"""

    reports = fetch_reports(
        limit=limit,
        sort=sort,
        order=order,
        search=search,
        favorite_only=favorite_only,
        principal_key=principal,
    )
    payload = render_reports_csv(reports=reports, principal_key=principal)
    return Response(
        content=payload,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="strategy-studio-reports.csv"',
        },
    )


@router.post("/api/reports/export.csv")
def post_reports_csv(request: ReportsExportRequestModel) -> Response:
    """按指定报告 ID 列表批量导出 CSV。"""

    reports: list[dict[str, object]] = []
    for report_id in request.ids:
        detail = fetch_report_detail(report_id)
        if detail is not None:
            reports.append(detail)
    if not reports:
        raise HTTPException(status_code=404, detail="指定的报告均不存在。")
    payload = render_reports_csv(reports=reports)
    return Response(
        content=payload,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="strategy-studio-reports.csv"',
        },
    )


@router.get("/api/reports/summary")
def get_reports_summary() -> dict[str, object]:
    return fetch_report_library_summary()


@router.get("/api/reports/{report_id}")
def get_report(report_id: int) -> dict[str, object]:
    payload = fetch_report_detail(report_id)
    if payload is None:
        raise HTTPException(status_code=404, detail="报告不存在。")
    return payload


@router.get("/api/reports/{report_id}/summary")
def get_report_summary(report_id: int) -> dict[str, object]:
    payload = fetch_report_initial_detail(report_id=report_id)
    if payload is None:
        raise HTTPException(status_code=404, detail="报告不存在。")
    return payload


@router.delete("/api/reports/{report_id}")
def delete_report_endpoint(report_id: int) -> dict[str, object]:
    result = delete_backtest_report(report_id=report_id)
    if result["status"] == "not_found":
        raise HTTPException(status_code=404, detail="报告不存在。")
    return result


@router.get("/api/reports/{report_id}/export.pdf")
def get_report_pdf(report_id: int) -> Response:
    """把单份报告渲染成 PDF 字节流。

    失败（报告不存在 / 渲染异常）一律 404 / 500，不写 ``report_artifacts_export``，
    由前端展示失败原因。产物路径由调用方按需写盘。
    """

    from strategy_studio.domains.reports.export_paths import build_export_path
    from strategy_studio.domains.reports.pdf_exports import render_report_pdf

    payload = fetch_report_detail(report_id)
    if payload is None:
        raise HTTPException(status_code=404, detail="报告不存在。")
    try:
        pdf_bytes = render_report_pdf(payload)
    except Exception as exc:
        logger.exception("报告 PDF 渲染失败 report_id=%s", report_id)
        raise HTTPException(status_code=500, detail=f"PDF 渲染失败：{exc}") from exc
    filename = f"report-{report_id}.pdf"
    headers = {
        "Content-Disposition": f'attachment; filename="{filename}"',
        "X-Export-Path": build_export_path(report_id, "pdf"),
    }
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers=headers,
    )


@router.get("/api/reports/{report_id}/export.csv")
def get_report_csv(report_id: int) -> Response:
    """把单份报告以 CSV 流式返回。

    CSV 分四段（meta / equity / trades / events），UTF-8 BOM 头便于 Excel
    直接打开。
    """

    from strategy_studio.domains.reports.export_paths import build_export_path
    from strategy_studio.domains.reports.csv_exports import render_report_csv_streaming

    payload = fetch_report_detail(report_id)
    if payload is None:
        raise HTTPException(status_code=404, detail="报告不存在。")
    filename = f"report-{report_id}.csv"
    headers = {
        "Content-Disposition": f'attachment; filename="{filename}"',
        "X-Export-Path": build_export_path(report_id, "csv"),
    }
    return StreamingResponse(
        render_report_csv_streaming(payload),
        media_type="text/csv; charset=utf-8",
        headers=headers,
    )


@router.post("/api/reports/{report_id}/share", response_model=ReportShareResponseModel)
def post_report_share(report_id: int, request: ReportShareRequestModel | None = None) -> dict[str, object]:
    """生成报告分享链接；返回 token 与公开 URL。

    TTL 默认 7 天，``ttl_seconds <= 0`` 自动回落到 7 天；超过 30 天的
    输入会被截断到 30 天。报告不存在返回 404。
    """

    ttl = request.ttl_seconds if request is not None else 7 * 24 * 3600
    try:
        return create_share_for_report(report_id=report_id, ttl_seconds=ttl)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/api/share/{share_token}")
def get_shared_report(share_token: str) -> dict[str, object]:
    """公共只读访问入口；返回与 ``/api/reports/{id}`` 同结构。

    无 auth：单租户本机部署的约定；doc 中已显式标注风险与未来迁移路径。
    """

    payload = fetch_shared_report(token=share_token)
    if payload is None:
        raise HTTPException(status_code=404, detail="分享链接无效或已过期。")
    return payload


@router.delete("/api/share/{share_token}")
def delete_shared_report(share_token: str) -> dict[str, object]:
    """撤销分享；只撤销当前 principal 创建的 token。"""

    revoked = revoke_share_by_token(token=share_token)
    if not revoked:
        raise HTTPException(status_code=404, detail="分享链接不存在或已撤销。")
    return {"status": "revoked", "token": share_token}


@router.get(
    "/api/principal/favorites",
    response_model=FavoriteListResponseModel,
)
def get_principal_favorites() -> dict[str, object]:
    """返回当前 principal 的收藏报告 id 列表。"""

    favorite_ids = list_favorites_for_principal()
    return {
        "principal_key": principal_key_or_default(),
        "favorite_report_ids": favorite_ids,
    }


@router.post(
    "/api/principal/favorites/{report_id}",
    response_model=FavoriteToggleResponseModel,
)
def post_principal_favorite(report_id: int) -> dict[str, object]:
    return add_favorite_for_report(report_id=report_id)


@router.delete(
    "/api/principal/favorites/{report_id}",
    response_model=FavoriteToggleResponseModel,
)
def delete_principal_favorite(report_id: int) -> dict[str, object]:
    return remove_favorite_for_report(report_id=report_id)


@router.get(
    "/api/reports/{report_id}/note",
    response_model=NoteResponseModel,
)
def get_report_note(report_id: int) -> dict[str, object]:
    return get_note_for_report(report_id=report_id)


@router.put(
    "/api/reports/{report_id}/note",
    response_model=NoteResponseModel,
)
def put_report_note(report_id: int, request: NoteUpsertModel) -> dict[str, object]:
    return upsert_note_for_report(report_id=report_id, body=request.body)


__all__ = ["router"]


@router.post("/api/principal/portfolio/snapshot")
def post_portfolio_snapshot(
    request: PortfolioSnapshotRequestModel | None = None,
) -> dict[str, object]:
    """顶栏资金条快照；缺失焦点报告时返回 ``source="default"`` 占位。"""

    focus_id = request.focus_report_id if request is not None else None
    return portfolio_use_case_build_snapshot(focus_report_id=focus_id)


def get_routers() -> tuple[APIRouter, ...]:
    return router,
