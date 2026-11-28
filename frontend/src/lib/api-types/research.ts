import type { CountBucket, DataProfileBucket } from "./market-data";

export type BacktestJob = {
  id: number;
  status: string;
  job_type: string;
  request_payload: Record<string, unknown>;
  progress_pct: number;
  runtime_details: {
    stage_key?: string;
    stage_label?: string;
    stage_message?: string;
    current_step?: number;
    total_steps?: number;
    elapsed_seconds?: number | null;
    eta_seconds?: number | null;
    queue_position?: number;
    worker_name?: string;
    requested_parallelism?: number;
    effective_parallelism?: number;
    worker_concurrency?: number;
    max_optimization_workers?: number;
    resource_summary?: string;
    updated_at?: string;
  };
  submitted_at: string;
  started_at: string;
  completed_at: string;
  error_message: string;
  reports?: Array<{ id: number; report_name: string; strategy_kind: string; interval: string; backtest_mode?: string; signal_key?: string }>;
};

export type BacktestJobSummary = {
  total_count: number;
  active_count: number;
  completed_count: number;
  failed_count: number;
  status_counts: CountBucket[];
  type_counts: CountBucket[];
  market_counts: CountBucket[];
  interval_counts: CountBucket[];
  strategy_counts: CountBucket[];
  data_profile_counts: DataProfileBucket[];
  latest_submitted_at: string;
  latest_completed_at: string;
  latest_failed_at: string;
};

export type BacktestJobDeleteResult = {
  job_id: number;
  deleted: boolean;
  deleted_report_count: number;
  status: string;
  forced?: boolean;
};

export type BacktestJobBulkDeleteItem = {
  job_id: number;
  deleted: boolean;
  deleted_report_count: number;
  status: string;
  forced: boolean;
};

export type BacktestJobBulkDeleteResult = {
  requested_count: number;
  deleted_count: number;
  deleted_report_count: number;
  force: boolean;
  delete_all: boolean;
  status: string;
  results: BacktestJobBulkDeleteItem[];
};

export type TemplateReportContext = {
  id: number;
  symbol: string;
  interval: string;
  strategy_kind: string;
  report_name: string;
  created_at: string;
  // 保留存储值，页面延续 Number(value ?? 0) 的显示口径。
  validation_net_return_pct: unknown;
};

export type ReportSummary = {
  id: number;
  job_id: number;
  symbol: string;
  name: string;
  exchange: string;
  asset_type: string;
  interval: string;
  strategy_kind: string;
  backtest_mode: "strategy" | "signal" | string;
  signal_key: string;
  signal_parameter_hash: string;
  signal_display_name: string;
  entry_event_types: string[];
  exit_event_types: string[];
  report_name: string;
  dataset_start: string;
  dataset_end: string;
  validation_start: string;
  validation_end: string;
  created_at: string;
  market_data_provider: string;
  market_data_adjustment_kind: string;
  data_source_kind: string;
  data_source_label: string;
  summary_metrics: Record<string, Record<string, unknown>>;
};

export type ReportDetail = ReportSummary & {
  parameters: Record<string, unknown>;
  artifacts: Record<string, unknown>;
  equity_curve: Array<{ curve_time: string; equity: number; drawdown_pct: number; return_pct: number }>;
  trades: Array<{
    trade_time: string;
    side: string;
    price: number;
    quantity: number;
    amount: number;
    fee: number;
    slippage_cost: number;
    trade_type: string;
    note: string;
    pnl: number | null;
    cumulative_pnl: number | null;
    cumulative_return_pct: number | null;
    peak_equity_in_position?: number | null;
    trough_equity_in_position?: number | null;
    peak_return_pct_in_position?: number | null;
    trough_return_pct_in_position?: number | null;
    peak_bar_time_in_position?: string | null;
    trough_bar_time_in_position?: string | null;
    peak_floating_pnl?: number | null;
    [key: string]: unknown;
  }>;
  events: Array<Record<string, unknown>>;
  /**
   * 子任务 4：详情响应附带的窗口元信息列表。
   * - 单次回测场景：1 个元素，window_label = 主 report 自身。
   * - 滚动 / 合约池场景：N 个元素，按 validation_start 升序。
   */
  windows: CliReportWindow[];
  /** 子任务 4：所属实验 id。CLI 内存通道跑出来的 report 会挂实验。 */
  experiment_id: number | null;
};

