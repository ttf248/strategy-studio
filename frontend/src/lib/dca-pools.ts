import type { DcaStrategyResult } from "./api-types/dca";
import type { DcaParameters } from "@/components/market-data/dca-settings-form";
import type { ReturnPoint } from "@/components/market-data/dca-return-point";
import type { TimeBreakdown } from "@/components/market-data/dca-time-breakdown";
import { HISTORY_EXTRA_METRICS, type PoolExtraMetric } from "./dca-pool-extra-metrics";

export type PoolMode = "history" | "rolling";
export type PoolStrategy = DcaStrategyResult["strategy"];
export type PoolJob = {
  id: string; mode: PoolMode; pool_key: string; pool_name: string; status: string;
  parameters: DcaParameters & { start_date?: string; end_date?: string };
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
export type PoolResults = { items: PoolRow[]; total: number; currencies: string[]; counts: Record<string, number> };
export const POOL_STATUS: Record<string, string> = { queued: "排队中", running: "计算中", succeeded: "已完成", partial: "部分失败",
  failed: "失败", insufficient: "数据不足", pending: "待计算", cancelling: "正在取消", cancelled: "已取消" };
export const isPoolActive = (status: string) => ["queued", "running", "cancelling"].includes(status);
export const canDeletePoolJob = (status: string) => ["succeeded", "partial", "cancelled"].includes(status);
export const POOL_AMOUNT_FIELDS = ["profit", "invested_amount", "final_value", "supplemental_contributions",
  ...Object.entries(HISTORY_EXTRA_METRICS).filter(([, field]) => field[1] === "amount").map(([key]) => key)];
export const poolKlineHref = (symbol: string) => `/market-data/kline?${new URLSearchParams({ symbol, interval: "1d" })}`;
/** 以本地今天为截止日回溯自然月，月末和闰日截到目标月份最后一天。 */
export function poolDates(now = new Date(), months = 36) {
  const end = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const start = new Date(end.getFullYear(), end.getMonth() - months, 1);
  const lastDay = new Date(start.getFullYear(), start.getMonth() + 1, 0).getDate();
  start.setDate(Math.min(end.getDate(), lastDay));
  const local = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  return { start: local(start), end: local(end) };
}
