
import type { MarketCoverage } from "@/lib/api-types/market-data";


export const DEFAULT_SYNC_HISTORY_MARKET = "全部市场";

export type PriceSyncMode = "pool" | "single" | "market" | "macro";

export function formatRuntimeIntervals(intervals: string[]): string {
  if (intervals.length === 0) return "未配置周期";
  return intervals.map((interval) => interval === "1d" ? "日 K" : interval).join("、");
}

export function buildKlineHref(args: {
  symbol?: string;
  interval?: string;
  view?: "macro" | "overlay";
  macro?: string;
}): string {
  const params = new URLSearchParams();
  if (args.symbol) params.set("symbol", args.symbol);
  if (args.interval) params.set("interval", args.interval);
  if (args.view) params.set("view", args.view);
  if (args.macro) params.set("macro", args.macro);
  return `/market-data/kline?${params.toString()}`;
}

export function qualityPercent(coverage: MarketCoverage | null): string {
  if (!coverage) return "0.0%";
  return coverage.bar_count > 0 ? "100.0%" : "0.0%";
}

// 价格健康度百分比：按"非陈旧周期 / 总周期"反推；没有 interval 数据时退化为 100%，
// 与原 MarketDataSummaryCard 顶部 healthPercent 公式保持一致，避免新汇总条与历史数字打架。
export function healthPercent(priceSummary: { interval_health: { health: string }[]; stale_interval_count: number }): string {
  const total = Math.max(priceSummary.interval_health.length, 1);
  const fresh = Math.max(total - priceSummary.stale_interval_count, 0);
  return `${Math.round((fresh / total) * 100)}%`;
}

export function buildPriceSyncPayload(args: {
  mode: PriceSyncMode;
  symbol: string;
  market: string;
  poolKey: string;
}): Record<string, unknown> {
  if (args.mode === "single") {
    return {
      provider: "yahoo",
      mode: "pipeline",
      interval: "all",
      symbol: args.symbol.trim().toUpperCase(),
    };
  }
  if (args.mode === "pool") {
    return {
      provider: "yahoo",
      mode: "pipeline",
      interval: "all",
      symbol_set: args.poolKey,
    };
  }
  return {
    provider: "yahoo",
    mode: "pipeline",
    interval: "all",
    market: args.market,
  };
}

export function buildSyncSuccessLabel(args: {
  mode: PriceSyncMode;
  symbol: string;
  instrumentName: string;
  market: string;
  poolName: string;
}): string {
  if (args.mode === "single") {
    return `单标的价格同步（${args.symbol}${args.instrumentName ? ` / ${args.instrumentName}` : ""}）`;
  }
  if (args.mode === "market") {
    return `${args.market || DEFAULT_SYNC_HISTORY_MARKET} 批量价格同步（逐合约重算）`;
  }
  if (args.mode === "pool") {
    return `合约池价格同步（${args.poolName || "未命名合约池"}）`;
  }
  return "宏观全量同步";
}

export function buildMacroSyncLabel(category: "fx" | "yield"): string {
  return category === "fx" ? "汇率" : "国债收益率";
}