export type CliReportWindow = {
  report_id: number;
  validation_start: string;
  validation_end: string;
  window_label: string;
  run_label?: string | null;
  buy_hold_return_pct: number | null;
  net_return_pct: number | null;
  excess_return_pct: number | null;
  annual_return_pct: number | null;
  max_drawdown_pct: number | null;
  sharpe_ratio: number | null;
  win_rate_pct: number | null;
  trade_count: number | null;
  peak_return_pct_in_window: number | null;
  trough_return_pct_in_window: number | null;
  peak_bar_time_in_window: string | null;
  trough_bar_time_in_window: string | null;
  window_regime?: string;
};

export type ReportBatchRun = {
  id: number;
  run_order: number;
  run_label: string;
  status: string;
  symbol: string;
  interval: string;
  strategy_kind: string;
  backtest_job_id: number | null;
  report_id: number | null;
  request_payload: Record<string, unknown>;
  result_summary: Record<string, Record<string, unknown>>;
  error_message: string;
  created_at: string;
  updated_at: string;
};

export type ReportBatch = {
  id: number;
  experiment_key: string;
  experiment_name: string;
  experiment_kind: string;
  symbol_pool_key: string;
  is_library_visible: boolean;
  status: string;
  description: string;
  tags: string[];
  config: Record<string, unknown>;
  summary: {
    run_count: number;
    status_counts: Record<string, number>;
    report_ids: number[];
  };
  metrics: {
    completed_count: number;
    average_return_pct: number;
    positive_count: number;
    best_return_pct: number;
    worst_return_pct: number;
    average_drawdown_pct: number;
  };
  created_at: string;
  updated_at: string;
  runs: ReportBatchRun[];
};

export type ReportLibrarySummary = {
  total_count: number;
  positive_count: number;
  market_counts: CountBucket[];
  asset_type_counts: CountBucket[];
  interval_counts: CountBucket[];
  strategy_counts: CountBucket[];
  data_profile_counts: DataProfileBucket[];
  latest_created_at: string;
};

export type ReportDeleteResult = {
  report_id: number;
  job_id: number | null;
  deleted: boolean;
  status: string;
};

export type ReportShareRequest = {
  ttl_seconds?: number;
};

export type ReportShareResult = {
  token: string;
  url: string;
  expires_at: string;
  revoked_at: string | null;
};

export type FavoriteListResult = {
  principal_key: string;
  favorite_report_ids: number[];
};

export type FavoriteToggleResult = {
  principal_key: string;
  report_id: number;
  favorited: boolean;
};

export type NoteContent = {
  principal_key: string;
  report_id: number;
  body: string;
  updated_at: string;
};

export type NoteUpsertRequest = {
  body: string;
};

export type TemplateRevision = {
  id: number;
  template_id: number;
  version: number;
  snapshot_json: Record<string, unknown>;
  change_summary: string;
  created_by: string;
  created_at: string;
};

export type TemplateDeleteResult = {
  status: "deleted" | "not_found" | "conflict";
  template_id: number;
  template_key?: string;
  reason?: string;
  report_count?: number;
};

export type StrategyTemplate = {
  id: number;
  template_key: string;
  template_name: string;
  strategy_kind: string;
  interval: string;
  execution_profile: string;
  validation_start: string;
  validation_end?: string;
  lookback_days: number | null;
  validation_ratio: number | null;
  jobs: number;
  execution_overrides_json: Record<string, unknown>;
  parameter_space_json: Record<string, unknown>;
  description: string;
  is_active: boolean;
  is_default: boolean;
  created_at: string;
  updated_at: string;
};

export type StrategyCapability = {
  strategy_kind: string;
  display_name: string;
  supported_intervals: string[];
  default_interval: string;
  interval_mode: "single" | "multi" | "intraday_family";
};
