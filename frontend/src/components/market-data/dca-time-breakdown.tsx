"use client";
import type { DcaAccountMetrics } from "@/lib/api-types/dca";
import { formatNumber, formatPercent } from "./dca-format";

type TimeField = "observed_days" | "profit_days" | "flat_days" | "loss_days" | "profit_time_pct" | "flat_time_pct" | "loss_time_pct";
export type TimeBreakdown = { [K in TimeField]?: DcaAccountMetrics[K] | null };
const STATES = [
  { key: "profit", label: "盈利" }, { key: "flat", label: "持平" }, { key: "loss", label: "亏损" },
] as const;

/** 同一组账户时间指标用于任意区间实值和滚动窗口均值，不在展示层重算。 */
export function DcaTimeBreakdown({ metrics, average = false, compact = false }: { metrics: TimeBreakdown; average?: boolean; compact?: boolean }) {
  const days = (value: number | null | undefined) => value == null ? "—" : average ? formatNumber(value) : value.toLocaleString("zh-CN");
  return <div className={`dca-time-breakdown${compact ? " is-compact" : ""}`}>
    <div className="dca-time-bar" role="img" aria-label={STATES.map(state => `${state.label}时间 ${formatPercent(metrics[`${state.key}_time_pct`])}`).join("，")}>
      {STATES.map(state => <span key={state.key} className={`is-${state.key}`} style={{ width: `${metrics[`${state.key}_time_pct`] ?? 0}%` }} />)}
    </div>
    <dl>{STATES.map(state => <div key={state.key} className={`is-${state.key}`}>
      <dt>{state.label}时间</dt><dd>{formatPercent(metrics[`${state.key}_time_pct`])}<small>{average ? "平均 " : ""}{days(metrics[`${state.key}_days`])} 天</small></dd>
    </div>)}</dl>
  </div>;
}
