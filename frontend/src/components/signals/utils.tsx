import type { RecentSegmentListResponse, RecentSignalSegment, SignalSegmentDirection, SignalSegmentFilterPayload } from "@/lib/api-types/signals";
import { marketCodeLabel } from "@/lib/platform-meta";

export type ScopeFilterValue = "" | `market:${string}` | `pool:${string}`;
export type SignalClosedFilter = "all" | "closed" | "open";

export const DEFAULT_SIGNAL_KEY = "merla_trend_sma_6_13";
export const DEFAULT_DAYS = 60;
export const DEFAULT_SORT = "direction_return:desc";

export const DEFAULT_DIRECTION: SignalSegmentDirection = "all";

export const CLOSED_FILTER_OPTIONS: Array<{ value: SignalClosedFilter; label: string }> = [
  { value: "all", label: "全部状态" },
  { value: "closed", label: "已闭合" },
  { value: "open", label: "进行中" },
];

export const DAY_OPTIONS = [
  { value: 20, label: "20天" },
  { value: 60, label: "60天" },
  { value: 120, label: "120天" },
  { value: 180, label: "半年" },
  { value: 365, label: "1年" },
  { value: 1095, label: "3年" },
  { value: 1825, label: "5年" },
  { value: 3650, label: "10年" },
];

export const SORT_OPTIONS = [
  { value: "direction_return:desc", label: "方向收益优先" },
  { value: "start_time:desc", label: "最新开始" },
  { value: "start_time:asc", label: "最早开始" },
  { value: "end_time:desc", label: "最近闭环" },
  { value: "max_gain:desc", label: "最大浮盈" },
  { value: "max_drawdown:asc", label: "回撤小优先" },
  { value: "holding_days:desc", label: "持仓天数优先" },
  { value: "benchmark_return:desc", label: "沪深300收益优先" },
  { value: "best_return:desc", label: "历史最大收益优先" },
  { value: "worst_return:asc", label: "历史最小收益优先" },
  { value: "win_rate:desc", label: "合约胜率优先" },
  { value: "expectancy:desc", label: "合约期望优先" },
  { value: "asset_delta:desc", label: "合约金额变动优先" },
];

export const DIRECTION_OPTIONS: Array<{ value: SignalSegmentDirection; label: string }> = [
  { value: "all", label: "全部方向" },
  { value: "buy", label: "做多" },
  { value: "sell", label: "做空/避险" },
];

export const EVENT_TYPE_FILTER_DEFAULT = "";

export const HOLDING_DAYS_PRESETS = [
  { value: 0, label: "不限" },
  { value: 5, label: "≥5 天" },
  { value: 10, label: "≥10 天" },
  { value: 20, label: "≥20 天" },
  { value: 30, label: "≥30 天" },
  { value: 60, label: "≥60 天" },
];

export const DIRECTION_RETURN_PRESETS = [
  { value: undefined as number | undefined, label: "不限" },
  { value: 0.01, label: "≥ +1%" },
  { value: 0.05, label: "≥ +5%" },
  { value: 0.10, label: "≥ +10%" },
  { value: 0.20, label: "≥ +20%" },
  { value: -0.05, label: "≥ -5%" },
];

// 合约胜率阈值：百分比口径（30/40/50/60/70）。后端 ``min_win_rate`` 同样按
// 百分比接收；语义与 sortby ``win_rate:desc`` 完全对齐（symbol 窗口内胜率）。
// Ant Design Select 会把 ``undefined`` 当成“未设置 value”，无法作为一个可选项
// 回写，因此“不限”使用稳定哨兵值，在 toolbar 边界再转换回 undefined。
export const WIN_RATE_UNLIMITED = "__unlimited_win_rate__";
export const WIN_RATE_PRESETS: Array<{ value: number | typeof WIN_RATE_UNLIMITED; label: string }> = [
  { value: WIN_RATE_UNLIMITED, label: "不限" },
  { value: 30, label: "≥ 30%" },
  { value: 40, label: "≥ 40%" },
  { value: 50, label: "≥ 50%" },
  { value: 60, label: "≥ 60%" },
  { value: 70, label: "≥ 70%" },
];

