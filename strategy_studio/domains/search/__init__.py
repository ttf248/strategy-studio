from __future__ import annotations

"""平台服务端全文检索服务。

聚合 5 类集合（报告 / 模板 / 回测任务 / 标的 / 宏观序列），按 ``q`` 做
``ILIKE`` 模糊匹配；空查询时返回最近活跃的报告与默认模板，避免空结果
页面完全空白。``limit`` 默认 40 / 类，超过按类别截断。

设计取舍：
- 不引入 ``tsvector`` / pg_trgm，避免 PostgreSQL 扩展依赖；
- 不在 ``BacktestReport.parameters_json`` 上做全文检索（JSONB 模糊代价大），
  只匹配 ``report_name`` / ``instrument.symbol`` / ``strategy_kind`` 三列；
- ``q`` 长度 0 / 全部空白时调用方应走 ``fetch_default_search_payload``，避免
  在 ``LIKE '%%'`` 上浪费 IO。
"""

from typing import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from strategy_studio.modules import is_module_enabled
from strategy_studio.persistence.models import (
    BacktestJob,
    BacktestReport,
    Instrument,
    MacroDataSeries,
    StrategyParameterTemplate,
)
from strategy_studio.persistence.session import open_session


SEARCH_CATEGORIES = ("reports", "templates", "jobs", "instruments", "macro_series")
PER_CATEGORY_LIMIT = 40
DEFAULT_LIMIT = 40
MIN_LIMIT = 1
MAX_LIMIT = 200


def _normalize_limit(limit: int | None) -> int:
    if limit is None or limit < MIN_LIMIT:
        return DEFAULT_LIMIT
    if limit > MAX_LIMIT:
        return MAX_LIMIT
    return int(limit)


def _normalize_q(q: str | None) -> str:
    if not q:
        return ""
    return q.strip()


def search(q: str | None = None, limit: int | None = None) -> dict[str, object]:
    """跨集合聚合检索；返回 ``{q, limit, categories: {<name>: [...]}}``。"""

    query = _normalize_q(q)
    per_limit = _normalize_limit(limit)

    with open_session() as session:
        if query:
            payload = _search_with_query(session, query, per_limit)
        else:
            payload = _search_default(session, per_limit)

    payload["q"] = query
    payload["limit"] = per_limit
    return payload


