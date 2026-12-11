from __future__ import annotations

"""研究工作台首屏聚合服务。"""

from strategy_studio.core.cache import TTLCache
from strategy_studio.persistence.session import open_session
from strategy_studio.persistence.repositories.backtests import (
    list_backtest_jobs,
    list_reports,
    stream_backtest_jobs_for_summary,
    stream_reports_for_summary,
)
from strategy_studio.persistence.repositories.market_data import (
    get_market_data_page_summary,
    list_backtest_coverages,
)
from strategy_studio.persistence.repositories.templates import list_strategy_templates as list_strategy_templates_repo
from strategy_studio.domains.market_data.summary import (
    summarize_market_data_header, summarize_market_data_management_overview,
)
from strategy_studio.domains.dashboard.page_summary import (
    build_dashboard_header_summary,
    summarize_backtest_jobs,
    summarize_reports,
)
from strategy_studio.modules import get_active_module_graph

_workbench_compact_snapshot_cache = TTLCache(default_ttl_seconds=10.0)


def _normalize_limit(value: int, *, default: int, upper_bound: int) -> int:
    """限制工作台聚合接口的返回体积，避免首屏误拉全量明细。"""

    try:
        normalized = int(value)
    except (TypeError, ValueError):
        normalized = default
    return max(1, min(normalized, upper_bound))