// 当前窗口内同一合约的信号出现次数下限；与合约胜率一样按 symbol 聚合。
// Ant Design Select 无法把 undefined 作为可选项 value 回写，因此“不限”使用
// 稳定哨兵值，在 toolbar 边界再转换回 undefined。
export const SIGNAL_COUNT_UNLIMITED = "__unlimited_signal_count__";
export const SIGNAL_COUNT_PRESETS: Array<{ value: number | typeof SIGNAL_COUNT_UNLIMITED; label: string }> = [
  { value: SIGNAL_COUNT_UNLIMITED, label: "不限" },
  { value: 1, label: "≥ 1 次" },
  { value: 2, label: "≥ 2 次" },
  { value: 3, label: "≥ 3 次" },
  { value: 5, label: "≥ 5 次" },
  { value: 10, label: "≥ 10 次" },
];

export const CAPITAL_LIMIT_OPTIONS: Array<{ value: number | undefined; label: string }> = [
  { value: undefined, label: "无限制" },
  { value: 100000, label: "10万" },
  { value: 500000, label: "50万" },
  { value: 1_000_000, label: "100万" },
  { value: 10_000_000, label: "1000万" },
  { value: 30_000_000, label: "3000万" },
];

export function parseSort(value: string): { sortBy: string; sortOrder: string } {
  const [sortBy, sortOrder] = value.split(":");
  return { sortBy: sortBy || "direction_return", sortOrder: sortOrder === "asc" ? "asc" : "desc" };
}

export function normalizeMarketCode(value: string): string {
  const normalized = value.trim().toUpperCase();
  if (["SH", "SZ", "BJ"].includes(normalized)) return "CN";
  if (normalized === "T") return "JP";
  return normalized;
}

export function buildMarketOptions(payload: RecentSegmentListResponse | null | undefined) {
  const options = new Map<string, { key: string; label: string }>();
  for (const key of ["US", "HK", "CN", "JP"] as const) {
    options.set(key, { key, label: marketCodeLabel(key) });
  }
  for (const option of payload?.market_options ?? []) {
    const key = normalizeMarketCode(String(option.key || ""));
    if (key) options.set(key, { key, label: option.label || marketCodeLabel(key) });
  }
  return [{ key: "", label: "全部市场" }, ...Array.from(options.values())];
}

export function buildScopeOptions(payload: RecentSegmentListResponse | null | undefined) {
  const marketOptions = buildMarketOptions(payload)
    .filter((item) => item.key)
    .map((item) => ({ value: `market:${item.key}` as const, label: item.label }));
  const poolOptions = (payload?.symbol_pool_options ?? [])
    .filter((item) => item.key)
    .map((item) => ({
      value: `pool:${item.key}` as const,
      label: `${item.label}${item.symbol_count === undefined ? "" : ` (${item.symbol_count})`}`,
    }));
  return [
    { label: "全部", options: [{ value: "", label: "全部市场与合约池" }] },
    { label: "市场", options: marketOptions },
    { label: "合约池", options: poolOptions },
  ].filter((group) => group.options.length > 0);
}

export function parseScopeFilter(value: ScopeFilterValue): { market: string; symbolPool: string } {
  if (value.startsWith("market:")) return { market: value.slice("market:".length), symbolPool: "" };
  if (value.startsWith("pool:")) return { market: "", symbolPool: value.slice("pool:".length) };
  return { market: "", symbolPool: "" };
}

export function formatPrice(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return value.toFixed(value >= 100 ? 2 : 3);
}

export function formatDate(value: string | null | undefined): string {
  if (!value) return "进行中";
  return value.slice(0, 10).replaceAll("-", "/");
}

export function formatDays(value: number | null | undefined): string {
  if (value === null || value === undefined) return "—";
  return `${value}天`;
}

export function formatProfitFactor(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return value.toFixed(2);
}

export function formatCurrencyAmount(value: number | null | undefined, currency: string, signed = false): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  const abs = Math.abs(value);
  const formatted = abs.toLocaleString("zh-CN", {
    minimumFractionDigits: abs >= 100 ? 0 : 2,
    maximumFractionDigits: abs >= 100 ? 0 : 2,
  });
  const prefix = signed && value > 0 ? "+" : value < 0 ? "-" : "";
  return `${prefix}${formatted}${currency ? ` ${currency}` : ""}`;
}

