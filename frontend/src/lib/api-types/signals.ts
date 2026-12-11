import type { MarketDataPriceBar } from "./market-data";

export type RecentSignalEvent = {
  event_id: number;
  series_id?: number;
  symbol: string;
  name: string;
  market: string;
  market_label: string;
  signal_key: string;
  signal_label: string;
  event_type: string;
  signal_date: string;
  first_signal_date?: string;
  last_signal_date?: string;
  event_price: number | null;
  first_entry_price?: number | null;
  last_exit_price?: number | null;
  latest_date: string;
  latest_close: number | null;
  return_pct: number | null;
  direction_return_pct: number | null;
  is_direction_win: boolean;
  direction: "buy" | "sell" | string;
  direction_label: string;
  event_count?: number;
  trade_count?: number;
  closed_trade_count?: number;
  open_position?: boolean;
  events?: Array<{
    event_id: number;
    event_type: string;
    signal_date: string;
    price: number | null;
    direction: "buy" | "sell" | string;
  }>;
  report_id: number | null;
};

export type SignalSegmentMetricCalculation = {
  start_time: string;
  end_time?: string;
  extreme_time?: string;
  start_price: number | null;
  end_price?: number | null;
  extreme_price?: number | null;
  result: number | null;
};

export type SignalSegmentCalculationDetails = {
  price_basis: string;
  intraday_price_basis: string;
  direction_multiplier: 1 | -1;
  interval_return: SignalSegmentMetricCalculation | null;
  max_gain: SignalSegmentMetricCalculation | null;
  max_drawdown: SignalSegmentMetricCalculation | null;
};

export type RecentSignalSegment = {
  segment_id: number;
  series_id: number;
  symbol: string;
  name: string;
  market: string;
  market_label: string;
  currency?: string;
  interval: string;
  signal_key: string;
  signal_label: string;
  parameter_hash: string;
  signal: number;
  direction: "buy" | "sell" | string;
  direction_label: string;
  signal_status: number;
  status_label: string;
  start_time: string;
  end_time: string;
  start_price: number | null;
  end_price: number | null;
  since_ret: number | null;
  direction_return: number | null;
  is_win: boolean;
  max_gain: number | null;
  max_time: string;
  max_drawdown: number | null;
  max_drawdown_time: string;
  holding_days: number | null;
  entry_event_type: string;
  latest_date: string;
  latest_close: number | null;
  benchmark_return?: number | null;
  /** 百分点；direction_return 和 benchmark.returnPct 使用小数收益。 */
  excess_return_pp?: number | null;
  benchmark?: {
    symbol?: string;
    price_basis?: "adj_close";
    firstBarDate?: string | null;
    lastBarDate?: string | null;
    status?: "ok" | "unavailable";
    reason?: string | null;
    startDate: string;
    endDate: string;
    startPrice: number | null;
    endPrice: number | null;
    returnPct: number | null;
  };
  calculation_details: SignalSegmentCalculationDetails | null;
  values: Record<string, number | null>;
};

export type SignalSegmentDirection = "all" | "buy" | "sell";

export type SignalSegmentFilterPayload = {
  benchmark_symbol?: string;
  days?: number | null;
  start_year?: number | null;
  end_year?: number | null;
  // 日期窗口（YYYY-MM-DD），精度到日；服务层会让 start_date / end_date
  // 优先于 start_year / end_year。两套字段并存，新字段给 signals 工具栏滑块用。
  start_date?: string | null;
  end_date?: string | null;
  signal_key?: string | null;
  market?: string | null;
  symbol_pool?: string | null;
  symbol?: string | null;
  closed?: boolean | null;
  direction?: SignalSegmentDirection | null;
  sort_by?: string | null;
  sort_order?: "asc" | "desc" | null;
  min_holding_days?: number | null;
  max_holding_days?: number | null;
  min_direction_return?: number | null;
  max_direction_return?: number | null;
  // 窗口内 symbol 合约胜率下限（百分比口径 0-100），与 sortby ``win_rate:desc``
  // 同源——在当前筛选窗口聚合每个 symbol 的 win_rate_pct 后二次过滤 items。
  min_win_rate?: number | null;
  // 当前窗口内同一 symbol 的信号出现次数下限（即 signal segment 数量）。
  min_signal_count?: number | null;
  event_type?: string | null;
  capital_limits?: Record<string, number> | null;
};

