"use client";
import type { DcaExitAnalysis } from "@/lib/api-types/dca";
import { formatNumber, formatPercent } from "./dca-format";

export function DcaExitSummary({ analysis, currency }: { analysis: DcaExitAnalysis; currency: string }) {
  const first = analysis.first_profitable_exit, rebound = analysis.first_rebound_exit, best = analysis.best_exit;
  return <div className="dca-exit-summary">
    <p><strong>{analysis.profitable_window_count ? `曾有 ${analysis.profitable_window_count} 段盈利退出窗口` : "本区间未出现盈利退出窗口"}</strong>
      {analysis.rebound_window_count > 0 && `，其中亏损后转正 ${analysis.rebound_window_count} 段`}</p>
    <dl><div><dt>首次盈利退出估算</dt><dd>{first ? `${first.date} · ${formatNumber(first.net_profit)} ${currency}（${formatPercent(first.net_return_pct)}）` : "观察期内未出现"}</dd></div>
      <div><dt>首次亏损后转正</dt><dd>{rebound ? `${rebound.date} · ${formatPercent(rebound.net_return_pct)}` : "观察期内未出现"}</dd></div>
      <div><dt>区间最高退出收益率（事后）</dt><dd>{best ? `${best.date} · ${formatPercent(best.net_return_pct)}` : "—"}</dd></div>
      <div><dt>最近估值日退出盈亏</dt><dd>{formatNumber(analysis.latest_exit?.net_profit)} {currency} · {formatPercent(analysis.latest_exit?.net_return_pct)}</dd></div></dl>
    <p>扣退出成本后盈利 {analysis.profitable_exit_days.toLocaleString()} 天 · 最长连续 {analysis.longest_profitable_window_days.toLocaleString()} 天</p>
    {analysis.ended_in_loss_after_profit && <p className="down-value">中途曾有盈利退出窗口，但最近估值日退出估算已转亏。</p>}
  </div>;
}