def fetch_workbench_snapshot(
    *,
    coverage_limit: int = 80,
    job_limit: int = 20,
    report_limit: int = 20,
    template_limit: int = 80,
    compact: bool = False,
) -> dict[str, object]:
    """返回单一研究工作台首屏需要的聚合数据。

    摘要读取与可见列表分开，任务、报告及启用模板均在查询中限制可见数量。
    完整模式复用行情服务的摘要缓存；compact 模式省略全量覆盖，快照缓存 10 秒。
    页面提交、删除、同步等动作走对应接口。本函数不改写数据库。
    """

    graph = get_active_module_graph()
    normalized_coverage_limit = _normalize_limit(coverage_limit, default=80, upper_bound=300)
    normalized_job_limit = _normalize_limit(job_limit, default=20, upper_bound=100)
    normalized_report_limit = _normalize_limit(report_limit, default=20, upper_bound=100)
    normalized_template_limit = _normalize_limit(template_limit, default=80, upper_bound=200)
    compact_cache_key = (
        f"compact:{graph.profile}:{graph.resolved_modules}:{normalized_coverage_limit}:{normalized_job_limit}:"
        f"{normalized_report_limit}:{normalized_template_limit}"
    )
    if compact:
        cached = _workbench_compact_snapshot_cache.get(compact_cache_key)
        if cached is not None:
            return cached  # type: ignore[return-value]

    with open_session() as session:
        if not graph.is_enabled("market_data"):
            page_summary = {
                "instrument_count": 0, "total_bars": 0, "backtest_instrument_count": 0,
                "backtest_total_bars": 0, "backtest_by_interval": [], "provider_summaries": [],
            }
            backtest_coverages = []
        elif compact:
            # 首页 / dashboard 的首屏只需要少量统计、任务和报告，不应先触发行情覆盖
            # 全量聚合。这里直接复用轻量 overview + provider/job 摘要，并把管理视图
            # 相关字段保持成同一响应形状。
            from strategy_studio.domains.market_data.service import fetch_optional_macro_chart_summary

            compact_summary = get_market_data_page_summary(session)
            compact_macro_summary = fetch_optional_macro_chart_summary()
            page_summary = {
                **compact_summary,
                "coverages": [],
                "header_summary": summarize_market_data_header(
                    overview=compact_summary,
                    provider_summaries=compact_summary.get("provider_summaries") or [],
                    ingestion_jobs=compact_summary.get("recent_ingestion_jobs") or [],
                    coverages=[],
                    macro_summary=compact_macro_summary,
                ),
                "management_overview": summarize_market_data_management_overview(
                    coverages=[],
                    market_universe_counts=[],
                    macro_summary=compact_macro_summary,
                ),
            }
            backtest_coverages: list[dict[str, object]] = []
        else:
            # 服务层 fetch_market_data_page_summary 已内置 5s TTL 缓存；它内部已经
            # 计算了 header_summary / management_overview / coverages，所以
            # workbench 这里直接复用其结果，避免重复触发 SQL 聚合。
            from strategy_studio.domains.market_data.service import (
                fetch_market_data_page_summary as cached_market_data_page_summary,
            )

            page_summary = cached_market_data_page_summary()
            backtest_coverages = list_backtest_coverages(session) if graph.is_enabled("backtests") else []

        header_market_summary = page_summary.get("header_summary") or {}
        management_overview = page_summary.get("management_overview") or {}
        all_coverages = page_summary.get("coverages") or []
        recent_ingestion_jobs = list(page_summary.get("recent_ingestion_jobs") or [])
        # 一次性投影出摘要所需的全部字段；与下方"可见列表"两次 SQL 互不重复。
        job_summary_rows = stream_backtest_jobs_for_summary(session) if graph.is_enabled("backtests") else []
        report_summary_rows = stream_reports_for_summary(session) if graph.is_enabled("reports") else []
        visible_jobs = []
        if graph.is_enabled("backtests"):
            from strategy_studio.domains.backtests.service import serialize_backtest_jobs

            visible_jobs = serialize_backtest_jobs(list_backtest_jobs(session, limit=normalized_job_limit), session)
        visible_reports = []
        if graph.is_enabled("reports"):
            from strategy_studio.domains.reports.queries import serialize_report_summary

            visible_reports = [
                serialize_report_summary(report) for report in list_reports(session, limit=normalized_report_limit)
            ]

        backtest_summary = summarize_backtest_jobs(job_summary_rows)
        report_summary = summarize_reports(report_summary_rows)

        templates = [
            {
                "id": template.id,
                "template_key": template.template_key,
                "template_name": template.template_name,
                "strategy_kind": template.strategy_kind,
                "interval": template.interval,
                "execution_profile": template.execution_profile,
                "validation_start": template.validation_start,
                "lookback_days": template.lookback_days,
                "validation_ratio": template.validation_ratio,
                "jobs": template.jobs,
                "execution_overrides_json": template.execution_overrides_json,
                "parameter_space_json": template.parameter_space_json,
                "description": template.description,
                "is_active": template.is_active,
                "is_default": template.is_default,
                "created_at": template.created_at.isoformat(sep=" "),
                "updated_at": template.updated_at.isoformat(sep=" "),
            }
            for template in list_strategy_templates_repo(
                session, active_only=True, limit=normalized_template_limit,
            )
        ] if graph.is_enabled("strategies") else []

        # 按工作台首屏实际消费裁剪列表；摘要由独立 stream_* 通道计算。
        coverages = all_coverages[:normalized_coverage_limit]
        backtest_coverages = backtest_coverages[:normalized_coverage_limit]

    # 策略能力不依赖数据库，放在 session 外组装即可。
    strategy_capabilities = []
    if graph.is_enabled("strategies"):
        from strategy_studio.domains.strategies.service import list_strategy_capabilities

        strategy_capabilities = list_strategy_capabilities()
    payload = {
        "stats": {
            **page_summary,
            "coverages": coverages,
            "backtest_coverages": backtest_coverages,
            "header_summary": header_market_summary,
            "management_overview": management_overview,
        },
        "coverages": coverages,
        "backtest_coverages": backtest_coverages,
        "ingestion_jobs": recent_ingestion_jobs,
        "jobs": visible_jobs,
        "backtest_summary": backtest_summary,
        "reports": visible_reports,
        "report_summary": report_summary,
        "templates": templates,
        "strategy_capabilities": strategy_capabilities,
        "header_summary": build_dashboard_header_summary(
            market_data_summary=header_market_summary,
            backtest_summary=backtest_summary,
            report_summary=report_summary,
        ),
    }
    if compact:
        _workbench_compact_snapshot_cache.set(compact_cache_key, payload)
    return payload


__all__ = ["fetch_workbench_snapshot"]
