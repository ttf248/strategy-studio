"""行情数据域。

sync 负责提交与领取任务；job_lifecycle 管理取消、重试和回收，job_state
聚合父子状态，execution_context 唯一持有任务上下文。pipeline 编排周期，
yahoo_sync 下载与写入，targets 解析目标，download_window 计算下载窗口，
derivative_batches 管理派生分片。service 提供读取用例，universe_service
维护市场合约目录，adapters 封装外部数据渠道。
"""

from strategy_studio.domains.market_data.adapters import (
    is_intraday_interval as _is_intraday_interval,
    INTRADAY_INTERVALS as _INTRADAY_INTERVALS,
)
from strategy_studio.domains.symbols.market_rules import (
    LotSizeRule,
    resolve_lot_size_rule,
)
from strategy_studio.domains.market_data.service import (
    delete_market_data_symbols,
    delete_symbol_market_data,
    fetch_ingestion_job_detail,
    fetch_market_data_chart_summary,
    fetch_instrument_coverages,
    fetch_instruments,
    fetch_market_tickers,
    fetch_market_data_overview,
    fetch_market_data_page_summary,
    fetch_market_data_stats,
    fetch_provider_series,
    fetch_price_bars,
    fetch_symbol_diagnostics,
    fetch_sync_runs,
    fetch_yahoo_symbol_lookup,
)
from strategy_studio.domains.market_data.sync import SUPPORTED_SYNC_MARKETS, enqueue_market_data_sync, enqueue_market_universe_refresh, enqueue_coverage_rebuild, enqueue_macro_sync, execute_next_market_data_job, fetch_market_data_sync_options, sync_market_data, MARKET_UNIVERSE_REFRESH_JOB_TYPE, COVERAGE_REBUILD_JOB_TYPE
from strategy_studio.domains.market_data.job_lifecycle import cancel_market_data_ingestion_job, delete_market_data_ingestion_job_record, delete_market_data_ingestion_jobs, retry_market_data_ingestion_job, reconcile_stale_market_data_runtime
from strategy_studio.domains.market_data.pipeline import YAHOO_PIPELINE_INTERVALS
from strategy_studio.domains.market_data.universe_service import (
    count_market_universe_entries as fetch_market_universe_count,
    get_market_universe_freshness as fetch_market_universe_freshness,
    list_all_market_freshness as fetch_all_market_freshness,
    list_market_universe_entries as fetch_market_universe_entries,
    refresh_market_universe as run_market_universe_refresh,
)

# 兼容旧 services.market_data / services.market_universe 路径下的常量 / 调用点
is_intraday_interval = _is_intraday_interval
INTRADAY_INTERVALS = _INTRADAY_INTERVALS

__all__ = [
    "COVERAGE_REBUILD_JOB_TYPE",
    "INTRADAY_INTERVALS",
    "LotSizeRule",
    "MARKET_UNIVERSE_REFRESH_JOB_TYPE",
    "SUPPORTED_SYNC_MARKETS",
    "YAHOO_PIPELINE_INTERVALS",
    "cancel_market_data_ingestion_job",
    "count_market_universe_entries",
    "delete_market_data_ingestion_job_record",
    "delete_market_data_ingestion_jobs",
    "delete_market_data_symbols",
    "delete_symbol_market_data",
    "enqueue_coverage_rebuild",
    "enqueue_market_data_sync",
    "enqueue_market_universe_refresh",
    "execute_next_market_data_job",
    "fetch_all_market_freshness",
    "fetch_ingestion_job_detail",
    "fetch_instrument_coverages",
    "fetch_instruments",
    "fetch_market_data_chart_summary",
    "fetch_market_data_overview",
    "fetch_market_data_page_summary",
    "fetch_market_data_stats",
    "fetch_market_data_sync_options",
    "fetch_market_tickers",
    "fetch_market_universe_count",
    "fetch_market_universe_entries",
    "fetch_market_universe_freshness",
    "fetch_price_bars",
    "fetch_provider_series",
    "fetch_symbol_diagnostics",
    "fetch_sync_runs",
    "fetch_yahoo_symbol_lookup",
    "is_intraday_interval",
    "list_all_market_freshness",
    "reconcile_stale_market_data_runtime",
    "refresh_market_universe",
    "resolve_lot_size_rule",
    "retry_market_data_ingestion_job",
    "sync_market_data",
]
