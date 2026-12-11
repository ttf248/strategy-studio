"""按启用能力预热首屏缓存。"""

from importlib import import_module
from loguru import logger

from strategy_studio.modules import ResolvedModuleGraph, get_active_module_graph, override_module_graph

_TASKS = (
    ("dashboard", "dashboard", "warm_dashboard_snapshot_dependencies", {}),
    ("market_data", "market_data.service", "fetch_market_data_page_summary", {}),
    ("backtests", "backtests.service", "fetch_backtest_summary", {}),
    ("reports", "reports.queries", "fetch_report_library_summary", {}),
    ("dashboard", "workbench", "fetch_workbench_snapshot", {
        "coverage_limit": 1, "job_limit": 12, "report_limit": 12, "template_limit": 1, "compact": True,
    }),
    ("dashboard", "dashboard", "fetch_dashboard_snapshot", {"job_limit": 8, "report_limit": 8}),
    ("dashboard", "dashboard", "fetch_dashboard_snapshot", {"job_limit": 12, "report_limit": 12}),
    ("market_data", "market_data.service", "fetch_market_tickers", {
        "market": "US", "interval": "1d", "lookback": 20, "page": 1, "page_size": 10,
    }),
    ("platform_ops", "platform_ops.health", "fetch_platform_status", {}),
)


def prewarm_runtime_caches(graph: ResolvedModuleGraph | None = None) -> None:
    graph = graph or get_active_module_graph()
    with override_module_graph(graph):
        for capability, module, name, kwargs in _TASKS:
            if not graph.is_enabled(capability) or capability == "market_data" and not graph.is_explicit(capability):
                continue
            try:
                loader = getattr(import_module(f"strategy_studio.domains.{module}"), name)
                loader(**kwargs)
            except Exception:
                logger.opt(exception=True).debug("运行时缓存预热跳过: {}", name)
