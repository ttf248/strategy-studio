"use client";

import { LockOutlined, UnlockOutlined } from "@ant-design/icons";
import { Button, Tooltip } from "antd";
import type { DcaWorkspace } from "@/hooks/use-dca-workspace";
import { formatDcaNaturalSummary } from "@/lib/dca-config-rules";
import { formatOpeningSummary } from "@/lib/dca-opening";
import { DcaAnnualizedReturn } from "./dca-annualized-return";
import { DCA_STRATEGIES, formatNumber, formatPercent, formatQuantity, signedNumber, returnClass, strategyLabel } from "./dca-format";
import { DcaFormulaPopover } from "./dca-formula-popover";
import { DcaPerformanceSummary } from "./dca-performance-summary";

export function DcaComparisonPanel({ workspace, presentation = "sidebar" }: { workspace: DcaWorkspace; presentation?: "sidebar" | "expanded" }) {
  const { parameters, context, request, comparison, openPanel } = workspace;
  const expanded = presentation === "expanded";
  const selected = workspace.mode === "history" ? workspace.strategy : null;
  const results = comparison.data?.strategies ?? [];
  const currency = comparison.data?.currency ?? "原币";
  const amountMode = parameters.investment_mode !== "quantity";
  const effectiveParameters = comparison.data?.parameters ?? parameters;
  const formulaSettings = {
    baseQuantity: parameters.base_quantity ?? comparison.data?.parameters.base_quantity ?? null,
    maWindow: parameters.ma_window, danjuanMode: parameters.danjuan_mode, feeRate: parameters.fee_rate_bps,
    minimumFee: parameters.minimum_fee, orderRule: comparison.data?.order_rule, parameters: effectiveParameters,
    currency,
  };
  const returnPct = (result: (typeof results)[number] | undefined) => result?.status === "ok"
    ? (result.recovery_summary ? (result.total_return_pct ?? result.return_pct) : result.return_pct) : null;
  const profitOf = (result: (typeof results)[number] | undefined) => result?.status === "ok"
    ? (result.recovery_summary ? (result.total_profit ?? result.profit) : result.profit) : null;
  const best = results.filter(result => returnPct(result) != null).toSorted((a, b) => (returnPct(b) ?? 0) - (returnPct(a) ?? 0))[0];
  const openingSummary = formatOpeningSummary(parameters, comparison.data?.currency ?? "");
  const naturalSummary = formatDcaNaturalSummary(effectiveParameters, { currency: comparison.data?.currency ?? "" });
  const lumpSum = comparison.data?.lump_sum_benchmark;
  return <section className={`kline-side-panel kline-side-panel-dca${expanded ? " is-expanded" : ""}`} aria-label="定投收益对比">
    <header className="kline-side-head kline-dca-head">
      <strong aria-label="历史定投对比">{best ? `最佳：${strategyLabel(best.strategy, parameters.reference_symbol)} ${formatPercent(returnPct(best))}` : "历史定投对比"}</strong>
      <div className="kline-dca-head-actions">
        <Button size="small" type="link" aria-label="打开定投分析" disabled={!request} onClick={() => openPanel("data", { mode: "history" })}>深入分析 ↗</Button>
        <Button size="small" type="text" aria-label="定投设置" disabled={!request} onClick={() => openPanel("settings", { mode: "history" })}>设置</Button>
      </div>
    </header>
    <div className="kline-dca-body" aria-live="polite" aria-busy={comparison.loading}>
      <div className={`kline-dca-range-bar${workspace.pinned ? " is-pinned" : ""}`} aria-label="定投研究区间">
        <span>{context ? `${context.start_date} 至 ${context.end_date}` : "等待图表范围"}</span>
        <Tooltip title={workspace.pinned ? "当前已锁定区间，点击恢复跟随 K 线可视范围" : "当前跟随 K 线可视范围，点击锁定此区间"}>
          <Button size="small" type={workspace.pinned ? "link" : "text"} disabled={!context}
            aria-label={workspace.pinned ? "跟随可视区间" : "锁定此区间"} aria-pressed={workspace.pinned}
            icon={workspace.pinned ? <LockOutlined /> : <UnlockOutlined />} onClick={workspace.togglePinned}>
            {workspace.pinned ? "已锁定 · 跟随可视" : "跟随可视"}
          </Button>
        </Tooltip>
      </div>
      <p className="kline-dca-meta-line" aria-label="定投数量口径" title={openingSummary ? `${naturalSummary} · ${openingSummary}` : naturalSummary}>
        {naturalSummary}{openingSummary ? ` · ${openingSummary}` : ""}{comparison.data?.valuation_date ? ` · 估值 ${comparison.data.valuation_date}` : ""}
      </p>
      <div className="dca-comparison-cards" aria-label="定投策略收益率">
        {DCA_STRATEGIES.map(strategy => {
          const result = results.find(item => item.strategy === strategy);
          const label = strategyLabel(strategy, parameters.reference_symbol);
          const value = returnPct(result);
          const profit = profitOf(result);
          const annualized = result?.status === "ok" ? result.xirr_pct : null;
          const risk = result?.status === "ok" ? result.risk_metrics : null;
          const period = result?.account_metrics;
          const ok = result?.status === "ok";
          return <article key={strategy} className={selected === strategy ? "is-chart-selected" : undefined} onClick={event => {
            if (!(event.target as HTMLElement).closest("button, a")) workspace.selectHistoryChartStrategy(strategy);
          }}>
            <header>
              <DcaFormulaPopover strategy={strategy} settings={formulaSettings} />
              {strategy === "fixed" && <small>基准</small>}
              <button className="dca-comparison-card-detail kline-dca-detail-trigger" disabled={!request}
                onClick={() => openPanel("data", { mode: "history", strategy, tab: "overview" })} aria-label={`查看${label}收益与执行明细`}>明细 ↗</button>
            </header>
            <div className="dca-comparison-card-metrics">
              <div className="dca-comparison-card-value">
                <button type="button" aria-label={`图表选择${label}`} aria-pressed={selected === strategy} className={returnClass(value)}
                  onClick={() => workspace.selectHistoryChartStrategy(strategy)}>{comparison.loading ? "计算中…" : formatPercent(value)}</button>
                {strategy !== "fixed" && result?.excess_return_pp != null && <small className={returnClass(result.excess_return_pp)}>{signedNumber(result.excess_return_pp)}pp</small>}
              </div>
              <DcaAnnualizedReturn value={annualized} reason={result?.xirr_reason || result?.reason}
                loading={comparison.loading} label="年化" ariaLabel={`${label}年化收益率`} />
            </div>
            <div className="dca-comparison-card-capital" title={result?.reason ?? "期末盈亏 / 累计投入本金"}>
              <span className={returnClass(profit)}>{comparison.loading ? "—" : signedNumber(profit)}</span>
              <small>/ {comparison.loading ? "—" : formatNumber(result?.invested_amount)} {comparison.data?.currency}</small>
            </div>
            <div className="dca-comparison-card-stats">
              {comparison.loading ? <span>正在同步指标…</span> : ok ? <>
                <span>买 {result.buy_count} 次</span>
                <span>回撤 {formatPercent(result.max_drawdown_pct)}</span>
                {expanded && risk?.sharpe_ratio != null && <span>夏普 {risk.sharpe_ratio.toFixed(2)}</span>}
                {expanded && risk?.annualized_volatility_pct != null && <span>波动 {formatPercent(risk.annualized_volatility_pct)}</span>}
                {expanded && amountMode && (result.supplemental_contributions ?? 0) > 0 && <span>补资 {formatNumber(result.supplemental_contributions)}</span>}
                {expanded && !amountMode && (result.pending_units ?? 0) > 0 && <span>结转 {formatQuantity(result.pending_units)} 股</span>}
              </> : <span>{result?.reason ?? "暂不可计算"}</span>}
            </div>
            {expanded && (
              <div className="dca-comparison-card-extrema">
                <DcaPerformanceSummary result={result} currency={comparison.data?.currency ?? ""}
                  compact="expanded" loading={comparison.loading} error={Boolean(comparison.error)} />
              </div>
            )}
            <div className="dca-comparison-card-time">
              <Tooltip title={period ? `盈利 ${period.profit_days} 天 · 持平 ${period.flat_days} 天 · 亏损 ${period.loss_days} 天` : "盈亏时间暂无数据"}>
                <div className="dca-time-bar" tabIndex={0} role="img" aria-label={`${label}区间盈亏时间`}>
                  {(["profit", "flat", "loss"] as const).map(key => <span key={key} className={`is-${key}`} style={{ width: `${period?.[`${key}_time_pct`] ?? 0}%` }} />)}
                </div>
              </Tooltip>
              <div className="dca-comparison-card-time-meta">
                {period && period.observed_days > 0 ? <>
                  <span>盈 {(period.profit_time_pct ?? 0).toFixed(0)}% ({period.profit_days}天)</span>
                  <span>亏 {(period.loss_time_pct ?? 0).toFixed(0)}% ({period.loss_days}天)</span>
                </> : <span>{result?.reason ?? "暂无盈亏天数"}</span>}
              </div>
            </div>
          </article>;
        })}
      </div>
      {expanded && results.length > 0 && (
        <section className="dca-comparison-matrix" aria-label="四策略全指标对比">
          <header>
            <h4>策略全指标对照</h4>
            <span>货币单位 {currency}{lumpSum ? ` · 起点一次性投入 ${formatPercent(lumpSum.return_pct)}（最大回撤 ${formatPercent(lumpSum.max_drawdown_pct)}）` : ""}</span>
          </header>
          <div className="dca-comparison-matrix-scroll">
            <table className="data-table">
              <thead>
                <tr>
                  <th>策略</th>
                  <th>累计收益率</th>
                  <th>较基准</th>
                  <th>年化 XIRR</th>
                  <th>累计盈亏</th>
                  <th>累计投入</th>
                  <th>{amountMode ? "额外补资" : "结转股数"}</th>
                  <th>最大回撤</th>
                  <th>年化波动 / 夏普</th>
                  <th>买入 / 跳过</th>
                  <th>盈利时间</th>
                </tr>
              </thead>
              <tbody>
                {DCA_STRATEGIES.map(strategy => {
                  const row = results.find(item => item.strategy === strategy);
                  const ret = returnPct(row);
                  const profit = profitOf(row);
                  const risk = row?.risk_metrics;
                  const period = row?.account_metrics;
                  return (
                    <tr key={strategy} className={selected === strategy ? "is-selected" : undefined}>
                      <td>
                        <button type="button" className="kline-dca-detail-trigger" disabled={!request}
                          onClick={() => openPanel("data", { mode: "history", strategy, tab: "overview" })}>
                          {strategyLabel(strategy, parameters.reference_symbol)}
                        </button>
                      </td>
                      <td className={`table-cell-numeric ${returnClass(ret)}`}>{formatPercent(ret)}</td>
                      <td className={`table-cell-numeric ${returnClass(row?.excess_return_pp)}`}>
                        {strategy === "fixed" ? "基准" : row?.excess_return_pp != null ? `${signedNumber(row.excess_return_pp)}pp` : "—"}
                      </td>
                      <td className={`table-cell-numeric ${returnClass(row?.xirr_pct)}`}>{formatPercent(row?.xirr_pct)}</td>
                      <td className={`table-cell-numeric ${returnClass(profit)}`}>{signedNumber(profit)}</td>
                      <td className="table-cell-numeric">{formatNumber(row?.invested_amount)}</td>
                      <td className="table-cell-numeric">{amountMode ? formatNumber(row?.supplemental_contributions) : formatQuantity(row?.pending_units)}</td>
                      <td className="table-cell-numeric">{formatPercent(row?.max_drawdown_pct)}</td>
                      <td className="table-cell-numeric">
                        {risk?.annualized_volatility_pct != null ? `${formatPercent(risk.annualized_volatility_pct)} / ${risk.sharpe_ratio?.toFixed(2) ?? "—"}` : "—"}
                      </td>
                      <td className="table-cell-numeric">{row?.status === "ok" ? `${row.buy_count} / ${row.skip_count}` : "—"}</td>
                      <td className="table-cell-numeric">{period ? `${(period.profit_time_pct ?? 0).toFixed(1)}% (${period.profit_days}天)` : "—"}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </section>
      )}
      {comparison.error && <div className="kline-dca-message" role="alert">{comparison.error}<Button size="small" onClick={comparison.refresh}>重试</Button></div>}
      {!request && <p className="kline-dca-message" role="status">等待当前标的和可视日期范围。</p>}
    </div>
  </section>;
}
