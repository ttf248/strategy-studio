/** 与 K 线定投口径一致；这些摘要来自已保存任务，不读取逐股曲线。 */
export const HISTORY_EXTRA_METRICS = {
  excess_return_pp: ["较常规收益差", "pp"],
  return_retreat_pp: ["较最高回落", "pp"],
  excess_profit: ["较常规盈亏差", "amount"],
  dividend_income: ["现金股息", "amount"],
  average_invested_amount: ["平均占资", "amount"],
  funding_days: ["资金占用", "days"],
  longest_loss_days: ["最长连亏", "days"],
  current_loss_days: ["当前连亏", "days"],
  max_loss_amount: ["最大本金浮亏", "amount"],
  max_loss_pct: ["最大本金亏损", "percent"],
  first_recovery_days: ["首亏后回本", "days"],
  base_contributions: ["基础投入", "amount"],
  net_contribution_vs_fixed: ["较常规投入差", "amount"],
  max_single_contribution: ["单期最大", "amount"],
  max_monthly_contribution: ["单月最大", "amount"],
  market_value: ["持仓市值", "amount"],
  cash_balance: ["现金余额", "amount"],
  units: ["当前持股", "quantity"],
  position_pct: ["当前仓位", "percent"],
  purchase_amount: ["累计买入", "amount"],
  average_cost: ["平均持仓成本", "amount"],
  break_even_price: ["回本价格", "amount"],
  fees: ["累计费用", "amount"],
  contribution_count: ["注资次数", "count"],
  skip_count: ["跳过次数", "count"],
} as const;

export const ROLLING_EXTRA_METRICS = {
  eligible_count: ["候选起点", "count"],
  unavailable_count: ["不可计算", "count"],
  paired_outperform_rate_pct: ["跑赢常规", "percent"],
  paired_median_return_gap_pp: ["配对中位差", "pp"],
  paired_sample_count: ["配对样本", "count"],
  drawdown_p50: ["净值回撤 P50", "percent"],
  drawdown_p90: ["净值回撤 P90", "percent"],
  drawdown_maximum: ["最大净值回撤", "percent"],
  loss_days_p50: ["连亏天数 P50", "days"],
  loss_days_p90: ["连亏天数 P90", "days"],
  unrecovered_rate_pct: ["到期未回本", "percent"],
  mean_profit_time_pct: ["平均盈利时间", "percent"],
} as const;

export const POOL_EXTRA_METRICS = { ...HISTORY_EXTRA_METRICS, ...ROLLING_EXTRA_METRICS };
export type PoolExtraMetric = keyof typeof POOL_EXTRA_METRICS;
