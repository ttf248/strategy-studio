"use client";

import { DcaAnnualizedReturn } from "./dca-annualized-return";
import { Button } from "antd";
import type { DcaWorkspace } from "@/hooks/use-dca-workspace";
import { DCA_STRATEGIES, formatQuantity, formatNumber, formatPercent, signedNumber, returnClass, strategyLabel } from "./dca-format";
import { DcaRangeControl } from "./dca-range-control";
import { DcaFormulaPopover } from "./dca-formula-popover";
import { DcaTimeBreakdown } from "./dca-time-breakdown";
import { DcaPerformanceSummary } from "./dca-performance-summary";

export function DcaComparisonPanel({ workspace, presentation = "sidebar" }: { workspace: DcaWorkspace; presentation?: "sidebar" | "expanded" }) {
  const { parameters, request, comparison: resource, openPanel } = workspace;
  const chartStrategy = workspace.mode === "history" ? workspace.strategy : null;
  const amountMode = parameters.investment_mode !== "quantity";
  const formulaSettings = { baseQuantity: parameters.base_quantity ?? resource.data?.parameters.base_quantity ?? null, maWindow: parameters.ma_window,
    danjuanMode: parameters.danjuan_mode,
    feeRate: parameters.fee_rate_bps, minimumFee: parameters.minimum_fee, orderRule: resource.data?.order_rule,
    parameters: resource.data?.parameters ?? parameters, currency: resource.data?.currency || "币种待确认" };

  return (
    <section className="kline-side-panel kline-side-panel-dca" aria-label="定投收益对比">
      <header className="kline-side-head kline-dca-head">
        <span>历史定投对比</span>
        <button type="button" className="kline-dca-detail-trigger" aria-label="打开定投分析" disabled={!request} onClick={() => openPanel("data", { mode: "history" })}>收益明细 ↗</button>
      </header>
      <div className="kline-dca-body" aria-live="polite" aria-busy={resource.loading}>
        <DcaRangeControl workspace={workspace} />
        <p className="kline-dca-note" aria-label="定投数量口径">
          {amountMode ? `${parameters.investment_mode === "ideal_amount" ? "理想金额 · 小数份额" : "定额金额 · 自动补资"} · 基准 ${formatNumber(resource.data?.parameters.base_amount)} ${resource.data?.currency ?? ""}` : `定股数 · 基准 ${formatQuantity(formulaSettings.baseQuantity)} 股（份）`} · 本金因策略而异
          {" "}<button type="button" className="kline-dca-detail-trigger" disabled={!request}
            onClick={() => openPanel("settings", { mode: "history" })}>定投设置</button>
        </p>
        <p className="kline-dca-note">区间末 {resource.data?.valuation_date ?? "—"} · 金额单位 {resource.data?.currency ?? "—"}</p>
        <p className="kline-dca-note">期间高低点 · 截至当日累计值</p>
        <dl className="kline-dca-summary" aria-label="定投策略收益率">
          {DCA_STRATEGIES.map((strategy) => {
            const result = resource.data?.strategies.find((item) => item.strategy === strategy);
            const value = result?.status === "ok" ? result.return_pct : null;
            const annualized = result?.status === "ok" ? result.xirr_pct : null;
            const profit = result?.status === "ok" ? result.profit : null;
            const label = strategyLabel(strategy, parameters.reference_symbol);
            return (
              <div key={strategy} className={chartStrategy === strategy ? "is-chart-selected" : ""}
                onClick={(event) => {
                  const control = (event.target as HTMLElement).closest("button, a, [tabindex]");
                  if (!control || !event.currentTarget.contains(control)) workspace.selectHistoryChartStrategy(strategy);
                }}>
                <dt><DcaFormulaPopover strategy={strategy} settings={formulaSettings} /><button className="kline-dca-detail-trigger" disabled={!request} onClick={() => openPanel("data", { mode: "history", strategy, tab: "overview" })} aria-label={`查看${strategyLabel(strategy, parameters.reference_symbol)}收益与执行明细`}><span aria-hidden="true">明细 ↗</span></button></dt>
                <dd className="kline-dca-endpoint">
                  <span className="kline-dca-return-metric" role="group" aria-label={`${label}期末盈亏`} title="截至区间末的总资产减累计投入本金，包含现金、股息和已发生费用。">
                    <span className="kline-dca-return-label">期末盈亏</span>
                    <strong className={`kline-dca-metric-value ${returnClass(profit)}`}>{resource.loading ? "计算中…" : signedNumber(profit)}</strong>
                  </span>
                  <span className="kline-dca-return-metric" role="group" aria-label={`${label}累计投入本金`}>
                    <span className="kline-dca-return-label">累计投入本金</span>
                    <span className="kline-dca-principal">{resource.loading ? "计算中…" : formatNumber(result?.status === "ok" ? result.invested_amount : null)}</span>
                  </span>
                </dd>
                <dd>
                  <span className="kline-dca-return-metric" role="group" aria-label={`${label}累计收益率`} title={result?.reason ?? "账户累计收益 / 累计注资"}>
                    <span className="kline-dca-return-label">期末收益率</span>
                    <span className={`kline-dca-metric-value ${returnClass(value)}`}>{resource.loading ? "计算中…" : formatPercent(value)}</span>
                  </span>
                  <DcaAnnualizedReturn value={annualized} reason={result?.xirr_reason || result?.reason}
                    loading={resource.loading} label="年化 IRR" ariaLabel={`${label}年化收益率`} />
                </dd>
                <dd className="kline-dca-quantity-note">
                  {!resource.loading && result?.status === "ok" && <button type="button" className="kline-dca-detail-trigger" aria-label={`查看${label}数量执行记录`}
                    onClick={() => openPanel("data", { mode: "history", strategy, tab: "transactions" })}>
                    {amountMode ? `其中额外补资 ${formatNumber(result.supplemental_contributions)}` : `结转 ${formatQuantity(result.pending_units)} 股`} ↗
                  </button>}
                </dd>
                <dd className="kline-dca-extrema-note">
                  <DcaPerformanceSummary result={result} currency={resource.data?.currency ?? ""}
                    compact={presentation} loading={resource.loading} error={Boolean(resource.error)} />
                </dd>
                <dd className="kline-dca-time-summary" aria-label={`${label}区间盈亏时间`}>
                  {resource.loading ? <span>盈亏时间计算中…</span>
                    : result?.status === "ok" && result.account_metrics && result.account_metrics.observed_days > 0
                    ? <DcaTimeBreakdown compact metrics={result.account_metrics} />
                    : <span>{result?.reason ?? "尚无可统计的盈亏时间"}</span>}
                </dd>
                <button type="button" className="kline-dca-chart-select" aria-pressed={chartStrategy === strategy}
                  aria-label={`图表选择${label}`} onClick={() => workspace.selectHistoryChartStrategy(strategy)}>
                  {chartStrategy === strategy ? "图表已选择" : "在图表中选择"}
                </button>
              </div>
            );
          })}
        </dl>
        {!workspace.chartEnabled && <p className="kline-dca-note">日 K 支持买入点与收益副图。</p>}
        {resource.error ? <div className="kline-dca-message" role="alert">{resource.error}<Button size="small" aria-label="重试" onClick={resource.refresh}>重试</Button></div>
          : !request ? <p className="kline-dca-message" role="status">等待当前标的和可视日期范围。</p> : null}
      </div>
    </section>
  );
}
