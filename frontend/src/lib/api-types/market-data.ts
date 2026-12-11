

export type MarketCoverage = {
  symbol: string;
  name: string;
  exchange: string;
  interval: string;
  bar_count: number;
  start_time: string;
  end_time: string;
  last_ingested_at: string;
  market_data_provider?: string;
  market_data_adjustment_kind?: string;
  backtest_source_kind?: string;
};

export type MarketDataInstrument = {
  symbol: string;
  name: string;
  exchange: string;
  intervals: string[];
  last_end_time: string;
  aliases?: string[];
};

export type MarketDataTicker = {
  symbol: string;
  name: string;
  exchange: string;
  market: string;
  interval: string;
  latest_bar_time: string;
  open: number;
  high: number;
  low: number;
  close: number;
  previous_close: number | null;
  change_pct: number | null;
  latest_volume: number;
  avg_volume_20d: number;
  avg_turnover_20d: number | null;
  sample_size: number;
  lookback: number;
  last_ingested_at: string;
  intervals: string[];
};

export type MarketDataTickerListResponse = {
  items: MarketDataTicker[];
  total_count: number;
  page: number;
  page_size: number;
};

export type CountBucket = {
  key: string;
  count: number;
};

export type DataProfileBucket = {
  provider_key: string;
  adjustment_kind: string;
  source_kind: string;
  count: number;
};

export type MacroDataCategory = "fx" | "yield" | string;

export type MacroDataSummary = {
  series_count: number;
  point_count: number;
  fx_series_count: number;
  yield_series_count: number;
  latest_data_date: string;
  latest_ingested_at: string;
  missing_count: number;
  stale_count: number;
  status: string;
  category_counts: CountBucket[];
  source_counts: CountBucket[];
};

export type MarketDataIntervalHealth = {
  interval: string;
  symbol_count: number;
  bar_count: number;
  oldest_bar_date: string;
  latest_bar_date: string;
  freshness_floor_date: string;
  stale_after_days: number;
  is_stale: boolean;
  health: string;
  health_label: string;
};

export type MarketDataMarketBreakdown = {
  market: string;
  total_symbols: number;
  market_universe_symbol_count: number;
  with_kline_symbol_count: number;
  without_kline_symbol_count: number;
  daily_bar_count: number;
  minute_bar_counts: CountBucket[];
  oldest_bar_date: string;
  latest_bar_date: string;
  freshness_floor_date: string;
  stale_interval_count: number;
  health: string;
  health_label: string;
  interval_health: MarketDataIntervalHealth[];
};

export type MarketDataPriceSummary = {
  total_symbols: number;
  market_universe_symbol_count: number;
  with_kline_symbol_count: number;
  without_kline_symbol_count: number;
  daily_bar_count: number;
  minute_bar_counts: CountBucket[];
  oldest_bar_date: string;
  latest_bar_date: string;
  freshness_floor_date: string;
  stale_interval_count: number;
  health: string;
  health_label: string;
  interval_health: MarketDataIntervalHealth[];
  market_breakdown: MarketDataMarketBreakdown[];
};

export type MarketDataFreshnessPolicy = {
  interval_stale_thresholds: Array<{
    interval: string;
    stale_after_days: number;
  }>;
  default_intraday_stale_after_days: number;
};

export type MarketDataManagementOverview = {
  price_summary: MarketDataPriceSummary;
  macro_summary: MacroDataSummary & {
    health_label: string;
  };
  freshness_policy: MarketDataFreshnessPolicy;
};

export type MacroDataSeries = {
  id: number;
  series_key: string;
  series_code: string;
  series_name: string;
  region: string;
  category: MacroDataCategory;
  unit: string;
  frequency: string;
  source_key: string;
  source_symbol: string;
  source_url: string;
  is_active: boolean;
  last_data_date: string;
  last_ingested_at: string;
  point_count: number;
  metadata: Record<string, unknown>;
};

export type MacroDataPoint = {
  series_key: string;
  series_code?: string;
  series_name?: string;
  unit?: string;
  data_date: string;
  value: number;
  payload: Record<string, unknown>;
};

export type MacroDataPointSeries = {
  series_key: string;
  series_code: string;
  series_name: string;
  category: string;
  unit: string;
  points: MacroDataPoint[];
};

export type MacroDataChartSummary = MacroDataSummary & {
  series: MacroDataSeries[];
};

export type MarketDataProviderSummary = {
  provider_key: string;
  provider_name: string;
  provider_type: string;
  status: string;
  series_count: number;
  bars_count: number;
  intervals: string[];
  adjustment_kinds: string[];
  latest_bar_time: string;
  latest_ingestion_at: string;
  latest_ingestion_status: string;
  latest_ingestion_job_id: number | null;
};