export type SignalSegmentFilterPreset = {
  id: number;
  name: string;
  scope: string;
  payload: SignalSegmentFilterPayload;
  created_at: string;
  updated_at: string;
};

export type SignalSegmentAssetDeltaBucket = {
  segment_count: number;
  invested_amount: number;
  exit_or_mark_amount: number;
  delta_amount: number;
};

export type SignalSegmentMinimumCapitalBucket = {
  segment_count: number;
  minimum_capital: number;
  gross_buy_amount: number;
  gross_sell_amount: number;
  open_position_cost: number;
  return_pct?: number | null;
  annualized_return_pct?: number | null;
  annualization_days?: number | null;
  annualized_by_year?: SignalSegmentAnnualizedReturnYear[];
};

export type SignalSegmentAnnualizedReturnYear = {
  year: number;
  days: number;
  segment_count: number;
  delta_amount: number;
  minimum_capital: number;
  annualized_return_pct: number | null;
};

export type SignalSegmentGroupSummary = {
  segment_count: number;
  closed_count: number;
  open_count: number;
  evaluable_count?: number;
  win_count: number;
  loss_count?: number;
  win_rate_pct: number | null;
  avg_direction_return: number | null;
  annualized_direction_return?: number | null;
  best_direction_return?: number | null;
  worst_direction_return?: number | null;
  sum_positive_return?: number | null;
  sum_negative_return?: number | null;
  avg_win_return?: number | null;
  avg_loss_return?: number | null;
  expectancy: number | null;
  profit_factor: number | null;
  asset_delta_by_currency?: Record<string, SignalSegmentAssetDeltaBucket>;
  minimum_capital_by_currency?: Record<string, SignalSegmentMinimumCapitalBucket>;
  avg_holding_days?: number | null;
  avg_max_gain?: number | null;
  avg_max_drawdown?: number | null;
};

export type SignalSegmentSymbolExtremumDetail = {
  segment_id: number | null;
  symbol: string;
  name: string;
  market: string;
  market_label: string;
  signal_key: string;
  signal_label: string;
  direction: "buy" | "sell" | string | null;
  direction_label: string | null;
  signal_status: number | null;
  status_label: string | null;
  start_time: string | null;
  end_time: string | null;
  holding_days: number | null;
  direction_return: number | null;
  max_gain: number | null;
  max_time: string | null;
  max_drawdown: number | null;
  max_drawdown_time: string | null;
  entry_event_type: string | null;
};

export type SignalSegmentSymbolSummary = SignalSegmentGroupSummary & {
  symbol: string;
  name: string;
  market: string;
  market_label: string;
  first_segment_start_time?: string | null;
  latest_segment_start_time: string | null;
  latest_segment_end_time: string | null;
  latest_signal_status: number | null;
  latest_direction: "buy" | "sell" | string | null;
  latest_direction_label: string | null;
  latest_entry_event_type: string | null;
  asset_delta_amount?: number | null;
  asset_delta_currency?: string | null;
  best_segment?: SignalSegmentSymbolExtremumDetail | null;
  worst_segment?: SignalSegmentSymbolExtremumDetail | null;
};

export type SignalSegmentCountByYear = {
  year: number;
  count: number;
};

export type SignalSegmentSummary = {
  segment_count: number;
  closed_count: number;
  open_count: number;
  evaluable_count: number;
  win_count: number;
  loss_count?: number;
  win_rate_pct: number | null;
  avg_direction_return: number | null;
  annualized_direction_return?: number | null;
  best_direction_return: number | null;
  worst_direction_return: number | null;
  sum_positive_return?: number | null;
  sum_negative_return?: number | null;
  avg_win_return?: number | null;
  avg_loss_return?: number | null;
  expectancy?: number | null;
  profit_factor?: number | null;
  asset_delta_by_currency?: Record<string, SignalSegmentAssetDeltaBucket>;
  minimum_capital_by_currency?: Record<string, SignalSegmentMinimumCapitalBucket>;
  avg_holding_days?: number | null;
  segment_count_by_year?: SignalSegmentCountByYear[];
  asset_delta_amount?: number | null;
  asset_delta_currency?: string | null;
  by_signal_key?: Record<string, SignalSegmentGroupSummary>;
  by_market?: Record<string, SignalSegmentGroupSummary>;
  by_symbol?: Record<string, SignalSegmentSymbolSummary>;
};

