"""行情数据域。

sync 负责提交与领取任务；job_lifecycle 管理取消、重试和回收，job_state
聚合父子状态，execution_context 唯一持有任务上下文。pipeline 编排周期，
yahoo_sync 下载与写入，targets 解析目标，download_window 计算下载窗口，
derivative_batches 管理派生分片。service 提供读取用例，universe_service
维护市场合约目录，adapters 封装外部数据渠道。
"""

from importlib import import_module

_EXPORTS = {
    "is_intraday_interval": ("strategy_studio.domains.market_data.adapters", "is_intraday_interval"),
    "INTRADAY_INTERVALS": ("strategy_studio.domains.market_data.adapters", "INTRADAY_INTERVALS"),
    "LotSizeRule": ("strategy_studio.domains.symbols.market_rules", "LotSizeRule"),
    "resolve_lot_size_rule": ("strategy_studio.domains.symbols.market_rules", "resolve_lot_size_rule"),
    "delete_market_data_symbols": ("strategy_studio.domains.market_data.service", "delete_market_data_symbols"),
    "delete_symbol_market_data": ("strategy_studio.domains.market_data.service", "delete_symbol_market_data"),
    "fetch_ingestion_job_detail": ("strategy_studio.domains.market_data.service", "fetch_ingestion_job_detail"),
    "fetch_market_data_chart_summary": ("strategy_studio.domains.market_data.service", "fetch_market_data_chart_summary"),
    "fetch_instrument_coverages": ("strategy_studio.domains.market_data.service", "fetch_instrument_coverages"),
    "fetch_instruments": ("strategy_studio.domains.market_data.service", "fetch_instruments"),
    "fetch_market_tickers": ("strategy_studio.domains.market_data.service", "fetch_market_tickers"),
    "fetch_market_data_overview": ("strategy_studio.domains.market_data.service", "fetch_market_data_overview"),
    "fetch_market_data_page_summary": ("strategy_studio.domains.market_data.service", "fetch_market_data_page_summary"),
    "fetch_market_data_stats": ("strategy_studio.domains.market_data.service", "fetch_market_data_stats"),
    "fetch_provider_series": ("strategy_studio.domains.market_data.service", "fetch_provider_series"),
    "fetch_price_bars": ("strategy_studio.domains.market_data.service", "fetch_price_bars"),
    "fetch_symbol_diagnostics": ("strategy_studio.domains.market_data.service", "fetch_symbol_diagnostics"),
    "fetch_sync_runs": ("strategy_studio.domains.market_data.service", "fetch_sync_runs"),
    "fetch_yahoo_symbol_lookup": ("strategy_studio.domains.market_data.service", "fetch_yahoo_symbol_lookup"),
    "SUPPORTED_SYNC_MARKETS": ("strategy_studio.domains.market_data.sync", "SUPPORTED_SYNC_MARKETS"),
    "enqueue_market_data_sync": ("strategy_studio.domains.market_data.sync", "enqueue_market_data_sync"),
    "enqueue_market_universe_refresh": ("strategy_studio.domains.market_data.sync", "enqueue_market_universe_refresh"),
    "enqueue_coverage_rebuild": ("strategy_studio.domains.market_data.sync", "enqueue_coverage_rebuild"),
    "enqueue_macro_sync": ("strategy_studio.domains.market_data.sync", "enqueue_macro_sync"),
    "execute_next_market_data_job": ("strategy_studio.domains.market_data.sync", "execute_next_market_data_job"),
    "fetch_market_data_sync_options": ("strategy_studio.domains.market_data.sync", "fetch_market_data_sync_options"),
    "sync_market_data": ("strategy_studio.domains.market_data.sync", "sync_market_data"),
    "MARKET_UNIVERSE_REFRESH_JOB_TYPE": ("strategy_studio.domains.market_data.sync", "MARKET_UNIVERSE_REFRESH_JOB_TYPE"),
    "COVERAGE_REBUILD_JOB_TYPE": ("strategy_studio.domains.market_data.sync", "COVERAGE_REBUILD_JOB_TYPE"),
    "cancel_market_data_ingestion_job": ("strategy_studio.domains.market_data.job_lifecycle", "cancel_market_data_ingestion_job"),
    "delete_market_data_ingestion_job_record": ("strategy_studio.domains.market_data.job_lifecycle", "delete_market_data_ingestion_job_record"),
    "delete_market_data_ingestion_jobs": ("strategy_studio.domains.market_data.job_lifecycle", "delete_market_data_ingestion_jobs"),
    "retry_market_data_ingestion_job": ("strategy_studio.domains.market_data.job_lifecycle", "retry_market_data_ingestion_job"),
    "reconcile_stale_market_data_runtime": ("strategy_studio.domains.market_data.job_lifecycle", "reconcile_stale_market_data_runtime"),
    "YAHOO_PIPELINE_INTERVALS": ("strategy_studio.domains.market_data.pipeline", "YAHOO_PIPELINE_INTERVALS"),
    "fetch_market_universe_count": ("strategy_studio.domains.market_data.universe_service", "count_market_universe_entries"),
    "fetch_market_universe_freshness": ("strategy_studio.domains.market_data.universe_service", "get_market_universe_freshness"),
    "fetch_all_market_freshness": ("strategy_studio.domains.market_data.universe_service", "list_all_market_freshness"),
    "fetch_market_universe_entries": ("strategy_studio.domains.market_data.universe_service", "list_market_universe_entries"),
    "run_market_universe_refresh": ("strategy_studio.domains.market_data.universe_service", "refresh_market_universe"),
}
__all__ = list(_EXPORTS)


def __getattr__(name: str):
    export = _EXPORTS.get(name)
    if export is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module, attribute = export
    return getattr(import_module(module), attribute)