export type MarketDataIngestionJob = {
  id: number;
  // 合约池 / 市场批量的父子关系：父任务 parent_job_id === null，
  // 子任务指向其所属父任务；前端同步历史据此把同批次子任务折叠到父任务卡片下。
  parent_job_id?: number | null;
  provider_key: string;
  provider_name: string;
  job_type: string;
  status: string;
  targets_total: number;
  targets_completed: number;
  rows_inserted: number;
  rows_updated: number;
  error_count: number;
  requested_at: string;
  completed_at: string;
  error_message: string;
  target_symbol: string;
  target_symbol_set?: string;
  interval: string;
  requested_via: string;
  // 同步模式：`single` 单周期请求 / `pipeline` Yahoo 工作流串行，
  // 具体周期由后端运行时配置文件决定。
  // 历史上由 yahoo_pipeline provider + job_type 前缀共同表达，现已独立成字段。
  workflow_type?: string;
  summary_json: Record<string, unknown>;
};

export type MarketDataHeaderSummary = {
  total_symbols: number;
  active_job_count: number;
  market_counts: CountBucket[];
  provider_counts: CountBucket[];
  job_status_counts: CountBucket[];
  job_type_counts: CountBucket[];
  data_profile_counts: DataProfileBucket[];
  latest_completed_at: string;
  macro_summary: MacroDataSummary;
};

export type MarketDataIngestionJobItem = {
  id: number;
  job_id: number;
  item_key: string;
  source_symbol: string;
  instrument_symbol: string;
  interval: string;
  stage: string;
  status: string;
  rows_inserted: number;
  rows_updated: number;
  error_message: string;
  details_json: Record<string, unknown>;
  instrument_id: number | null;
  series_id: number | null;
  started_at: string;
  completed_at: string;
};

export type MarketDataIngestionJobDetail = MarketDataIngestionJob & {
  started_at: string;
  target_scope_json: Record<string, unknown>;
  options_json: Record<string, unknown>;
  items: MarketDataIngestionJobItem[];
};

export type MarketDataSyncEnqueueResult = {
  provider: string;
  mode?: string;
  ingestion_job_id: number;
  status: string;
  target_symbol: string;
  interval: string;
  requested_via: string;
  market?: string;
  schedule_id?: string;
};

export type MarketDataSyncOptionItem = {
  key?: string;
  code?: string;
  label: string;
  symbol_count: number;
  market_code?: string;
  source_name?: string;
  source_date?: string | null;
  with_kline_symbol_count?: number;
  without_kline_symbol_count?: number;
  description?: string;
  is_default?: boolean;
  is_active?: boolean;
  is_managed?: boolean;
  index_provider?: string;
  source_url?: string;
  created_at?: string;
  updated_at?: string;
};

export type SymbolPoolOptions = {
  default_symbol_set: string;
  items: MarketDataSyncOptionItem[];
};

export type SymbolPoolMember = {
  id: number;
  symbol: string;
  source_symbol: string;
  name: string;
  market_code: string;
  exchange: string;
  rank: number;
  created_at: string;
  updated_at: string;
};

export type SymbolPoolVersion = MarketDataSyncOptionItem & {
  pool_key: string;
  version_date: string;
  source_date: string | null;
  is_latest: boolean;
};

export type SymbolPoolDetail = MarketDataSyncOptionItem & {
  key: string;
  pool_key: string;
  name: string;
  description: string;
  market_code: string;
  index_provider: string;
  source_name: string;
  source_url: string;
  source_date: string | null;
  version_date: string;
  is_active: boolean;
  is_managed: boolean;
  members: SymbolPoolMember[];
  versions: SymbolPoolVersion[];
};

export type SymbolPoolDeleteResult = {
  pool_key: string;
  deleted_member_count: number;
};

export type MarketUniverseFreshness = {
  market_code: string;
  count: number;
  refreshed_at: string | null;
  age_days: number | null;
  is_stale: boolean;
};

export type MarketUniverseEntry = {
  symbol: string;
  name: string;
  exchange: string;
  quote_type: string;
  rank: number;
  source?: string;
  refreshed_at?: string;
};

export type MarketUniverseListResponse = {
  market: string;
  freshness: MarketUniverseFreshness;
  entries: MarketUniverseEntry[];
};

export type MarketUniverseRefreshResult = {
  market_code: string;
  fetched: number;
  inserted: number;
  exchanges: Array<{ exchange: string; count: number }>;
  refreshed_at: string;
  duration_ms: number;
  // 服务层 freshness 守卫命中时 skipped=true，跳过了网络拉取；
  // 此时 inserted=0，前端应改用 freshness 字段更新 state。
  skipped?: boolean;
  freshness?: MarketUniverseFreshness;
  // 回写到 instruments.name 的合约数（仅占位名被改；0 = 无需改写）。
  // 入队（enqueue）路径不会立即返回此字段，job 跑完后会写进 summary_json.propagated。
  propagated?: number;
};

