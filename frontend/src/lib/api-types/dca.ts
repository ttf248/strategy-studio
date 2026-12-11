

export type DcaOpeningRequestFields = {
  opening_amount?: number | null;
  opening_return_pct?: number | null;
  opening_cost?: number | null;
  opening_units?: number | null;
};

export type DcaComparisonRequest = DcaOpeningRequestFields & {
  symbol: string;
  start_date: string;
  end_date: string;
  investment_mode: "amount" | "ideal_amount" | "quantity";
  base_amount: number | null;
  base_quantity: number | null;
  weekdays: number[];
  ma_window: 180 | 250 | 500;
  danjuan_mode: "buy_less" | "fixed_minimum";
  fee_rate_bps: number;
  minimum_fee: number;
  frequency: "weekly" | "monthly";
  month_day: number;
  include_curves?: boolean;
  reference_symbol: string;
  execution_mode: "close" | "bounded_close";
  slippage_bps: number;
  price_limit_bps: number;
  volume_participation_pct: number;
  reinvest_dividends?: boolean;
  risk_free_rate_pct?: number;
  max_total_investment?: number | null;
  take_profit_mode?: "none" | "target_return" | "trailing_stop";
  take_profit_pct?: number;
  trailing_drawdown_pct?: number;
  take_profit_sell_ratio_pct?: number;
};

export type DcaTakeProfitEvent = {
  date: string;
  price: number;
  sell_price: number;
  units_sold: number;
  proceeds: number;
  fee: number;
  realized_profit: number;
  cycle_return_pct: number;
  mode: "target_return" | "trailing_stop";
};

export type DcaLumpSumBenchmark = {
  invest_date: string;
  invest_price: number;
  invested_amount: number;
  units: number;
  market_value: number;
  cash_balance: number;
  dividend_income: number;
  fees: number;
  final_value: number;
  profit: number;
  return_pct: number | null;
  max_drawdown_pct: number | null;
  max_loss_pct: number | null;
  excess_dca_return_pp: number | null;
  drawdown_saved_pp: number | null;
  principal_loss_saved_pp: number | null;
  risk_metrics: DcaRiskMetrics | null;
};

export type DcaRiskMetrics = {
  annualized_volatility_pct: number | null;
  downside_volatility_pct: number | null;
  sharpe_ratio: number | null;
  sortino_ratio: number | null;
  calmar_ratio: number | null;
  ulcer_index: number | null;
  twrr_annualized_pct: number | null;
  var_95_pct: number | null;
  cvar_95_pct: number | null;
  max_daily_gain_pct: number | null;
  max_daily_loss_pct: number | null;
  positive_day_ratio_pct: number | null;
  max_drawdown_recovery_days: number | null;
  observed_return_days: number;
};

export type DcaRecoverySummary = {
  opening_cost: number;
  opening_market_value: number;
  opening_profit: number;
  opening_return_pct: number;
  opening_underwater: boolean;
  recovered: boolean;
  recovery_date: string | null;
  recovery_days: number | null;
  max_total_loss_amount: number;
  max_total_loss_pct: number;
  hold_only_recovered: boolean | null;
  hold_only_recovery_date: string | null;
  hold_only_recovery_days: number | null;
  recovery_days_saved_vs_hold: number | null;
  recovered_while_hold_unrecovered: boolean;
  excess_profit_vs_hold: number | null;
};

export type DcaHoldOnlyBenchmark = {
  opening_date: string;
  opening_price: number;
  opening_units: number;
  opening_cost: number;
  opening_market_value: number;
  opening_profit: number;
  opening_return_pct: number;
  final_value: number;
  market_value: number;
  dividend_income: number;
  profit: number;
  return_pct: number | null;
  max_drawdown_pct: number | null;
  recovered: boolean;
  recovery_date: string | null;
  recovery_days: number | null;
  risk_metrics: DcaRiskMetrics | null;
};

export type DcaPerformancePoint = {
  date: string;
  return_pct: number;
  profit: number;
  invested_amount: number;
};

