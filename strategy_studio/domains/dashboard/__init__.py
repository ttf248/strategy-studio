from __future__ import annotations

"""页面首屏和全局壳层使用的轻量快照服务。"""

from strategy_studio.core.cache import TTLCache
from strategy_studio.modules import get_active_module_graph, is_module_enabled
from strategy_studio.persistence.session import open_session
from strategy_studio.persistence.repositories.backtests import (
    list_backtest_jobs,
    list_reports,
)
from strategy_studio.domains.market_data.summary import (
    summarize_market_data_header, summarize_market_data_management_overview,
)
from strategy_studio.domains.dashboard.page_summary import (
    build_dashboard_header_summary, summarize_backtest_jobs, summarize_reports,
)


# 性能优化：ConsoleShell 顶栏每 4-20 秒轮询 ``/api/dashboard/snapshot``，原实现
# 每次都重开 session + 走 4 次聚合查询（backtest_coverages / streams / lists）。
# 加 6 秒 TTL 后，dashboard 路由 4s 轮询两次才有一次真正打 DB；非 dashboard 路由
# 已在前端禁用轮询，后端缓存主要起防并发击穿作用。
_dashboard_snapshot_cache = TTLCache(default_ttl_seconds=15.0)
_dashboard_snapshot_component_cache = TTLCache(default_ttl_seconds=20.0)


def warm_dashboard_snapshot_dependencies() -> None:
    """加载启用的首页依赖，供运行时预热。"""
    if is_module_enabled("backtests"):
        from strategy_studio.domains.backtests import service
    if is_module_enabled("reports"):
        from strategy_studio.domains.reports import queries


def invalidate_dashboard_snapshot_cache() -> None:
    """写路径（提交 / 删除任务 / 删除报告）完成后调用，强制下次读取走 DB。"""

    _dashboard_snapshot_cache.invalidate()
    _dashboard_snapshot_component_cache.invalidate()


def _lightweight_ingestion_job_rows(rows: list[dict[str, object]]) -> list[dict[str, object]]:
    """Dashboard 壳层只需要任务活动态，避免重复回传整包导入任务明细。"""

    projected: list[dict[str, object]] = []
    for row in rows:
        projected.append(
            {
                "id": row.get("id"),
                "job_type": row.get("job_type"),
                "status": row.get("status"),
                "target_symbol": row.get("target_symbol"),
                "target_symbol_set": row.get("target_symbol_set"),
                "interval": row.get("interval"),
                "requested_at": row.get("requested_at"),
                "completed_at": row.get("completed_at"),
                "error_message": row.get("error_message"),
            }
        )
    return projected


def fetch_dashboard_snapshot(*, job_limit: int = 8, report_limit: int = 8) -> dict[str, object]:
    """一次性返回总览页与壳层需要的轻量数据。

    首页原先分别请求行情 stats、任务列表和报告列表。这里统一读取行情首屏摘要、最近回测
    任务、最近行情导入任务和最近报告，降低首屏请求数与关系懒加载带来的查询抖动。

    子任务 2 优化：

    - ``backtest_summary`` / ``report_summary`` 改用
      ``stream_backtest_jobs_for_summary`` / ``stream_reports_for_summary``
      单次 SQL 投影，不再 ``list_backtest_jobs(limit=None)`` 全表加载 +
      ``serialize_backtest_job`` 全量序列化（含 selectinload reports 的 N+1
      抓取）。
    - ``jobs`` / ``reports`` 可见列表仅做一次有限切片。
    - 不再调用 ``list_recent_ingestion_jobs(limit=None)`` 全量拉导入任务；
      ``stats["recent_ingestion_jobs"]`` 已经是 30 条封顶的轻量数据，
      ``summarize_market_data_header`` 的入参里 ingestion_jobs 改为该切片，
      统计口径不变（活跃计数不依赖全量）。

    子任务 5 优化：

    - 行情 stats 不再走裸的 ``get_market_data_page_summary`` 仓储函数，
      改用 ``fetch_dashboard_market_data_summary`` 服务函数。服务层有 TTL 缓存，
      前端每 4s 轮询时同一缓存周期内直接命中内存。
    - Dashboard 只需摘要字段，覆盖读取使用窄投影并在服务层生成原有统计，
      不再构造完整覆盖字典后丢弃；运行时对账仍由服务函数按缓存周期触发。
    """
    graph = get_active_module_graph()
    normalized_job_limit = max(1, min(int(job_limit), 50))
    normalized_report_limit = max(1, min(int(report_limit), 50))
    # 性能优化：顶栏 dashboard snapshot 高频轮询，按 (job_limit, report_limit) 缓存 15 秒，
    # 避免每个轮询周期都重新打开 session + 跑 4 条聚合 SQL。
    cache_key = f"dashboard:snapshot:{graph.profile}:{graph.resolved_modules}:{normalized_job_limit}:{normalized_report_limit}"
    cached = _dashboard_snapshot_cache.get(cache_key)
    if cached is not None:
        return cached  # type: ignore[return-value]
    page_summary = {}
    if graph.is_enabled("market_data"):
        from strategy_studio.domains.market_data.service import fetch_dashboard_market_data_summary

        page_summary = fetch_dashboard_market_data_summary()
    market_data_summary = page_summary.get("header_summary") or {}
    macro_summary = market_data_summary.get("macro_summary") or {}
    management_overview = page_summary.get("management_overview") or {}
    recent_ingestion_jobs = list(page_summary.get("recent_ingestion_jobs") or [])
    jobs, reports = [], []
    backtest_summary, report_summary = summarize_backtest_jobs([]), summarize_reports([])
    if graph.is_enabled("backtests"):
        from strategy_studio.domains.backtests.service import fetch_backtest_summary, serialize_backtest_jobs

        def load_jobs():
            with open_session() as session:
                return serialize_backtest_jobs(list_backtest_jobs(session, limit=normalized_job_limit), session)

        jobs = _dashboard_snapshot_component_cache.cached(f"dashboard:jobs:{normalized_job_limit}", load_jobs, ttl_seconds=15.0)
        backtest_summary = fetch_backtest_summary()
    if graph.is_enabled("reports"):
        from strategy_studio.domains.reports.queries import fetch_report_library_summary, serialize_report_summary

        def load_reports():
            with open_session() as session:
                return [serialize_report_summary(report) for report in list_reports(session, limit=normalized_report_limit)]

        reports = _dashboard_snapshot_component_cache.cached(f"dashboard:reports:{normalized_report_limit}", load_reports, ttl_seconds=15.0)
        report_summary = fetch_report_library_summary()
    # dashboard / 顶栏不会消费完整 coverage 明细或 page_summary 里的重复
    # ingestion job 明细；真实页面只看统计数字、最近任务和最近报告。
    # 这里保留字段形状但裁掉不必要的大数组，避免把首屏快照放大到数百 KB。
    stats_payload = dict(page_summary)
    stats_payload["coverages"] = []
    stats_payload["backtest_coverages"] = []
    stats_payload["recent_ingestion_jobs"] = []
    snapshot = {
        "stats": {
            **stats_payload,
            "header_summary": market_data_summary,
            "management_overview": management_overview,
        },
        "jobs": jobs,
        "ingestion_jobs": _lightweight_ingestion_job_rows(recent_ingestion_jobs),
        "reports": reports,
        "header_summary": build_dashboard_header_summary(
            market_data_summary=market_data_summary,
            backtest_summary=backtest_summary,
            report_summary=report_summary,
        ),
    }
    _dashboard_snapshot_cache.set(cache_key, snapshot)
    return snapshot
