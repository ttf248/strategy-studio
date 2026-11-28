import type { PoolMetric, PoolMode, PoolRow, PoolStrategy } from "./dca-pools";
import { HISTORY_EXTRA_METRICS, ROLLING_EXTRA_METRICS } from "./dca-pool-extra-metrics";
import { formatNumber, formatPercent, formatQuantity } from "../components/market-data/dca-format";
import { rollingDuration } from "./dca-rolling";

export const HISTORY_METRICS = {
  ...HISTORY_EXTRA_METRICS,
  return_pct: ["累计收益率", "percent"], xirr_pct: ["资金加权年化", "percent"], profit: ["期末盈亏", "amount"],
  max_drawdown: ["最大净值回撤", "percent"], invested_amount: ["累计投入", "amount"],
  supplemental_contributions: ["额外补资", "amount"], final_value: ["期末总资产", "amount"],
  highest_return: ["最高收益率", "percent"], lowest_return: ["最低收益率", "percent"],
  profit_time_pct: ["盈利时间占比", "percent"], buy_count: ["买入次数", "count"],
  longest_loss_days: ["最长连续亏损", "days"], max_loss_pct: ["最大本金亏损比例", "percent"],
} as const;
export const ROLLING_METRICS = {
  ...ROLLING_EXTRA_METRICS,
  sample_count: ["有效窗口数", "count"], win_rate_pct: ["历史到期胜率", "percent"],
  win_count: ["盈利样本", "count"], flat_count: ["持平样本", "count"], loss_count: ["亏损样本", "count"],
  median_return_pct: ["收益率中位数", "percent"], p10_return_pct: ["P10 收益率", "percent"], p90_return_pct: ["P90 收益率", "percent"],
  best_return_pct: ["最好收益率", "percent"], worst_return_pct: ["最差收益率", "percent"],
  first_90_months: ["历史首次达到 90% 期限", "duration"], first_all_win_months: ["历史首次全盈利期限", "duration"],
  sustained_all_win_months: ["历史持续全盈利起始期限", "duration"],
  unrecovered_rate_pct: ["曾亏损窗口到期未回本比例", "percent"],
} as const;
export const POOL_METRICS = { ...HISTORY_METRICS, ...ROLLING_METRICS };
const SELF_COMPARISONS: PoolMetric[] = ["excess_return_pp", "excess_profit", "net_contribution_vs_fixed",
  "paired_outperform_rate_pct", "paired_median_return_gap_pp", "paired_sample_count"];
export function poolMetricKeys(mode: PoolMode, strategy: PoolStrategy): PoolMetric[] {
  return (Object.keys(mode === "history" ? HISTORY_METRICS : ROLLING_METRICS) as PoolMetric[])
    .filter(key => strategy !== "fixed" || !SELF_COMPARISONS.includes(key));
}
export const poolSortOptions = (mode: PoolMode, strategy: PoolStrategy) => [
  { value: "symbol", label: "标的代码" }, { value: "data_start_date", label: "历史起始日期" }, { value: "status", label: "状态" },
  ...poolMetricKeys(mode, strategy).map(value => ({ value, label: POOL_METRICS[value][0] })),
];
export const POOL_METRIC_HINTS: Partial<Record<PoolMetric, string>> = {
  return_pct: "期末盈亏 / 累计投入本金。区间不同需谨慎比较。",
  xirr_pct: "年化 IRR，受投入时间与金额影响，不能单独作为标的或策略评分。",
  max_drawdown: "剔除追加本金影响的单位净值回撤，与本金浮亏不同。",
  max_loss_pct: "总资产相对当时累计投入的最大亏损比例。",
  longest_loss_days: "连续处于本金亏损状态的最长自然日天数。",
  p10_return_pct: "历史收益率的第 10 百分位，约 10% 的样本不高于此值，不是最坏损失。",
  drawdown_p90: "各窗口最大净值回撤的第 90 百分位，不是最大可能回撤。",
  loss_days_p90: "各窗口最长连续亏损自然日天数的第 90 百分位。",
  unrecovered_rate_pct: "分母仅为持有期间发生过本金亏损的窗口；不是全部窗口的到期亏损率。",
  sample_count: "起投窗口可能重叠，不代表相互独立的试验次数。",
  sustained_all_win_months: "从该期限起，后续可评估期限均全盈利；仅描述已观察历史，不代表未来保证。",
  first_all_win_months: "仅描述已观察历史；未观察到或未保存时不代表未来保证。",
  first_90_months: "仅描述已观察历史；未观察到或未保存时显示提示。",
  mean_profit_time_pct: "各有效窗口的平均盈利时间占比，不等于到期胜率。",
  supplemental_contributions: "已包含在累计投入中，不重复相加。",
};
export function poolMetricText(row: PoolRow, key: PoolMetric): string {
  const value = row[key];
  if (value == null) {
    if (key === "first_recovery_days" && row.has_loss != null) return row.has_loss ? "尚未回本" : "未发生亏损";
    if (key === "xirr_pct") return row.xirr_reason ? "不可计算" : "未保存";
    if (POOL_METRICS[key][1] === "duration") return "未观察到或未保存";
    return "未保存";
  }
  const kind = POOL_METRICS[key][1];
  return kind === "percent" ? formatPercent(value) : kind === "pp" ? `${formatNumber(value)} pp`
    : kind === "quantity" ? formatQuantity(value) : kind === "duration" ? rollingDuration(value)
      : kind === "days" ? `${Number(value.toFixed(2)).toLocaleString("zh-CN")} 天`
        : kind === "count" ? value.toLocaleString("zh-CN") : formatNumber(value);
}
export function poolMetricGroup(key: PoolMetric): string {
  if (["max_drawdown", "max_loss_amount", "max_loss_pct", "longest_loss_days", "current_loss_days", "first_recovery_days", "drawdown_p50", "drawdown_p90", "drawdown_maximum", "loss_days_p50", "loss_days_p90", "unrecovered_rate_pct"].includes(key)) return "风险与回本";
  if (["buy_count", "contribution_count", "skip_count", "fees", "units", "average_cost", "break_even_price", "position_pct"].includes(key)) return "持仓与执行";
  if (["invested_amount", "final_value", "supplemental_contributions", "base_contributions", "net_contribution_vs_fixed", "max_single_contribution", "max_monthly_contribution", "market_value", "cash_balance", "purchase_amount", "average_invested_amount", "funding_days"].includes(key)) return "资金与资产";
  if (key in ROLLING_METRICS) return "历史窗口与分布";
  return "收益表现";
}