export function formatProfileNumber(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  const abs = Math.abs(value);
  if (abs >= 1_000_000_000_000) return `${(value / 1_000_000_000_000).toFixed(2)}T`;
  if (abs >= 1_000_000_000) return `${(value / 1_000_000_000).toFixed(2)}B`;
  if (abs >= 1_000_000) return `${(value / 1_000_000).toFixed(2)}M`;
  return value.toLocaleString();
}

export function buildSegmentKlineHref(item: RecentSignalSegment): string {
  const params = new URLSearchParams({
    symbol: item.symbol,
    interval: item.interval || "1d",
    signal_key: item.signal_key,
    segment_start: item.start_time,
  });
  if (item.end_time) params.set("segment_end", item.end_time);
  return `/market-data/kline?${params.toString()}`;
}

export function cleanPayload(payload: SignalSegmentFilterPayload | undefined | null): SignalSegmentFilterPayload {
  const result: SignalSegmentFilterPayload = {};
  if (!payload) return result;
  for (const [key, raw] of Object.entries(payload)) {
    if (raw === undefined || raw === null) continue;
    if (typeof raw === "string" && raw.trim() === "") continue;
    (result as Record<string, unknown>)[key] = raw;
  }
  return result;
}

export function describeWindow(payload: {
  startYear?: number | null;
  endYear?: number | null;
  startDate?: string | null;
  endDate?: string | null;
  windowMode?: string | null;
  days: number;
}): string {
  if (payload.windowMode === "date_range" && payload.startDate && payload.endDate) {
    return `${payload.startDate} ~ ${payload.endDate} 信号闭环`;
  }
  const hasYear = payload.windowMode === "year_range";
  if (hasYear) {
    const start = payload.startYear ?? payload.endYear ?? payload.days;
    const end = payload.endYear ?? payload.startYear ?? payload.days;
    return `最近 ${start}~${end} 年信号闭环`;
  }
  return `最近 ${payload.days} 个自然日信号闭环`;
}

// —— 日期范围工具：signals 工具栏 Slider.Range 用 ——
// 用本地日期（new Date(y, m-1, d)）而不是 new Date(iso) 来避开 UTC 偏移，
// 否则跨时区的用户在拖动滑块时会感觉「日期跳了一天」。
export const MIN_DATE_MS = Date.UTC(2000, 0, 1);
export const MAX_DATE_MS = (() => {
  // 取本年 12 月 31 日 23:59:59.999 的本地时间戳。
  const now = new Date();
  return new Date(now.getFullYear(), 11, 31, 23, 59, 59, 999).getTime();
})();

export function dateToMs(value: string | null | undefined): number | null {
  if (!value || typeof value !== "string") return null;
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value.trim());
  if (!match) return null;
  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = Number(match[3]);
  if (!Number.isFinite(year) || !Number.isFinite(month) || !Number.isFinite(day)) return null;
  const ms = new Date(year, month - 1, day).getTime();
  if (!Number.isFinite(ms)) return null;
  return ms;
}

export function msToDate(ms: number | null | undefined): string | null {
  if (ms === null || ms === undefined || !Number.isFinite(ms)) return null;
  const date = new Date(ms);
  if (Number.isNaN(date.getTime())) return null;
  const yyyy = date.getFullYear();
  const mm = String(date.getMonth() + 1).padStart(2, "0");
  const dd = String(date.getDate()).padStart(2, "0");
  return `${yyyy}-${mm}-${dd}`;
}

export function defaultDateRange(): { start: string; end: string } {
  const today = new Date();
  const startMs = new Date(today.getFullYear() - 1, today.getMonth(), today.getDate()).getTime();
  const endMs = new Date(today.getFullYear(), today.getMonth(), today.getDate()).getTime();
  return {
    start: msToDate(Math.max(startMs, MIN_DATE_MS)) ?? "2000-01-01",
    end: msToDate(Math.min(endMs, MAX_DATE_MS)) ?? msToDate(MAX_DATE_MS) ?? "2026-12-31",
  };
}

export function pickValueToneClass(value: number | null | undefined, kind: "winRate" | "signedPct" | "profitFactor"): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "";
  if (kind === "winRate") {
    if (value >= 50) return "value-success";
    if (value < 30) return "value-danger";
    return "";
  }
  if (kind === "signedPct") {
    if (value > 0) return "value-up";
    if (value < 0) return "value-down";
    return "";
  }
  if (value >= 1.5) return "value-success";
  if (value < 1) return "value-danger";
  return "";
}
