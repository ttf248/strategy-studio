
import type { ReportSummary } from "@/lib/api-types/research";


import { formatDataProfile, marketLabel } from "@/lib/platform-meta";
import { strategyLabel } from "@/lib/strategy-template-config";
import { buildBacktestLaunchHref } from "@/lib/beginner-presets";
import { BALANCED_MAX_DRAWDOWN_PCT, getValidationMetrics } from "@/lib/report-detail-format";



export type ListMode = "table" | "card" | "market";

// 设计稿筛选条最后一格是"排序方式 最新更新 ▼"，把可选排序方式集中维护，
// 便于在 sortedReports 计算与 Select 选项之间共用。
export type ReportSortKey = "latest" | "return" | "drawdown" | "sharpe";

export type ReportModeFilter = "all" | "strategy" | "signal";

export const REPORT_SORT_OPTIONS: Array<{ value: ReportSortKey; label: string }> = [
  { value: "latest", label: "最新更新" },
  { value: "return", label: "累计收益高优先" },
  { value: "drawdown", label: "回撤更小优先" },
  { value: "sharpe", label: "夏普更高优先" },
];

export type Verdict = { label: string; tone: "success" | "warning" | "danger" | "neutral" };

export function buildVerdict(netReturn: number, maxDrawdown: number, closedTrades: number): Verdict {
  if (closedTrades === 0) return { label: "未触发交易", tone: "neutral" };
  if (netReturn > 0 && maxDrawdown <= BALANCED_MAX_DRAWDOWN_PCT) return { label: "稳健正收益", tone: "success" };
  if (netReturn > 0) return { label: "正收益高波动", tone: "warning" };
  return { label: "样本下偏弱", tone: "danger" };
}

export function buildRerunHref(report: ReportSummary) {
  return buildBacktestLaunchHref({
    symbol: report.symbol,
    interval: report.interval,
    strategyKind: report.strategy_kind,
  });
}

export function reportInputLabel(report: ReportSummary): string {
  if (report.backtest_mode === "signal") {
    return report.signal_display_name || report.signal_key || "信号事件回测";
  }
  return strategyLabel(report.strategy_kind);
}

export function compareReportsForReview(
  left: ReportSummary,
  right: ReportSummary,
  favoriteIds: number[],
  sortKey: ReportSortKey,
) {
  const leftFav = favoriteIds.includes(left.id);
  const rightFav = favoriteIds.includes(right.id);
  if (leftFav !== rightFav) return leftFav ? -1 : 1;
  const leftMetrics = getValidationMetrics(left);
  const rightMetrics = getValidationMetrics(right);
  // 收藏置顶之后再按排序方式分流，保证用户切换排序时焦点行为可预期。
  if (sortKey === "latest") {
    return right.id - left.id;
  }
  if (sortKey === "return") {
    if (leftMetrics.netReturn !== rightMetrics.netReturn) return rightMetrics.netReturn - leftMetrics.netReturn;
    return right.id - left.id;
  }
  if (sortKey === "drawdown") {
    if (leftMetrics.maxDrawdown !== rightMetrics.maxDrawdown) return leftMetrics.maxDrawdown - rightMetrics.maxDrawdown;
    return right.id - left.id;
  }
  // sortKey === "sharpe"
  const leftSharpe = Number(left.summary_metrics.validation?.SharpeRatio ?? 0);
  const rightSharpe = Number(right.summary_metrics.validation?.SharpeRatio ?? 0);
  if (leftSharpe !== rightSharpe) return rightSharpe - leftSharpe;
  return right.id - left.id;
}

export function parseCompareIds(values: string[]): number[] {
  const uniqueIds = new Set<number>();
  for (const value of values) {
    for (const item of value.split(",")) {
      const parsed = Number(item.trim());
      if (Number.isFinite(parsed)) uniqueIds.add(parsed);
    }
  }
  return Array.from(uniqueIds).slice(0, 4);
}

export const VERDICT_TONE_TO_TAG: Record<Verdict["tone"], string> = {
  success: "tone-success",
  warning: "tone-warning",
  danger: "tone-danger",
  neutral: "",
};

export function reportMarket(report: ReportSummary): string {
  return marketLabel(report.exchange, report.symbol);
}

export function reportDataProfile(report: ReportSummary): string {
  return formatDataProfile({
    providerKey: report.market_data_provider,
    adjustmentKind: report.market_data_adjustment_kind,
    sourceKind: report.data_source_kind,
  });
}
