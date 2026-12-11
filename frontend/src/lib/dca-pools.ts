import type { DcaStrategyResult } from "./api-types/dca";
import type { DcaParameters } from "@/components/market-data/dca-settings-form";
import type { ReturnPoint } from "@/components/market-data/dca-return-point";
import type { TimeBreakdown } from "@/components/market-data/dca-time-breakdown";
import { POOL_EXTRA_METRICS, type PoolExtraMetric } from "./dca-pool-extra-metrics";
import { createPoolToKlineHref, type DcaKlineHandoffPayload } from "./dca-handoff";
import type { RollingStartStep } from "./dca-rolling";

export type PoolMode = "history" | "rolling";
export type PoolStrategy = DcaStrategyResult["strategy"];
export type PoolJob = {
  id: string; mode: PoolMode; pool_key: string; pool_name: string; status: string;
  parameters: DcaParameters & { start_date?: string; end_date?: string; start_step?: RollingStartStep };
  created_at: number; updated_at: number; total: number; completed: number;
  counts: Record<string, number>; progress_pct: number;
};
export type PoolRow = {
  symbol: string; name: string; currency: string; status: string; reason: string | null; progress: number;
  data_start_date: string | null; data_end_date: string | null;
  highest_return_point?: ReturnPoint | null; lowest_return_point?: ReturnPoint | null;
  time_breakdown?: TimeBreakdown | null; xirr_reason?: string | null;
  mean_time_breakdown?: TimeBreakdown | null;
  has_loss?: boolean | null; first_recovery_date?: string | null; sustained_recovery_date?: string | null;
  fingerprint: string | null; model_version: string | null;
} & Partial<Record<PoolMetric, number | null>>;
export type PoolMetric = "invested_amount" | "final_value" | "profit" | "return_pct" | "buy_count" |
  "highest_return" | "lowest_return" | "max_drawdown" | "sample_count" | "win_rate_pct" | "median_return_pct" |
  "p10_return_pct" | "p90_return_pct" | "best_return_pct" | "worst_return_pct" |
  "supplemental_contributions" | "xirr_pct" | "profit_time_pct" | "win_count" | "flat_count" | "loss_count" |
  "first_90_months" | "first_all_win_months" | "sustained_all_win_months" | PoolExtraMetric;
export type PoolSummaryExtreme = { symbol: string; name: string; currency: string; primary_value: number; secondary_value: number | null };
export type PoolScatterPoint = { symbol: string; name: string; currency: string; x: number; y: number };
export type PoolResultsSummary = {
  mode: PoolMode; valid_count: number; currency_count: number;
  median_return_pct: number | null; p25_return_pct: number | null; p75_return_pct: number | null;
  positive_return_count: number; positive_return_ratio_pct: number | null; median_max_drawdown_pct: number | null;
  median_win_rate_pct: number | null; high_win_count: number; high_win_ratio_pct: number | null; median_recovery_days: number | null;
  top_performers: PoolSummaryExtreme[]; bottom_performers: PoolSummaryExtreme[]; scatter_points: PoolScatterPoint[];
};
export type PoolResults = { items: PoolRow[]; total: number; currencies: string[]; counts: Record<string, number>; summary?: PoolResultsSummary | null };
export const POOL_STATUS: Record<string, string> = { queued: "排队中", running: "计算中", succeeded: "已完成", partial: "部分失败",
  failed: "失败", insufficient: "数据不足", pending: "待计算", cancelling: "正在取消", cancelled: "已取消" };
export const isPoolActive = (status: string) => ["queued", "running", "cancelling"].includes(status);
export const canDeletePoolJob = (status: string) => ["succeeded", "partial", "cancelled"].includes(status);
export const POOL_AMOUNT_FIELDS = ["profit", "invested_amount", "final_value", "supplemental_contributions",
  ...Object.entries(POOL_EXTRA_METRICS).filter(([, field]) => field[1] === "amount").map(([key]) => key)];
export const poolKlineHref = (symbol: string) => `/market-data/kline?${new URLSearchParams({ symbol, interval: "1d" })}`;
export function buildPoolKlineHandoffHref(job: PoolJob, symbol: string, strategy: PoolStrategy,
  source: DcaKlineHandoffPayload["source"], months?: number, window?: { start_date: string; end_date: string }) {
  const { start_date, end_date, start_step, ...parameters } = job.parameters;
  return createPoolToKlineHref({ source, symbol, strategy, parameters, mode: window ? "history" : job.mode,
    sourceLabel: window ? `极值窗口 ${window.start_date} 至 ${window.end_date}` : `${job.pool_name} · ${job.mode === "history" ? "历史定投" : "滚动回测"}`,
    startDate: window?.start_date ?? start_date, endDate: window?.end_date ?? end_date, rollingMonths: job.mode === "rolling" && !window ? months : undefined, rollingStartStep: start_step });
}
/** 以本地今天为截止日回溯自然月，月末和闰日截到目标月份最后一天。 */
export function poolDates(now = new Date(), months = 36) {
  const end = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const start = new Date(end.getFullYear(), end.getMonth() - months, 1);
  const lastDay = new Date(start.getFullYear(), start.getMonth() + 1, 0).getDate();
  start.setDate(Math.min(end.getDate(), lastDay));
  const local = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  return { start: local(start), end: local(end) };
}
