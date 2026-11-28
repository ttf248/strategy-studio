"use client";
import { Table } from "antd";
import type { StrategyKey } from "@/lib/dca-scenarios";
import { ROLLING_STRATEGIES, rollingDuration, type RollingRow } from "@/lib/dca-rolling";
import { formatNumber, formatPercent } from "./dca-format";
import { DcaTimeBreakdown } from "./dca-time-breakdown";

export function DcaTimeExposure({ rows, months, selectedStrategy, onSelect }: { rows: RollingRow[]; months: number; selectedStrategy: StrategyKey; onSelect: (strategy: StrategyKey) => void }) {
  return <section className="dca-rolling-section" aria-label="持有过程中的盈亏时间">
    <h3>持有{rollingDuration(months)} · 盈亏时间</h3>
    <p>各有效起点的平均值，不等于到期胜率。</p>
    <div className="dca-time-cards">{ROLLING_STRATEGIES.map(strategy => {
      const row = rows.find(item => item.strategy === strategy.key);
      const exposure = row?.time_exposure;
      const available = exposure?.observed_days.mean != null;
      return <article key={strategy.key} aria-label={`${strategy.label}盈亏时间`} className={selectedStrategy === strategy.key ? "is-selected" : ""}
        onClick={event => { const control = (event.target as HTMLElement).closest("button, a, [tabindex]"); if (!control || !event.currentTarget.contains(control)) onSelect(strategy.key); }}>
        <h4><button type="button" className="dca-algorithm-choice" aria-pressed={selectedStrategy === strategy.key} onClick={() => onSelect(strategy.key)}>{strategy.label}</button></h4>
        {available ? <>
          <DcaTimeBreakdown average metrics={{ observed_days: exposure.observed_days.mean!,
            profit_days: exposure.profit_days.mean!, flat_days: exposure.flat_days.mean!, loss_days: exposure.loss_days.mean!,
            profit_time_pct: exposure.profit_time_pct.mean, flat_time_pct: exposure.flat_time_pct.mean, loss_time_pct: exposure.loss_time_pct.mean }} />
          <p>平均观察 {formatNumber(exposure.observed_days.mean)} 天 · {row?.sample_count.toLocaleString()} 个有效起点</p>
        </> : <p>暂无有效窗口，无法统计盈亏时间。</p>}
      </article>;
    })}</div>
    <details><summary>累计时间与连续时间的分布</summary>
      <p>P50 为中位数，P90 表示 90% 的有效窗口不超过该值。不同指标的分位数来自各自分布，不能相加。</p>
      <Table rowKey="strategy" size="small" dataSource={rows} pagination={false} scroll={{ x: 1050 }} columns={[
        { title: "算法", dataIndex: "strategy", render: key => ROLLING_STRATEGIES.find(s => s.key === key)?.label },
        { title: "累计盈利天数 P50 / P90 / 最大值", render: (_, r) => `${formatNumber(r.time_exposure.profit_days.p50)} / ${formatNumber(r.time_exposure.profit_days.p90)} / ${formatNumber(r.time_exposure.profit_days.maximum)}` },
        { title: "累计亏损天数 P50 / P90 / 最大值", render: (_, r) => `${formatNumber(r.time_exposure.loss_days.p50)} / ${formatNumber(r.time_exposure.loss_days.p90)} / ${formatNumber(r.time_exposure.loss_days.maximum)}` },
        { title: "亏损时间占比 P50 / P90 / 最大值", render: (_, r) => `${formatPercent(r.time_exposure.loss_time_pct.p50)} / ${formatPercent(r.time_exposure.loss_time_pct.p90)} / ${formatPercent(r.time_exposure.loss_time_pct.maximum)}` },
        { title: "最长连续盈利天数 P50 / P90 / 最大值", render: (_, r) => `${formatNumber(r.risk.longest_profit_days.p50)} / ${formatNumber(r.risk.longest_profit_days.p90)} / ${formatNumber(r.risk.longest_profit_days.maximum)}` },
        { title: "最长连续亏损天数 P50 / P90 / 最大值", render: (_, r) => `${formatNumber(r.risk.longest_loss_days.p50)} / ${formatNumber(r.risk.longest_loss_days.p90)} / ${formatNumber(r.risk.longest_loss_days.maximum)}` },
      ]} />
    </details>
    <details className="kline-dca-explanation"><summary>计算说明</summary>
      <p>按自然日统计，首笔注资日与到期日均计入；注资前的等待时间不计入。每日收盘后以账户总资产减累计投入按分判断盈亏，休市日沿用前一交易日状态，含现金、已计入股息、费用与滑点。盈利、持平、亏损天数合计为观察天数，显示值可能有四舍五入差异。</p>
    </details>
  </section>;
}
