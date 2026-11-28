"""后端宿主的首屏缓存预热；构造 HTTP 应用不执行数据库操作。"""
from loguru import logger


def prewarm_runtime_caches() -> None:
    """后台预热首屏常用快照，减少服务启动后的首个用户请求冷抖动。"""

    from strategy_studio.domains.dashboard import (
        fetch_dashboard_snapshot,
        warm_dashboard_snapshot_dependencies,
    )
    from strategy_studio.domains.backtests.service import (
        fetch_backtest_summary,
        fetch_report_library_summary,
    )
    from strategy_studio.domains.workbench import fetch_workbench_snapshot
    from strategy_studio.domains.market_data.service import (
        fetch_market_data_page_summary,
        fetch_market_tickers,
    )
    from strategy_studio.domains.platform_ops.health import fetch_platform_status

    prewarm_tasks = [
        ("dashboard_dependencies", warm_dashboard_snapshot_dependencies),
        ("market_data_page_summary", fetch_market_data_page_summary),
        ("backtests_summary", fetch_backtest_summary),
        ("reports_summary", fetch_report_library_summary),
        (
            "workbench_snapshot_compact",
            lambda: fetch_workbench_snapshot(
                coverage_limit=1,
                job_limit=12,
                report_limit=12,
                template_limit=1,
                compact=True,
            ),
        ),
        ("dashboard_snapshot_8_8", lambda: fetch_dashboard_snapshot(job_limit=8, report_limit=8)),
        ("dashboard_snapshot_12_12", lambda: fetch_dashboard_snapshot(job_limit=12, report_limit=12)),
        ("market_tickers_us", lambda: fetch_market_tickers(market="US", interval="1d", lookback=20, page=1, page_size=10)),
        ("platform_status", fetch_platform_status),
    ]
    for task_name, loader in prewarm_tasks:
        try:
            loader()
        except Exception:
            logger.opt(exception=True).debug("运行时缓存预热跳过: {}", task_name)
