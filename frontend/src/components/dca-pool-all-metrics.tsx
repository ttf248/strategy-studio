import type { PoolMode, PoolRow, PoolStrategy } from "@/lib/dca-pools";
import { poolMetricKeys, poolMetricGroup, POOL_METRICS, poolMetricHint } from "@/lib/dca-pool-metrics";
import { PoolMetricValue } from "./dca-pool-columns";
import { PoolMetricHintContent } from "./dca-pools/dca-pool-sort-option";
import { DcaReturnPoint } from "./market-data/dca-return-point";
import { DcaTimeBreakdown } from "./market-data/dca-time-breakdown";

export function DcaPoolAllMetrics({ row, mode, strategy, riskFreeRatePct }: { row: PoolRow; mode: PoolMode; strategy: PoolStrategy; riskFreeRatePct?: number }) {
  const keys = poolMetricKeys(mode, strategy);
  const time = mode === "history" ? row.time_breakdown : row.mean_time_breakdown;
  return <div className="dca-pool-all-metrics">
    <p>已保存的任务摘要 · 金额为 {row.currency || "原币（币种未保存）"} · 缺失字段不按零处理。</p>
    {mode === "rolling" && <p>窗口可能重叠；配对比较仅使用两策略均有效的同起点窗口。历史全盈利期限不代表未来保证。</p>}
    {["收益表现", "风险与回本", "资金与资产", "持仓与执行", "历史窗口与分布"].map(group => {
      const members = keys.filter(key => poolMetricGroup(key) === group);
      return members.length ? <section key={group} aria-label={group}><h3>{group}</h3><dl>{members.map(key => <div key={key} data-metric={key}>
        <dt>{POOL_METRICS[key][0]}</dt><dd><PoolMetricValue row={row} metric={key} riskFreeRatePct={riskFreeRatePct} /></dd>
        <PoolMetricHintContent hint={poolMetricHint(key, riskFreeRatePct)} />
        {key === "xirr_pct" && row.xirr_reason && <small>{row.xirr_reason}</small>}
        {key === "first_recovery_days" && <small>首次回本 {row.first_recovery_date ?? "未保存"} · 持续回本起点 {row.sustained_recovery_date ?? "未保存"}</small>}
      </div>)}</dl></section> : null;
    })}
    {mode === "history" && <section aria-label="收益极值与同日盈亏"><h3>收益极值与同日盈亏</h3><div className="dca-pool-extreme-points">
      <DcaReturnPoint label="最高收益率" point={row.highest_return_point} currency={row.currency} showPrincipal />
      <DcaReturnPoint label="最低收益率" point={row.lowest_return_point} currency={row.currency} showPrincipal />
    </div></section>}
    <section aria-label="盈亏时间"><h3>{mode === "history" ? "盈亏时间 · 自然日" : "过程盈亏时间 · 窗口均值"}</h3>
      {time && (time.observed_days ?? 0) > 0 ? <DcaTimeBreakdown metrics={time} average={mode === "rolling"} /> : <p>未保存</p>}
    </section>
  </div>;
}