export type MarketUniverseRefreshEnqueueResult = {
  provider: string;
  job_type: string;
  ingestion_job_id: number;
  status: string;
  requested_via: string;
  market: string;
  force: boolean;
};

export type MarketDataSyncOptions = {
  default_symbol_set: string;
  default_interval: string;
  workflow_mode: "pipeline";
  runtime_config: {
    source: {
      label: string;
      node: "market_data_runtime";
      is_default: boolean;
    };
    download_intervals: string[];
    indicators: Array<{ key: string; display_name: string }>;
    signals: Array<{ key: string; display_name: string; parameters: Record<string, unknown> }>;
    include_short_segments: boolean;
  };
  available_markets: MarketDataSyncOptionItem[];
  available_symbol_sets: MarketDataSyncOptionItem[];
};

export type MacroDataBatchSyncResult = {
  ingestion_job_id: number;
  category: "fx" | "yield";
  series_keys: string[];
  status: string;
};

export type MarketDataDerivativeRecalculateResult = {
  ingestion_job_id: number;
  status: string;
  symbol: string;
  interval: string;
  provider: string;
  adjustment_kind: string;
};

export type SymbolLookupResult = {
  symbol: string | null;
  shortname: string;
  longname: string;
  exchange: string;
  exchange_display: string;
  quote_type: string;
  quote_type_display: string;
  score?: number | null;
};

export type MarketDataPriceBar = {
  symbol: string;
  interval: string;
  bar_time: string;
  open: number;
  high: number;
  low: number;
  close: number;
  adj_close: number;
  volume: number;
  source: string;
};

export type PeriodReturn = {
  symbol: string;
  price_basis: "adj_close";
  first_bar_date: string | null;
  last_bar_date: string | null;
  start_price: number | null;
  end_price: number | null;
  return_pct: number | null;
  status: "ok" | "unavailable";
  reason: string | null;
};

export type PeriodComparison = {
  symbol: string;
  benchmark_symbol: string;
  start_date: string;
  end_date: string;
  asset: PeriodReturn;
  benchmark: PeriodReturn;
  excess_return_pp: number | null;
  reason: string | null;
};

export type MarketDataChartInterval = {
  interval: string;
  bar_count: number;
  start_time: string;
  end_time: string;
  last_ingested_at: string;
  provider_key: string;
  provider_name: string;
  adjustment_kind: string;
  series_id: number;
};

export type MarketDataChartSummary = {
  symbol: string;
  instrument_name: string;
  exchange: string;
  asset_type: string;
  default_interval: string;
  intervals: MarketDataChartInterval[];
  latest_bar_time: string;
  latest_ingested_at: string;
};

export type MarketDataIndicatorDefinition = {
  key: string;
  display_name: string;
  category: string;
  layer: "price_overlay" | "sub_chart" | "table_only";
  default_parameters: Record<string, unknown>;
  output_fields: string[];
  warmup_bars: number;
  description: string;
  formula_version: string;
};

export type MarketDataIndicatorPoint = {
  series_id: number;
  indicator_key: string;
  parameter_hash: string;
  parameters: Record<string, unknown>;
  bar_time: string;
  values: Record<string, number | null>;
};

export type MarketDataIndicatorSeries = {
  symbol: string;
  interval: string;
  series_id: number;
  indicator_key: string;
  parameter_hash: string;
  parameters: Record<string, unknown>;
  points: MarketDataIndicatorPoint[];
};

export type MarketDataIndicatorBatchResult = {
  symbol: string;
  interval: string;
  provider: string;
  adjustment_kind: string;
  series: MarketDataIndicatorSeries[];
};

export type MarketDataSignalDefinition = {
  key: string;
  display_name: string;
  category: string;
  supported_intervals: string[];
  default_parameters: Record<string, unknown>;
  output_series: string[];
  event_types: string[];
  description: string;
  logic_summary: string;
  algorithm_basis: string;
  usage_notes: string;
  risk_notes: string;
  reference_notes: string;
};

export type MarketDataSignalPoint = {
  bar_time: string;
  value: number | null;
};

export type MarketDataSignalLineSeries = {
  name: string;
  field: string;
  points: MarketDataSignalPoint[];
};

export type MarketDataSignalEvent = {
  bar_time: string;
  event_type: "golden_cross" | "death_cross" | string;
  label: string;
  price: number | null;
  values: Record<string, number | null>;
};

