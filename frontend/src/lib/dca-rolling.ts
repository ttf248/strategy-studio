import type { DcaParameters } from "@/components/market-data/dca-settings-form";
import type { DcaPerformancePoint, DcaPerformanceSummary } from "./api-types/dca";
export type RollingStrategy = "fixed" | "alipay" | "alipay_change" | "danjuan";
export const ROLLING_STRATEGIES: Array<{ key: RollingStrategy; label: string; color: string }> = [
  { key: "fixed", label: "常规定投", color: "var(--series-blue)" },
  { key: "alipay", label: "支付宝均线", color: "var(--series-teal)" },
  { key: "alipay_change", label: "支付宝涨跌幅", color: "var(--series-purple)" },
  { key: "danjuan", label: "蛋卷智能定投", color: "var(--series-amber)" },
];
export type RollingWindow = { start_date: string; end_date: string; profit: number; return_pct: number; invested_amount: number; buy_count: number };
export type RollingPointExtreme = { value: number; window: RollingWindow; point: DcaPerformancePoint };
export type RollingExtrema = {
  terminal: Record<"highest_return" | "lowest_return" | "highest_profit" | "lowest_profit", RollingPointExtreme | null>;
  path: Record<"highest_return" | "lowest_return" | "highest_profit" | "lowest_profit", RollingPointExtreme | null> & {
    max_drawdown: { value: number; window: RollingWindow; drawdown: NonNullable<DcaPerformanceSummary["max_drawdown"]> } | null;
    largest_return_retreat: { value: number; window: RollingWindow; peak: DcaPerformancePoint } | null;
  };
};
export type RollingRow = {
  time_exposure: Record<"observed_days" | "profit_days" | "flat_days" | "loss_days" | "profit_time_pct" | "flat_time_pct" | "loss_time_pct", RiskDistribution & { mean: number | null }>;
  paired: { sample_count: number; excluded_count: number; outperform_count: number; tie_count: number; underperform_count: number;
    outperform_rate_pct: number | null; median_return_gap_pp: number | null; median_net_contribution: number | null };
  risk: { loss_path_count: number; unrecovered_count: number; first_unrecovered_count: number; unrecovered_rate_pct: number | null; first_recovered_count: number;
    max_loss_amount: RiskDistribution; max_loss_pct: RiskDistribution; longest_loss_days: RiskDistribution; longest_profit_days: RiskDistribution; max_drawdown_pct: RiskDistribution; first_recovery_days: RiskDistribution };
  strategy: RollingStrategy; months: number; eligible_count: number; sample_count: number; unavailable_count: number;
  win_count: number; loss_count: number; flat_count: number; win_rate_pct: number | null;
  worst_return_pct: number | null; median_return_pct: number | null; p10_return_pct: number | null;
  p90_return_pct: number | null; best_return_pct: number | null; first_start: string | null; last_start: string | null;
  entry_span_days: number; threshold_eligible: boolean; unavailable_reasons: Record<string, number>; extrema: RollingExtrema;
};
export type RiskDistribution = { p50: number | null; p90: number | null; maximum: number | null };
export type RollingThreshold = { strategy: RollingStrategy; first_90_months: number | null; first_all_win_months: number | null; sustained_all_win_months: number | null };
export type RollingResult = {
  symbol: string; currency: string; fingerprint: string; model_version: string; parameters: DcaParameters;
  data_start_date: string; data_end_date: string; bar_count: number; eligible_starts: number;
  min_months: number; max_months: number; duration_rows: Array<{ months: number; strategies: RollingRow[] }>;
  strategies: RollingThreshold[]; elapsed_ms: number; computed_at: string; cached: boolean;
  threshold_min_samples: number; threshold_min_entry_span_days: number; future_profit_guaranteed: false;
};
export type RollingContext = {
  order_rule: import("./api-types/dca").DcaComparisonResponse["order_rule"];
  symbol: string; fingerprint: string; data_start_date: string; data_end_date: string; bar_count: number;
  estimated_ms: number; pilot_ms: number; eligible_starts: number; auto_budget_ms: number; auto_allowed: boolean;
  status: "ready" | "insufficient"; reason: string | null; result: RollingResult | null;
};
export type RollingProgress = { type: "progress"; completed: number; total: number; elapsed_ms: number;
  progress_pct: number; remaining_ms: number | null; stage: "preparing" | "computing" | "summarizing" | "complete" };
export type RollingEvent = RollingProgress
  | { type: "result"; data: RollingResult } | { type: "error"; message: string };
export const rollingDuration = (months: number | null) => months == null ? "未观察到" : `${Math.floor(months / 12) ? `${Math.floor(months / 12)}年` : ""}${months % 12 ? `${months % 12}个月` : ""}`;
export const defaultRollingMonths = (result: RollingResult) => Math.min(24, result.max_months);

export function buildRollingChart(result: RollingResult) {
  return {
    tooltip: { trigger: "axis", valueFormatter: (value: number | null) => value == null ? "不可评估" : `${value.toFixed(2)}%` },
    legend: { top: 0, data: ROLLING_STRATEGIES.map(row => row.label) },
    grid: { left: 45, right: 16, top: 48, bottom: 44 },
    xAxis: { type: "category", data: result.duration_rows.map(row => row.months), name: "月", nameLocation: "end" },
    yAxis: { type: "value", min: 0, max: 100, axisLabel: { formatter: "{value}%" } },
    series: ROLLING_STRATEGIES.map((strategy, index) => ({
      name: strategy.label, type: "line", connectNulls: false, showSymbol: false,
      lineStyle: { width: 2, color: strategy.color }, itemStyle: { color: strategy.color },
      data: result.duration_rows.map(row => row.strategies.find(item => item.strategy === strategy.key)?.win_rate_pct ?? null),
      ...(index === 0 ? { markLine: { silent: true, symbol: "none", label: { formatter: "90%" },
        lineStyle: { type: "dashed", color: "var(--ink-4)" }, data: [{ yAxis: 90 }] } } : {}),
    })),
  };
}