export type SignalEquityPointExit = {
  segment_id: number;
  symbol: string;
  name: string;
  direction: "buy" | "sell" | string;
  direction_label: string;
  start_time: string;
  end_time: string;
  start_price: number | null;
  end_price: number | null;
  holding_days: number | null;
  since_ret: number | null;
  direction_return: number | null;
  delta_amount: number;
  currency?: string | null;
};

export type SignalEquityPointEntry = {
  segment_id: number;
  symbol: string;
  name: string;
  direction: "buy" | "sell" | string;
  direction_label: string;
  start_time: string;
  start_price: number | null;
  holding_days: number | null;
  since_ret: number | null;
  currency?: string | null;
};

export type SignalEquityOpenPosition = {
  segment_id: number;
  symbol: string;
  name: string;
  direction: "buy" | "sell" | string;
  direction_label: string;
  start_time: string;
  latest_date: string;
  holding_days: number | null;
  start_price: number | null;
  mark_price: number | null;
  mark_source: "end_price" | "latest_close" | string;
  since_ret: number | null;
  unrealized_amount: number | null;
  currency?: string | null;
};

export type SignalTradeRecord = {
  entry_time: string;
  exit_time: string;
  symbol: string;
  name: string;
  direction: string;
  direction_label: string;
  direction_return: number;
  delta_amount?: number | null;
  currency?: string | null;
};

export type SignalEquityPoint = {
  time: string;
  equity_returns: Record<string, number>;
  equity_amounts?: Record<string, number> | null;
  exits_here?: SignalEquityPointExit[] | null;
  entries_here?: SignalEquityPointEntry[] | null;
  // 长区间降采样后：entries_here/exits_here 是按时间桶截断的样本，
  // 下列计数字段给出该桶的真实总数（热力图口径的 buy/sell 已按方向归并）。
  entries_count?: number | null;
  exits_count?: number | null;
  buy_count?: number | null;
  sell_count?: number | null;
};

export type CapitalExcludedBucket = {
  excluded_count: number;
  excluded_delta_amount: number;
};

export type RecentSegmentBaseResponse = {
  days: number;
  start_year?: number | null;
  end_year?: number | null;
  start_date?: string | null;
  end_date?: string | null;
  window_mode?: "date_range" | "year_range" | "rolling_days" | string;
  direction?: SignalSegmentDirection | null;
};

export type RecentSegmentListResponse = RecentSegmentBaseResponse & {
  count: number;
  total: number;
  page: number;
  page_size: number;
  pages: number;
  items: RecentSignalSegment[];
  sort_by?: string;
  sort_order?: string;
  signal_options?: { key: string; label: string }[];
  market_options?: { key: string; label: string }[];
  symbol_pool_options?: {
    key: string;
    label: string;
    symbol_count?: number;
    market_code?: string;
    is_default?: boolean;
  }[];
  presets?: SignalSegmentFilterPreset[];
  event_type_options?: { key: string; label: string }[];
  page_symbol_summaries?: Record<string, SignalSegmentSymbolSummary>;
};

export type SignalSegmentSummaryPayload = RecentSegmentBaseResponse & {
  count: number;
  summary: SignalSegmentSummary;
  top_symbols?: SignalSegmentSymbolSummary[];
  capital_excluded_count?: number;
  capital_excluded_by_currency?: Record<string, CapitalExcludedBucket>;
};

export type RecentSegmentEquityCurveResponse = RecentSegmentBaseResponse & {
  count: number;
  points: SignalEquityPoint[];
  open_positions?: SignalEquityOpenPosition[] | null;
  // 曲线点的时间分辨率（天）：1=逐日，3=每3天，7=每周。长区间自动变粗。
  point_resolution_days?: number | null;
  benchmark_bars?: MarketDataPriceBar[];
};

export type RecentSegmentTradeRecordResponse = RecentSegmentBaseResponse & {
  count: number;
  total: number;
  page: number;
  page_size: number;
  pages: number;
  items: SignalTradeRecord[];
};

export type SignalSegmentSearchResponse = RecentSegmentListResponse & SignalSegmentSummaryPayload & {
  query_key: string;
  data_version: number;
};

export type SignalSegmentOptionsResponse = Pick<RecentSegmentListResponse,
  "signal_options" | "market_options" | "symbol_pool_options" | "presets" | "event_type_options"
> & { data_version: number };
