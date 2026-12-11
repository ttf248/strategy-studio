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
export type RollingProfitDistribution = {
  worst: number | null;
  p10: number | null;
  p25: number | null;
  p50: number | null;
  p75: number | null;
  p90: number | null;
  best: number | null;
};
export type RollingStartStep = "daily" | "weekly";
export type RollingStudyStatus = "loading" | "ready" | "running" | "done" | "insufficient" | "error" | "cancelled";

export function shouldAutoRunRolling(
  plan: Pick<RollingContext, "status" | "result" | "auto_allowed">,
  manualRequested: boolean,
): { run: boolean; automatic: boolean } {
  if (plan.status !== "ready" || plan.result) {
    return { run: false, automatic: false };
  }
  if (manualRequested) {
    return { run: true, automatic: false };
  }
  if (plan.auto_allowed) {
    return { run: true, automatic: true };
  }
  return { run: false, automatic: false };
}

export function resolveDisplayRollingResult(
  currentResult: RollingResult | null,
  previousResult: RollingResult | null,
  status: RollingStudyStatus,
): { result: RollingResult | null; stale: boolean } {
  if (currentResult) {
    return { result: currentResult, stale: false };
  }
  if (previousResult && (status === "loading" || status === "running" || status === "ready")) {
    return { result: previousResult, stale: true };
  }
  return { result: null, stale: false };
}

export function estimateWeeklyMs(estimatedMs: number): number {
  if (!Number.isFinite(estimatedMs) || estimatedMs <= 0) return 0;
  return Math.max(100, Math.round(estimatedMs / 4.5));
}
export type RollingRecoveryBin = { key: string; label: string; count: number; pct: number };
export type RollingRecoveryStats = {
  sample_count: number;
  recovered_count: number;
  unrecovered_count: number;
  recovery_rate_pct: number | null;
  min_days: number | null;
  p25_days: number | null;
  p50_days: number | null;
  p75_days: number | null;
  p90_days: number | null;
  max_days: number | null;
  median_days_saved_vs_hold: number | null;
  recovered_while_hold_unrecovered_count: number;
  median_excess_profit_vs_hold: number | null;
  bins?: RollingRecoveryBin[];
};
export type RollingVolatilityQuantile = { mean: number | null; p50: number | null; p90: number | null };
export type RollingVolatilityStats = Record<
  "annualized_volatility_pct" | "downside_volatility_pct" | "sharpe_ratio" | "sortino_ratio" | "calmar_ratio" | "ulcer_index",
  RollingVolatilityQuantile
>;
export type RollingRow = {
  time_exposure: Record<"observed_days" | "profit_days" | "flat_days" | "loss_days" | "profit_time_pct" | "flat_time_pct" | "loss_time_pct", RiskDistribution & { mean: number | null }>;
  paired: { sample_count: number; excluded_count: number; outperform_count: number; tie_count: number; underperform_count: number;
    outperform_rate_pct: number | null; median_return_gap_pp: number | null; median_net_contribution: number | null };
  risk: { loss_path_count: number; unrecovered_count: number; first_unrecovered_count: number; unrecovered_rate_pct: number | null; first_recovered_count: number;
    max_loss_amount: RiskDistribution; max_loss_pct: RiskDistribution; longest_loss_days: RiskDistribution; longest_profit_days: RiskDistribution; max_drawdown_pct: RiskDistribution; first_recovery_days: RiskDistribution };
  strategy: RollingStrategy; months: number; eligible_count: number; sample_count: number; unavailable_count: number;
  win_count: number; loss_count: number; flat_count: number; win_rate_pct: number | null;
  worst_return_pct: number | null; p10_return_pct: number | null; p25_return_pct?: number | null;
  median_return_pct: number | null; p75_return_pct?: number | null;
  p90_return_pct: number | null; best_return_pct: number | null;
  median_invested_amount?: number | null;
  profit_distribution?: RollingProfitDistribution;
  recovery?: RollingRecoveryStats;
  volatility?: RollingVolatilityStats;
  first_start: string | null; last_start: string | null;
  entry_span_days: number; threshold_eligible: boolean; unavailable_reasons: Record<string, number>; extrema: RollingExtrema;
};
export type RiskDistribution = { p50: number | null; p90: number | null; maximum: number | null };
export type RollingThreshold = { strategy: RollingStrategy; first_90_months: number | null; first_all_win_months: number | null; sustained_all_win_months: number | null };
export type RollingResult = {
  symbol: string; currency: string; fingerprint: string; model_version: string; parameters: DcaParameters;
  start_step?: RollingStartStep;
  opening?: Record<string, number> | null;
  data_start_date: string; data_end_date: string; bar_count: number; eligible_starts: number;
  min_months: number; max_months: number; duration_rows: Array<{ months: number; strategies: RollingRow[] }>;
  strategies: RollingThreshold[]; elapsed_ms: number; computed_at: string; cached: boolean;
  threshold_min_samples: number; threshold_min_entry_span_days: number; future_profit_guaranteed: false;
};
export type RollingContext = {
  order_rule: import("./api-types/dca").DcaComparisonResponse["order_rule"];
  symbol: string; fingerprint: string; data_start_date: string; data_end_date: string; bar_count: number;
  start_step?: RollingStartStep;
  opening?: Record<string, number> | null;
  estimated_ms: number; pilot_ms: number; eligible_starts: number; auto_budget_ms: number; auto_allowed: boolean;
  status: "ready" | "insufficient"; reason: string | null; result: RollingResult | null;
};
export const ROLLING_QUICK_DURATIONS = [3, 6, 12, 24, 36, 60] as const;
export type RollingProgress = { type: "progress"; completed: number; total: number; elapsed_ms: number;
  progress_pct: number; remaining_ms: number | null; stage: "preparing" | "computing" | "summarizing" | "complete" };