export type MarketDataSignalSegment = {
  id: number;
  start_time: string;
  end_time: string | null;
  signal: number;
  start_price: number | null;
  end_price: number | null;
  since_ret: number | null;
  max_gain: number | null;
  max_time: string | null;
  signal_status: number;
  values: Record<string, number | null>;
};

export type MarketDataSignalState = {
  state: "bullish" | "bearish" | "neutral" | string;
  label: string;
  bar_time: string | null;
  values: Record<string, number | null>;
};

export type MarketDataSignalSeries = {
  signal_key: string;
  display_name: string;
  parameters: Record<string, unknown>;
  latest_state: MarketDataSignalState;
  series: MarketDataSignalLineSeries[];
  events: MarketDataSignalEvent[];
  segments: MarketDataSignalSegment[];
  warnings: string[];
};

export type MarketDataSignalBatchResult = {
  symbol: string;
  interval: string;
  provider: string;
  adjustment_kind: string;
  series: MarketDataSignalSeries[];
};

export type MarketDataJobActionResult = {
  job_id: number;
  status: string;
  changed: boolean;
};

export type MarketDataIngestionJobDeleteResult = {
  job_id: number;
  deleted: boolean;
  deleted_job_count: number;
  deleted_item_count: number;
  status: string;
  forced?: boolean;
};

export type MarketDataIngestionJobBulkDeleteItem = {
  job_id: number;
  deleted: boolean;
  deleted_job_count: number;
  deleted_item_count: number;
  status: string;
  forced: boolean;
};

export type MarketDataIngestionJobBulkDeleteResult = {
  requested_count: number;
  deleted_count: number;
  deleted_job_count: number;
  deleted_item_count: number;
  force: boolean;
  delete_all: boolean;
  status: string;
  results: MarketDataIngestionJobBulkDeleteItem[];
};

export type MarketDataBulkDeleteResult = {
  requested_count: number;
  deleted_count: number;
  series_deleted: number;
  bars_deleted: number;
  coverage_deleted: number;
  aliases_deleted: number;
  instrument_deleted_count: number;
  delete_all: boolean;
  status: string;
  results: MarketDataDeleteResult[];
};

export type MarketDataSeriesRow = {
  series_id: number;
  provider_key: string;
  provider_name: string;
  instrument_symbol: string;
  instrument_name: string;
  source_symbol: string;
  market: string;
  exchange: string;
  interval: string;
  adjustment_kind: string;
  session_type: string;
  price_type: string;
  bar_type: string;
  currency: string;
  timezone: string;
  bar_count: number;
  first_bar_time: string;
  last_bar_time: string;
  last_ingested_at: string;
  is_active: boolean;
  metadata_summary: {
    source_period: string;
  };
};

export type MarketDataSymbolDiagnostics = {
  symbol: string;
  instrument_name: string;
  exchange: string;
  summary: {
    series_count: number;
    recent_job_count: number;
  };
  series_rows: MarketDataSeriesRow[];
  recent_ingestion_jobs: MarketDataIngestionJob[];
};

export type MarketDataStats = {
  instrument_count: number;
  total_bars: number;
  by_interval: Array<{ interval: string; bar_count: number }>;
  coverages: MarketCoverage[];
  backtest_instrument_count: number;
  backtest_total_bars: number;
  backtest_by_interval: Array<{ interval: string; bar_count: number }>;
  backtest_coverages: MarketCoverage[];
  provider_summaries: MarketDataProviderSummary[];
  recent_ingestion_jobs: MarketDataIngestionJob[];
  recent_sync_runs: Array<Record<string, unknown>>;
};

export type MarketDataOverview = {
  instrument_count: number;
  total_bars: number;
  by_interval: Array<{ interval: string; bar_count: number }>;
  backtest_instrument_count: number;
  backtest_total_bars: number;
  backtest_by_interval: Array<{ interval: string; bar_count: number }>;
  recent_sync_runs: Array<Record<string, unknown>>;
};

export type MarketDataPageSummary = MarketDataOverview & {
  provider_summaries: MarketDataProviderSummary[];
  recent_ingestion_jobs: MarketDataIngestionJob[];
  header_summary: MarketDataHeaderSummary;
  management_overview: MarketDataManagementOverview;
};

export type MarketDataDeleteResult = {
  symbol: string;
  deleted: boolean;
  status: string;
  series_deleted: number;
  bars_deleted: number;
  coverage_deleted: number;
  aliases_deleted: number;
  instrument_deleted: boolean;
};

export type KlineContextResponse = {
  chart_summary: MarketDataChartSummary | null;
};

export type MacroWorkspaceResponse = {
  series: MacroDataSeries[];
  chart_summary: MacroDataChartSummary;
};
