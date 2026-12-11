"use client";

import { DcaReturnPoint } from "./dca-return-point";
import type { DcaStrategyResult } from "@/lib/api-types/dca";
import { formatNumber, formatPercent, returnClass } from "./dca-format";

const EXTREMES = [
  ["highest_return", "最高累计收益率", true], ["lowest_return", "最低累计收益率", true],
  ["highest_profit", "最高累计收益金额", false], ["lowest_profit", "最低累计收益金额", false],
] as const;

export function DcaPerformanceSummary({ result, currency, compact, timeline = false, expanded = false, loading = false, error = false }: {
  result?: DcaStrategyResult; currency: string; compact?: "sidebar" | "expanded"; timeline?: boolean; expanded?: boolean; loading?: boolean; error?: boolean;
}) {
  const summary = result?.performance_summary;
  const missingSummary = result?.status === "ok" && !Object.prototype.hasOwnProperty.call(result, "performance_summary");
  const unavailable = loading ? "区间极值计算中…" : error ? "区间极值加载失败，请重试。"
    : missingSummary ? "当前服务未返回区间极值，请重启后端并刷新页面。"
    : result?.reason ?? (result?.status === "empty" ? "区间内尚无注资，无法统计收益极值。" : "暂无可用的区间极值。");
  if (compact) return <div className="dca-performance-compact" aria-label="区间收益率极值">
    {loading || error || !summary ? <span role="status">{unavailable}</span> : EXTREMES.slice(0, 2).map(([key, label]) =>
      <DcaReturnPoint key={key} point={summary[key]} currency={currency} label={label.replace("累计", "")}
        showPrincipal={compact === "expanded"} />)}
  </div>;
  const drawdown = summary?.max_drawdown;
  const retreat = summary && result?.return_pct != null ? Math.max(0, summary.highest_return.return_pct - result.return_pct) : null;
  if (timeline) return <section className="dca-panel-card dca-performance-summary is-timeline" aria-label="区间关键时刻">
    <div className="dca-performance-heading"><h4>区间关键时刻</h4><span>金额 · {currency}</span></div>
    {loading || error || !summary ? <p role="status">{unavailable}</p> : <>
      <div className="dca-performance-grid">
        <DcaReturnPoint point={summary.highest_return} currency={currency} label="区间最高收益率" showPrincipal />
        <DcaReturnPoint point={summary.lowest_return} currency={currency} label="区间最低收益率" showPrincipal />
        <article className="dca-performance-drawdown" aria-label="最大净值回撤过程">
          <header><h5>最大净值回撤</h5><strong>{formatPercent(drawdown?.drawdown_pct)}</strong></header>
          {drawdown ? <p>{drawdown.peak_date} ～ {drawdown.trough_date}<br />{drawdown.recovery_date ? `修复于 ${drawdown.recovery_date}` : "尚未修复"}</p> : <p>未发生回撤</p>}
        </article>
        <article aria-label="期末回落">
          <header><h5>期末回落</h5><strong>{retreat == null ? "—" : `${formatNumber(retreat)}pp`}</strong></header>
          <p>期末收益率 {formatPercent(result?.return_pct)}</p>
        </article>
      </div>
      {expanded ? (
        <div className="dca-performance-profit-grid" aria-label="区间收益金额极值">
          <DcaReturnPoint point={summary.highest_profit} currency={currency} label="最高收益金额" showPrincipal />
          <DcaReturnPoint point={summary.lowest_profit} currency={currency} label="最低收益金额" showPrincipal />
        </div>
      ) : (
        <details className="kline-dca-explanation"><summary>区间收益金额极值</summary>
          <div className="dca-performance-profit-grid">
            <DcaReturnPoint point={summary.highest_profit} currency={currency} label="最高收益金额" showPrincipal />
            <DcaReturnPoint point={summary.lowest_profit} currency={currency} label="最低收益金额" showPrincipal />
          </div>
        </details>
      )}
    </>}
  </section>;
  return <section className="dca-performance-summary" aria-label="区间关键时刻">
    <div className="dca-performance-heading"><h4>区间关键时刻</h4><span>金额 · {currency}</span></div>
    <p className="kline-dca-note" title="当前研究区间每日收盘账户累计收益，包含现金、股息及已发生费用。">收盘累计口径 · 未扣未来卖出成本 · 历史极值为事后统计</p>
    {loading || error || !summary ? <p role="status">{unavailable}</p> : <div className="dca-performance-grid">
      {EXTREMES.map(([key, label, rate]) => {
        const point = summary[key];
        return <article key={key} aria-label={label}>
          <header><h5>{label.replace("累计", "")}</h5><strong className={returnClass(rate ? point.return_pct : point.profit)}>{rate ? formatPercent(point.return_pct) : formatNumber(point.profit)}</strong></header>
          <time dateTime={point.date}>{point.date}</time>
          <dl><div><dt>{rate ? "同日收益" : "同日收益率"}</dt><dd className={returnClass(rate ? point.profit : point.return_pct)}>{rate ? formatNumber(point.profit) : formatPercent(point.return_pct)}</dd></div>
            <div><dt>累计注资</dt><dd>{formatNumber(point.invested_amount)} {currency}</dd></div></dl>
        </article>;
      })}
      <article className="dca-performance-drawdown" aria-label="最大净值回撤过程" title="按剔除追加本金影响的单位净值计算，修复指回到该次峰值净值。"><header><h5>最大净值回撤</h5>{drawdown && <strong>{formatPercent(drawdown.drawdown_pct)}</strong>}</header>
        {drawdown ? <dl>
          <div><dt>峰值日</dt><dd>{drawdown.peak_date}</dd></div><div><dt>谷底日</dt><dd>{drawdown.trough_date}</dd></div>
          <div><dt>首次修复</dt><dd>{drawdown.recovery_date ?? "截至估值日尚未修复"}</dd></div></dl> : <p>未发生回撤</p>}
      </article>
    </div>}
    {!loading && !error && summary && retreat != null && <p className="dca-performance-retreat">期末较最高点回落 {formatNumber(retreat)} 个百分点</p>}
  </section>;
}