export type RollingEvent = RollingProgress
  | { type: "result"; data: RollingResult } | { type: "error"; message: string };
export const rollingDuration = (months: number | null) => months == null ? "未观察到" : `${Math.floor(months / 12) ? `${Math.floor(months / 12)}年` : ""}${months % 12 ? `${months % 12}个月` : ""}`;
export const defaultRollingMonths = (result: RollingResult) => Math.min(24, result.max_months);

export function rollingChartMonth(result: RollingResult, event: { dataIndex?: number; componentType?: string; value?: unknown }): number | undefined {
  if (event.componentType === "xAxis") {
    const month = Number(event.value);
    return result.duration_rows.some(row => row.months === month) ? month : undefined;
  }
  return event.dataIndex == null ? undefined : result.duration_rows[event.dataIndex]?.months;
}

export function buildRollingChart(result: RollingResult) {
  return {
    tooltip: { trigger: "axis", valueFormatter: (value: number | null) => value == null ? "不可评估" : `${value.toFixed(2)}%` },
    legend: { top: 0, data: ROLLING_STRATEGIES.map(row => row.label) },
    grid: { left: 45, right: 16, top: 48, bottom: 44 },
    xAxis: { type: "category", data: result.duration_rows.map(row => row.months), name: "月", nameLocation: "end", triggerEvent: true },
    yAxis: { type: "value", min: 0, max: 100, axisLabel: { formatter: "{value}%" } },
    series: ROLLING_STRATEGIES.map((strategy, index) => ({
      name: strategy.label, type: "line", connectNulls: false, showSymbol: false, triggerLineEvent: true,
      lineStyle: { width: 2, color: strategy.color }, itemStyle: { color: strategy.color },
      data: result.duration_rows.map(row => row.strategies.find(item => item.strategy === strategy.key)?.win_rate_pct ?? null),
      ...(index === 0 ? { markLine: { silent: true, symbol: "none", label: { formatter: "90%" },
        lineStyle: { type: "dashed", color: "var(--ink-4)" }, data: [{ yAxis: 90 }] } } : {}),
    })),
  };
}

export function buildRollingFanChart(result: RollingResult, strategy: RollingStrategy) {
  const bands: Array<{ key: "p90_return_pct" | "p75_return_pct" | "median_return_pct" | "p25_return_pct" | "p10_return_pct"; name: string; color: string; width: number; dashed?: boolean }> = [
    { key: "p90_return_pct", name: "P90 乐观", color: "var(--up)", width: 1.5, dashed: true },
    { key: "p75_return_pct", name: "P75 较优", color: "var(--series-teal)", width: 1.5 },
    { key: "median_return_pct", name: "P50 中位", color: "var(--series-blue)", width: 2.5 },
    { key: "p25_return_pct", name: "P25 偏弱", color: "var(--series-amber)", width: 1.5 },
    { key: "p10_return_pct", name: "P10 悲观", color: "var(--down)", width: 1.5, dashed: true },
  ];
  return {
    tooltip: { trigger: "axis", valueFormatter: (value: number | null) => value == null ? "—" : `${value.toFixed(2)}%` },
    legend: { top: 0, data: bands.map((b) => b.name) },
    grid: { left: 52, right: 16, top: 44, bottom: 40 },
    xAxis: { type: "category", data: result.duration_rows.map((row) => row.months), name: "月", nameLocation: "end", triggerEvent: true },
    yAxis: { type: "value", axisLabel: { formatter: "{value}%" } },
    series: bands.map((band, index) => ({
      name: band.name,
      type: "line",
      connectNulls: false,
      showSymbol: false,
      triggerLineEvent: true,
      lineStyle: { width: band.width, color: band.color, type: band.dashed ? "dashed" : "solid" },
      itemStyle: { color: band.color },
      data: result.duration_rows.map((row) => row.strategies.find((item) => item.strategy === strategy)?.[band.key] ?? null),
      ...(index === 2
        ? {
            markLine: {
              silent: true,
              symbol: "none",
              label: { formatter: "0%" },
              lineStyle: { type: "dashed", color: "var(--ink-4)" },
              data: [{ yAxis: 0 }],
            },
          }
        : {}),
    })),
  };
}

export function buildRecoveryHistogramChart(row: RollingRow | undefined) {
  const bins = row?.recovery?.bins ?? [];
  return {
    tooltip: {
      trigger: "axis",
      axisPointer: { type: "shadow" },
      valueFormatter: (value: number | null) => value == null ? "—" : `${value.toFixed(2)}%`,
    },
    legend: { top: 0, data: ["已回本", "到期未回本"] },
    grid: { left: 46, right: 16, top: 36, bottom: 36 },
    xAxis: { type: "category", data: bins.map((b) => b.label) },
    yAxis: { type: "value", min: 0, max: 100, axisLabel: { formatter: "{value}%" } },
    series: [
      {
        name: "已回本",
        type: "bar",
        stack: "recovery",
        barMaxWidth: 38,
        itemStyle: { color: "var(--series-blue)" },
        label: { show: true, position: "top", formatter: ({ value }: { value: number | null }) => value != null ? `${value}%` : "" },
        data: bins.map((bin) => (bin.key === "unrecovered" ? null : bin.pct)),
      },
      {
        name: "到期未回本",
        type: "bar",
        stack: "recovery",
        barMaxWidth: 38,
        itemStyle: { color: "var(--down)" },
        label: { show: true, position: "top", formatter: ({ value }: { value: number | null }) => value != null ? `${value}%` : "" },
        data: bins.map((bin) => (bin.key === "unrecovered" ? bin.pct : null)),
      },
    ],
  };
}
