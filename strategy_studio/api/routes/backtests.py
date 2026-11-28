"""回测任务 / 实验 / 模板 路由。

子任务 0 从原 ``app.py`` 拆分而来；只搬路由装饰器，业务函数原样留在
``domains/*``。
"""

from __future__ import annotations

from dataclasses import fields
from typing import Any

from fastapi import APIRouter, HTTPException
from loguru import logger
from starlette.responses import StreamingResponse

from strategy_studio.api._http_errors import raise_http_from_exception
from strategy_studio.api._not_found import (
    fetch_experiment_or_404,
    fetch_job_or_404,
    fetch_template_or_404,
)
from strategy_studio.api.schemas import (
    BacktestBulkActionModel,
    BacktestBulkDeleteModel,
    BacktestRequestModel,
    MarketBacktestRequestModel,
    StrategyExperimentCreateModel,
    StrategyTemplateCreateModel,
    StrategyTemplateUpdateModel,
)
from strategy_studio.application.use_cases.backtests import (
    bulk_cancel_backtests,
    bulk_retry_backtests,
    cancel_backtest,
    delete_backtest_job_record,
    delete_backtest_jobs,
    fetch_backtest_summary,
    fetch_job,
    fetch_jobs,
    retry_backtest,
    submit_backtest,
    submit_market_backtest,
)
from strategy_studio.application.use_cases.experiments import (
    fetch_strategy_experiment_detail,
    fetch_strategy_experiments,
    submit_strategy_experiment,
)
from strategy_studio.application.use_cases.templates import (
    create_strategy_template_entry,
    delete_strategy_template_entry,
    fetch_template_report_context,
    get_strategy_template_detail,
    list_strategy_templates,
    list_template_revisions_entry,
    update_strategy_template_entry,
)
from strategy_studio.domains.backtests.experiments import (
    StrategyExperimentRunRequest,
)
from strategy_studio.domains.backtests.service import (
    BacktestRequest,
)


router = APIRouter(tags=["backtests"])


@router.post("/api/backtests")
def post_backtest(request: BacktestRequestModel) -> dict[str, object]:
    try:
        return submit_backtest(request=BacktestRequest(**request.model_dump()))
    except ValueError as exc:
        raise_http_from_exception(exc)


@router.post("/api/backtests/market")
def post_market_backtest(request: MarketBacktestRequestModel) -> dict[str, object]:
    """按市场或标的池批量提交回测，创建一个实验批次。"""
    try:
        return submit_market_backtest(**request.model_dump())
    except ValueError as exc:
        raise_http_from_exception(exc)


@router.get("/api/backtests")
def get_backtests(limit: int = 100) -> list[dict[str, object]]:
    return fetch_jobs(limit=limit)


@router.get("/api/backtests/summary")
def get_backtest_summary() -> dict[str, object]:
    return fetch_backtest_summary()


@router.post("/api/experiments")
def post_strategy_experiment(request: StrategyExperimentCreateModel) -> dict[str, object]:
    try:
        allowed_run_fields = {field.name for field in fields(StrategyExperimentRunRequest)}
        return submit_strategy_experiment(
            experiment_name=request.experiment_name,
            description=request.description,
            requested_by=request.requested_by,
            tags=request.tags,
            config=request.config,
            run_requests=[
                StrategyExperimentRunRequest(
                    **{
                        key: value
                        for key, value in item.model_dump().items()
                        if key in allowed_run_fields
                    }
                )
                for item in request.runs
            ],
        )
    except ValueError as exc:
        raise_http_from_exception(exc)


@router.get("/api/experiments")
def get_strategy_experiments(limit: int = 50) -> list[dict[str, object]]:
    return fetch_strategy_experiments(limit=limit)


@router.get("/api/experiments/{experiment_id}")
def get_strategy_experiment(experiment_id: int) -> dict[str, object]:
    return fetch_experiment_or_404(
        experiment_id=experiment_id,
        fetch_strategy_experiment_detail=fetch_strategy_experiment_detail,
    )


@router.get("/api/experiments/{experiment_id}/export.csv")
def get_experiment_export_csv(experiment_id: int) -> Any:
    """导出实验批次汇总 CSV。"""
    from strategy_studio.domains.reports.csv_exports import render_experiment_csv

    payload = fetch_strategy_experiment_detail(experiment_id=experiment_id)
    if payload is None:
        raise HTTPException(status_code=404, detail="策略实验不存在。")
    csv_bytes = render_experiment_csv(payload)
    return StreamingResponse(
        iter([csv_bytes]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="experiment_{experiment_id}.csv"'},
    )


@router.get("/api/experiments/{experiment_id}/export.pdf")
def get_experiment_export_pdf(experiment_id: int) -> Any:
    """导出实验批次 PDF 报告。"""
    from strategy_studio.domains.reports.pdf_exports import render_experiment_pdf

    payload = fetch_strategy_experiment_detail(experiment_id=experiment_id)
    if payload is None:
        raise HTTPException(status_code=404, detail="策略实验不存在。")
    try:
        pdf_bytes = render_experiment_pdf(payload)
    except Exception as exc:
        logger.error("实验 PDF 导出失败: experiment_id={} err={}", experiment_id, exc)
        raise HTTPException(status_code=500, detail=f"PDF 导出失败: {exc}") from exc
    return StreamingResponse(
        iter([pdf_bytes]),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="experiment_{experiment_id}.pdf"'},
    )


@router.post("/api/backtests/bulk-retry")
def post_backtest_bulk_retry(request: BacktestBulkActionModel) -> dict[str, object]:
    return bulk_retry_backtests(job_ids=request.job_ids)


@router.post("/api/backtests/bulk-cancel")
def post_backtest_bulk_cancel(request: BacktestBulkActionModel) -> dict[str, object]:
    return bulk_cancel_backtests(job_ids=request.job_ids)


@router.post("/api/backtests/bulk-delete")
def post_backtest_bulk_delete(request: BacktestBulkDeleteModel) -> dict[str, object]:
    return delete_backtest_jobs(
        job_ids=request.job_ids,
        force=request.force,
        delete_all=request.delete_all,
    )


@router.get("/api/backtests/{job_id}")
def get_backtest(job_id: int) -> dict[str, object]:
    return fetch_job_or_404(job_id=job_id, fetch_job=fetch_job)


@router.post("/api/backtests/{job_id}/retry")
def post_backtest_retry(job_id: int) -> dict[str, object]:
    result = retry_backtest(job_id=job_id)
    if result.get("queued_job_id") is None and result.get("job_id") == job_id:
        # retry_backtest 返回 queued_job_id=None 表示任务不存在
        job = fetch_job(job_id=job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="任务不存在。")
    return result


@router.post("/api/backtests/{job_id}/cancel")
def post_backtest_cancel(job_id: int) -> dict[str, object]:
    result = cancel_backtest(job_id=job_id)
    if result["status"] == "not_found":
        raise HTTPException(status_code=404, detail="任务不存在。")
    return result


@router.delete("/api/backtests/{job_id}")
def delete_backtest(job_id: int, force: bool = False) -> dict[str, object]:
    result = delete_backtest_job_record(job_id=job_id, force=force)
    if result["status"] == "not_found":
        raise HTTPException(status_code=404, detail="任务不存在。")
    if result["status"] == "active":
        raise HTTPException(status_code=409, detail="运行中或排队中的任务不能直接删除，请先取消。")
    return result


# --- 模板 ---------------------------------------------------------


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


__all__ = ["router"]