export type DcaPerformanceSummary = {
  highest_return: DcaPerformancePoint;
  lowest_return: DcaPerformancePoint;
  highest_profit: DcaPerformancePoint;
  lowest_profit: DcaPerformancePoint;
  max_drawdown: { drawdown_pct: number; peak_date: string; trough_date: string; recovery_date: string | null } | null;
};

export type DcaStrategyResult = {
  performance_summary: DcaPerformanceSummary | null;
  exit_analysis: DcaExitAnalysis | null;
  account_metrics: DcaAccountMetrics | null;
  risk_metrics?: DcaRiskMetrics | null;
  recovery_summary?: DcaRecoverySummary | null;
  total_cost?: number | null;
  total_profit?: number | null;
  total_return_pct?: number | null;
  take_profit_count?: number;
  harvested_cash?: number;
  realized_profit?: number;
  net_contribution_vs_fixed: number | null;
  strategy: "alipay" | "alipay_change" | "danjuan" | "fixed";
  status: "ok" | "empty" | "unavailable";
  reason: string | null;
  invested_amount: number | null;
  base_contributions: number | null;
  supplemental_contributions: number | null;
  budget_cash: number | null;
  final_value: number | null;
  profit: number | null;
  return_pct: number | null;
  xirr_pct: number | null;
  xirr_reason: string | null;
  contribution_count: number;
  market_value: number | null;
  cash_balance: number | null;
  purchase_amount: number | null;
  fees: number | null;
  dividend_income: number | null;
  planned_units: number | null;
  filled_units: number | null;
  pending_units: number | null;
  unfilled_units: number | null;
  execution_reasons: Record<string, number>;
  units: number | null;
  position_pct: number | null;
  unit_nav: number | null;
  max_drawdown_pct: number | null;
  excess_profit: number | null;
  excess_return_pp: number | null;
  buy_count: number;
  skip_count: number;
  first_contribution_date: string | null;
  last_contribution_date: string | null;
};

export type DcaQuantityReference = {
  price_date: string; price: number; base_quantity: number;
  estimated_amount: number; estimated_fee: number; suggested_amount?: number; calibration_only: boolean;
};

export type DcaComparisonResponse = {
  symbol: string;
  currency: string;
  currency_source: string;
  reference_rule: "historical" | "custom";
  reference_symbol: string;
  price_basis: "unadjusted_close";
  quantity_reference: DcaQuantityReference | null;
  order_rule: {
    market: string;
    minimum_quantity: number;
    quantity_step: number;
    maximum_quantity: number | null;
    source: string;
    source_url: string;
  };
  parameters: Omit<DcaComparisonRequest, "symbol" | "include_curves">;
  data_start_date: string | null;
  valuation_date: string | null;
  opening_position?: {
    valuation_date: string;
    units: number;
    cost: number;
    price: number;
    market_value: number;
    profit: number;
    return_pct?: number;
  } | null;
  hold_only_benchmark?: DcaHoldOnlyBenchmark | null;
  lump_sum_benchmark?: DcaLumpSumBenchmark | null;
  strategies: DcaStrategyResult[];
  curves: { strategy: DcaStrategyResult["strategy"]; points: DcaComparisonPoint[] }[];
};

export type DcaDetailsRequest = DcaComparisonRequest & { strategy: DcaStrategyResult["strategy"] };

export type DcaTransaction = {
  sequence: number;
  trade_date: string;
  amount: number;
  price: number;
  units: number;
  total_units: number;
  invested_amount: number;
  status: "filled" | "skipped";
  reason: string | null;
  reason_code: "missing_reference" | "no_volume" | "missing_volume" | "quantity_remainder" | "budget_remainder" | "zero_amount" | "order_limit" | "price_limit" | "volume_limit" | "dividend_pause" | "capital_cap" | null;
  execution_price: number | null;
  price_limit: number | null;
  requested_units: number;
  partial_fill: boolean;
  contribution: number;
  planned_units: number | null;
  planned_amount: number | null;
  base_contribution: number;
  supplemental_contribution: number;
  prior_budget_cash: number;
  budget_cash: number;
  prior_pending_units: number;
  pending_units: number;
  unfilled_units: number;
  fee: number;
  cash_balance: number;
  decision: {
    pricing_date: string | null;
    reference_price: number | null;
    ma_value?: number;
    deviation_pct?: number | null;
    average_cost?: number | null;
    prior_invested_amount?: number;
    prior_units?: number;
    amplitude_pct?: number;
    multiplier?: number;
    target_value?: number;
    position_value?: number;
    pending_units?: number;
    anchor_price?: number;
    pending_budget?: number;
    raw_amount?: number;
    lower_amount?: number;
    upper_amount?: number;
    raw_units?: number;
    lower_units?: number;
    upper_units?: number;
  };
};

