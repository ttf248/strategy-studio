"""API 路由 ``fetch_X_or_404`` 共用 helper。

``api/routes/*.py`` 中反复出现 ``payload = fetch_X(...); if payload is
None: raise HTTPException(404, "X 不存在。")`` 的模式；本模块提供一系
列 keyword-only 包装 ``fetch_X_or_404(...)``：

- 当 ``payload is None`` 时抛出 404 + 中文详情；
- 否则返回 ``payload``。

调用方在 route 函数里用一行代替 4 行；如果以后想换 detail 文案，
改一处即可。
"""

from __future__ import annotations

from typing import Any, Callable, TypeVar

from fastapi import HTTPException


T = TypeVar("T")


def fetch_or_404(
    fetcher: Callable[[], T | None],
    *,
    detail: str,
) -> T:
    """``fetcher()`` 返回 ``None`` 时抛 404，否则返回结果。

    注意 ``fetcher`` 接受零参；调用方应在外层构造好参数后用
    ``lambda: f(...)`` 形式传入。
    """

    payload = fetcher()
    if payload is None:
        raise HTTPException(status_code=404, detail=detail)
    return payload


def fetch_job_or_404(*, job_id: int, fetch_job) -> dict[str, Any]:
    """``GET /api/backtests/{id}`` 共用：job 不存在时 404。"""

    return fetch_or_404(
        lambda: fetch_job(job_id=job_id),
        detail="任务不存在。",
    )


def fetch_report_or_404(*, report_id: int, fetch_report_detail) -> dict[str, Any]:
    """``GET /api/reports/{id}`` / ``GET /api/reports/{id}/export.*``
    共用：report 不存在时 404。"""

    return fetch_or_404(
        lambda: fetch_report_detail(report_id=report_id),
        detail="报告不存在。",
    )


def fetch_report_initial_or_404(*, report_id: int, fetch_report_initial_detail) -> dict[str, Any]:
    """``GET /api/reports/{id}/summary`` 共用：report 不存在时 404。"""

    return fetch_or_404(
        lambda: fetch_report_initial_detail(report_id=report_id),
        detail="报告不存在。",
    )


def fetch_template_or_404(*, template_id: int, get_strategy_template_detail) -> dict[str, Any]:
    """``GET /api/templates/{id}`` 共用：template 不存在时 404。"""

    return fetch_or_404(
        lambda: get_strategy_template_detail(template_id=template_id),
        detail="模板不存在。",
    )


def fetch_experiment_or_404(*, experiment_id: int, fetch_strategy_experiment_detail) -> dict[str, Any]:
    """``GET /api/experiments/{id}`` 共用：experiment 不存在时 404。"""

    return fetch_or_404(
        lambda: fetch_strategy_experiment_detail(experiment_id=experiment_id),
        detail="策略实验不存在。",
    )


def fetch_ingestion_job_or_404(*, job_id: int, fetch_ingestion_job_detail) -> dict[str, Any]:
    """``GET /api/market-data/ingestion-jobs/{id}`` 共用：job 不存在时 404。"""

    return fetch_or_404(
        lambda: fetch_ingestion_job_detail(job_id),
        detail="导入任务不存在。",
    )


def fetch_chart_summary_or_404(*, symbol: str, fetch_market_data_chart_summary) -> dict[str, Any]:
    """``GET /api/market-data/chart-summary`` 共用：symbol 无 K 线数据时 404。"""

    return fetch_or_404(
        lambda: fetch_market_data_chart_summary(symbol),
        detail="标的不存在或暂无 K 线数据。",
    )


__all__ = [
    "fetch_or_404",
    "fetch_job_or_404",
    "fetch_report_or_404",
    "fetch_report_initial_or_404",
    "fetch_template_or_404",
    "fetch_experiment_or_404",
    "fetch_ingestion_job_or_404",
    "fetch_chart_summary_or_404",
]
