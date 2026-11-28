"use client";
import type { StrategyKey } from "@/lib/dca-scenarios";
import type { DcaComparisonResponse } from "@/lib/api-types/dca";
import { DCA_STRATEGIES, strategyLabel } from "./dca-format";
import { DcaTimeBreakdown } from "./dca-time-breakdown";

export function DcaIntervalExposure({ data, selectedStrategy, onSelect }: { data: DcaComparisonResponse; selectedStrategy: StrategyKey; onSelect: (strategy: StrategyKey) => void }) {
  return <section className="dca-rolling-section" aria-label="当前区间盈亏时间">
    <h3>区间盈亏时间</h3>
    <p>{data.data_start_date} ～ {data.valuation_date} · 自然日</p>
    <div className="dca-time-cards">{DCA_STRATEGIES.map(strategy => {
      const row = data.strategies.find(item => item.strategy === strategy);
      const metrics = row?.account_metrics;
      const label = strategyLabel(strategy, data.reference_symbol);
      return <article key={strategy} aria-label={`${label}区间盈亏时间`} className={selectedStrategy === strategy ? "is-selected" : ""}
        onClick={event => { const control = (event.target as HTMLElement).closest("button, a, [tabindex]"); if (!control || !event.currentTarget.contains(control)) onSelect(strategy); }}>
        <h4><button type="button" className="dca-algorithm-choice" aria-pressed={selectedStrategy === strategy} onClick={() => onSelect(strategy)}>{label}</button></h4>
        {row?.status === "ok" && metrics && metrics.observed_days > 0 ? <>
          <DcaTimeBreakdown metrics={metrics} />
          <p>观察 {metrics.observed_days.toLocaleString()} 天 · 最长连续盈利 {metrics.longest_profit_days.toLocaleString()} 天 · 最长连续亏损 {metrics.longest_loss_days.toLocaleString()} 天</p>
        </> : <p>{row?.reason ?? "区间内尚无注资，无法统计盈亏时间。"}</p>}
      </article>;
    })}</div>
    <details className="kline-dca-explanation"><summary>计算说明</summary>
      <p>按自然日统计，首笔注资日至实际估值日含首尾两日；注资前等待不计入。账户总资产减累计投入按分判断盈亏，休市沿用前一交易日收盘状态，含现金、已到账股息、费用与滑点。三类天数之和等于观察天数，累计亏损可包含多次亏损区间。</p>
    </details>
  </section>;
}