def _search_with_query(session: Session, query: str, per_limit: int) -> dict[str, object]:
    pattern = f"%{query}%"

    # 报告
    report_rows = session.scalars(
        select(BacktestReport)
        .where(
            (BacktestReport.report_name.ilike(pattern))
            | (BacktestReport.strategy_kind.ilike(pattern))
            | (BacktestReport.interval.ilike(pattern))
        )
        .order_by(BacktestReport.created_at.desc())
        .limit(per_limit)
    ).all() if is_module_enabled("reports") else []
    reports = [
        {
            "id": row.id,
            "name": row.report_name,
            "symbol": row.instrument.symbol if row.instrument else "",
            "interval": row.interval,
            "strategy_kind": row.strategy_kind,
            "created_at": row.created_at.isoformat(sep=" "),
            "href": f"/reports/{row.id}",
        }
        for row in report_rows
    ]

    # 模板
    template_rows = session.scalars(
        select(StrategyParameterTemplate)
        .where(
            (StrategyParameterTemplate.template_name.ilike(pattern))
            | (StrategyParameterTemplate.template_key.ilike(pattern))
            | (StrategyParameterTemplate.description.ilike(pattern))
            | (StrategyParameterTemplate.strategy_kind.ilike(pattern))
        )
        .order_by(StrategyParameterTemplate.template_name)
        .limit(per_limit)
    ).all() if is_module_enabled("strategies") else []
    templates = [
        {
            "id": row.id,
            "name": row.template_name,
            "template_key": row.template_key,
            "strategy_kind": row.strategy_kind,
            "interval": row.interval,
            "is_active": row.is_active,
            "is_default": row.is_default,
            "href": "/templates",
        }
        for row in template_rows
    ]

    # 回测任务（按 job_type 或 status 模糊匹配；不带报告语义）
    job_rows = session.scalars(
        select(BacktestJob)
        .where(
            (BacktestJob.job_type.ilike(pattern))
            | (BacktestJob.status.ilike(pattern))
        )
        .order_by(BacktestJob.submitted_at.desc())
        .limit(per_limit)
    ).all() if is_module_enabled("backtests") else []
    jobs = [
        {
            "id": row.id,
            "job_type": row.job_type,
            "status": row.status,
            "submitted_at": row.submitted_at.isoformat(sep=" "),
            "href": "/backtests",
        }
        for row in job_rows
    ]

    # 标的（按 symbol / name）
    instrument_rows = session.scalars(
        select(Instrument)
        .where(
            (Instrument.symbol.ilike(pattern))
            | (Instrument.name.ilike(pattern))
            | (Instrument.exchange.ilike(pattern))
        )
        .order_by(Instrument.symbol)
        .limit(per_limit)
    ).all() if is_module_enabled("market_data") else []
    instruments = [
        {
            "id": row.id,
            "symbol": row.symbol,
            "name": row.name,
            "exchange": row.exchange,
            "asset_type": row.asset_type,
            "href": f"/market-data/kline?symbol={row.symbol}",
        }
        for row in instrument_rows
    ]

    # 宏观序列
    macro_rows = session.scalars(
        select(MacroDataSeries)
        .where(
            (MacroDataSeries.series_key.ilike(pattern))
            | (MacroDataSeries.series_name.ilike(pattern))
            | (MacroDataSeries.category.ilike(pattern))
        )
        .order_by(MacroDataSeries.series_key)
        .limit(per_limit)
    ).all() if is_module_enabled("macro_data") else []
    macro_series = [
        {
            "id": row.id,
            "series_key": row.series_key,
            "series_name": row.series_name,
            "category": row.category,
            "unit": row.unit,
            "href": f"/market-data/kline?view=macro&macro={row.series_key}",
        }
        for row in macro_rows
    ]

    return {
        "categories": {
            "reports": reports,
            "templates": templates,
            "jobs": jobs,
            "instruments": instruments,
            "macro_series": macro_series,
        }
    }


def _search_default(session: Session, per_limit: int) -> dict[str, object]:
    """空查询时返回最近活跃的若干报告 + 默认模板，避免空页面。"""

    recent_reports = session.scalars(
        select(BacktestReport).order_by(BacktestReport.created_at.desc()).limit(5)
    ).all() if is_module_enabled("reports") else []
    default_templates = session.scalars(
        select(StrategyParameterTemplate)
        .where(StrategyParameterTemplate.is_default.is_(True))
        .order_by(StrategyParameterTemplate.strategy_kind, StrategyParameterTemplate.interval)
        .limit(3)
    ).all() if is_module_enabled("strategies") else []

    reports = [
        {
            "id": row.id,
            "name": row.report_name,
            "symbol": row.instrument.symbol if row.instrument else "",
            "interval": row.interval,
            "strategy_kind": row.strategy_kind,
            "created_at": row.created_at.isoformat(sep=" "),
            "href": f"/reports/{row.id}",
        }
        for row in recent_reports
    ]
    templates = [
        {
            "id": row.id,
            "name": row.template_name,
            "template_key": row.template_key,
            "strategy_kind": row.strategy_kind,
            "interval": row.interval,
            "is_active": row.is_active,
            "is_default": row.is_default,
            "href": "/templates",
        }
        for row in default_templates
    ]

    return {
        "categories": {
            "reports": reports,
            "templates": templates,
            "jobs": [],
            "instruments": [],
            "macro_series": [],
        }
    }


def iter_categories(payload: dict[str, object]) -> Iterable[tuple[str, list[dict[str, object]]]]:
    """遍历 ``payload.categories`` 的稳定顺序；用于前端渲染顺序控制。"""

    categories = payload.get("categories") or {}
    for key in SEARCH_CATEGORIES:
        items = categories.get(key) or []
        yield key, list(items)