export type DcaEquityPoint = {
  exit_estimate: DcaExitQuote | null;
  date: string;
  price: number;
  contribution: number;
  invested_amount: number;
  units: number;
  market_value: number;
  cash_balance: number;
  total_assets: number;
  purchase_amount: number;
  fee: number;
  dividend_income: number;
  profit: number;
  return_pct: number | null;
  daily_profit: number;
  daily_return_pct: number | null;
  unit_nav: number | null;
  drawdown_pct: number | null;
  position_pct: number | null;
  average_cost?: number | null;
  break_even_price?: number | null;
};

export type StrategyKey = DcaStrategyResult["strategy"];

export type DcaComparisonPoint = Pick<DcaEquityPoint, "date" | "profit" | "return_pct" | "unit_nav" | "drawdown_pct" | "position_pct">;

export type DcaDetailsResponse = Omit<DcaComparisonResponse, "strategies"> & {
  account_history: DcaAccountHistory;
  opening_position?: { valuation_date: string; units: number; cost: number; price: number; market_value: number; profit: number };
  result: DcaStrategyResult;
  transactions: DcaTransaction[];
  equity_curve: DcaEquityPoint[];
  take_profit_events?: DcaTakeProfitEvent[];
};

export type DcaAccountMetrics = {
  observed_days: number; profit_days: number; flat_days: number; loss_days: number;
  profit_time_pct: number | null; flat_time_pct: number | null; loss_time_pct: number | null; longest_profit_days: number;
  average_cost: number | null; break_even_price: number | null;
  max_single_contribution: number; max_monthly_contribution: number; saved_contributions: number;
  capital_days: number; funding_days: number; average_invested_amount: number | null;
  max_loss_amount: number; max_loss_pct: number; has_loss: boolean;
  current_loss_days: number; longest_loss_days: number; recovery_count: number;
  first_loss_date: string | null; first_recovery_date: string | null; first_recovery_days: number | null;
  sustained_recovery_date: string | null; ongoing_loss_start: string | null;
};

export type DcaAccountHistory = {
  exit_windows: DcaExitWindow[];
  monthly_contributions: { month: string; contribution: number; base_contribution: number; supplemental_contribution: number; saved_contribution: number }[];
  loss_periods: { start_date: string; recovery_date: string | null; days: number; ongoing: boolean }[];
};

export type DcaExitQuote = {
  date: string; invested_amount: number; estimated_exit_value: number; estimated_sell_fee: number;
  estimated_slippage_cost: number; net_profit: number; net_return_pct: number; gross_profit: number;
};

export type DcaExitWindow = {
  start_date: string; end_date: string; last_profitable_date: string; closed_on: string | null;
  ongoing: boolean; days: number; after_loss: boolean; entry: DcaExitQuote; peak: DcaExitQuote; last: DcaExitQuote;
};

export type DcaExitAnalysis = {
  first_profitable_exit: DcaExitQuote | null; first_rebound_exit: DcaExitQuote | null;
  best_exit: DcaExitQuote | null; latest_exit: DcaExitQuote | null;
  profitable_window_count: number; rebound_window_count: number; profitable_exit_days: number;
  longest_profitable_window_days: number; ended_in_loss_after_profit: boolean;
};

export type DcaModeComparison = {
  symbol: string; currency: string; base_amount: number; base_quantity: number; quantity_anchor_amount: number; effective_start_date: string;
  modes: DcaComparisonResponse[];
  execution_impacts: { strategy: DcaStrategyResult["strategy"]; profit_difference: number | null; return_pct_difference: number | null;
    invested_amount_difference: number | null; cash_balance_difference: number | null; units_difference: number | null; buy_count_difference: number | null }[];
};
