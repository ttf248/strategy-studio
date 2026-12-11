"use client";

import { DcaMetricHint } from "@/components/dca/dca-metric-hint";
import { Table } from "antd";
import type {
  DcaHoldOnlyBenchmark,
  DcaLumpSumBenchmark,
  DcaRecoverySummary,
  DcaRiskMetrics,
  DcaTakeProfitEvent,
} from "@/lib/api-types/dca";
import { formatNumber, formatPercent, formatQuantity, returnClass, signedNumber } from "./dca-format";

function formatRatio(value: number | null | undefined): string {
  return value == null || !Number.isFinite(value) ? "—" : value.toFixed(2);
}

function formatDays(value: number | null | undefined): string {
  return value == null || !Number.isFinite(value) ? "—" : `${Math.round(value)} 天`;
}

export function DcaRiskMetricsGrid({
  metrics,
  title = "波动与风险调整收益",
  compact = false,
  riskFreeRatePct = 0,
}: {
  metrics: DcaRiskMetrics | null | undefined;
  title?: string;
  compact?: boolean;
  riskFreeRatePct?: number;
}) {
  if (!metrics) return null;
  const rf = `Rf = ${riskFreeRatePct}%`;
  const items: Array<[string, string, string?, string?]> = compact
    ? [
        ["年化波动率", formatPercent(metrics.annualized_volatility_pct), undefined, "单位净值日收益率年化标准差（√252）"],
        ["下行波动率", formatPercent(metrics.downside_volatility_pct), undefined, "仅统计负收益日的年化下行波动率"],
        ["夏普比率", formatRatio(metrics.sharpe_ratio), returnClass(metrics.sharpe_ratio), `${rf}，(TWRR 年化 − Rf) / 年化波动率`],
        ["索提诺比率", formatRatio(metrics.sortino_ratio), returnClass(metrics.sortino_ratio), `${rf}，(TWRR 年化 − Rf) / 下行波动率`],
        ["卡玛比率", formatRatio(metrics.calmar_ratio), returnClass(metrics.calmar_ratio), "TWRR 年化 / 最大净值回撤"],
        ["溃疡指数", formatRatio(metrics.ulcer_index), undefined, "衡量回撤深度与持续时间的综合痛感指标（越小越稳）"],
      ]
    : [
        ["时间加权年化 (TWRR)", formatPercent(metrics.twrr_annualized_pct), returnClass(metrics.twrr_annualized_pct), "剥离追加资金影响后的策略单位净值年化收益"],
        ["年化波动率", formatPercent(metrics.annualized_volatility_pct), undefined, "单位净值日收益率年化标准差（√252）"],
        ["下行波动率", formatPercent(metrics.downside_volatility_pct), undefined, "仅统计负收益日的年化下行波动率"],
        [`夏普比率 (${rf})`, formatRatio(metrics.sharpe_ratio), returnClass(metrics.sharpe_ratio), `${rf}，每单位总波动的年化超额收益`],
        ["索提诺比率", formatRatio(metrics.sortino_ratio), returnClass(metrics.sortino_ratio), `${rf}，每单位下行波动的年化超额收益`],
        ["卡玛比率", formatRatio(metrics.calmar_ratio), returnClass(metrics.calmar_ratio), "时间加权年化收益率 / 最大净值回撤"],
        ["溃疡指数 (Ulcer)", formatRatio(metrics.ulcer_index), undefined, "回撤深度与持续时长的均方根，越小越平稳"],
        ["日 VaR (95%)", formatPercent(metrics.var_95_pct), "down-value", "历史 95% 置信度单日最大潜在跌幅"],
        ["日 CVaR / ES (95%)", formatPercent(metrics.cvar_95_pct), "down-value", "最差 5% 交易日的平均单日跌幅"],
        ["单日最大涨幅", formatPercent(metrics.max_daily_gain_pct), "up-value"],
        ["单日最大跌幅", formatPercent(metrics.max_daily_loss_pct), "down-value"],
        ["正收益交易日占比", formatPercent(metrics.positive_day_ratio_pct)],
        ["最大回撤修复天数", metrics.max_drawdown_recovery_days != null ? formatDays(metrics.max_drawdown_recovery_days) : "未修复或无回撤"],
        ["有效收益观察日", `${metrics.observed_return_days} 天`],
      ];

  const groups = compact ? [{ label: "", items }] : [
    { label: "收益质量", items: [items[0], ...items.slice(3, 6), items[11], items[13]] },
    { label: "波动与回撤", items: [items[1], items[2], items[6], items[12]] },
    { label: "极端尾部", items: items.slice(7, 11) },
  ];
  return <section className="dca-risk-section" aria-label={title}>
    <header className="dca-risk-section-head"><h4>{title}</h4><span>基于历史单位净值日收益 · {rf}</span></header>
    {groups.map(group => <section key={group.label} className="dca-risk-group" aria-label={group.label || undefined}>
      {group.label && <h5>{group.label}</h5>}
      <dl className={`dca-risk-grid${compact ? " is-compact" : ""}`}>
        {group.items.map(([label, value, cls, tip]) => <div key={label} title={tip}>
          <dt>{tip ? <DcaMetricHint title={tip}>{label}</DcaMetricHint> : label}</dt>
          <dd className={cls}>{value}</dd>
        </div>)}
      </dl>
    </section>)}
  </section>;
}

export function DcaRecoveryBenchmarkCard({
  recovery,
  benchmark,
  totalProfit,
  totalReturnPct,
  totalCost,
  finalValue,
  currency,
}: {
  recovery: DcaRecoverySummary | null | undefined;
  benchmark: DcaHoldOnlyBenchmark | null | undefined;
  totalProfit?: number | null;
  totalReturnPct?: number | null;
  totalCost?: number | null;
  finalValue?: number | null;
  currency: string;
}) {
  if (!recovery) return null;
  const recoveryStatus = recovery.recovered
    ? recovery.recovery_days != null && recovery.recovery_days > 0
      ? `已回本 · ${recovery.recovery_days} 天（${recovery.recovery_date}）`
      : `期初已盈利（${recovery.recovery_date ?? "起点"}）`
    : "区间末仍未回本";

  const holdStatus = benchmark
    ? benchmark.recovered
      ? benchmark.recovery_days != null && benchmark.recovery_days > 0
        ? `已回本 · ${benchmark.recovery_days} 天（${benchmark.recovery_date}）`
        : "期初已盈利"
      : "区间末仍未回本"
    : "—";

  const speedText =
    recovery.recovered_while_hold_unrecovered
      ? "定投已回本，旧仓不动尚未回本"
      : recovery.recovery_days_saved_vs_hold != null
      ? recovery.recovery_days_saved_vs_hold > 0
        ? `比旧仓不动提前 ${recovery.recovery_days_saved_vs_hold} 天`
        : recovery.recovery_days_saved_vs_hold < 0
        ? `比旧仓不动晚 ${Math.abs(recovery.recovery_days_saved_vs_hold)} 天`
        : "与旧仓不动同日回本"
      : "—";

  return (
    <section className="dca-recovery-card" aria-label="历史回本与旧仓不动对照">
      <header className="dca-risk-section-head">
        <h4>历史回本与旧仓不动对照</h4>
        <span>货币单位：{currency}</span>
      </header>
      <dl className="dca-risk-grid">
        <div>
          <dt>期初持仓成本 / 市值</dt>
          <dd>
            {formatNumber(recovery.opening_cost)} / {formatNumber(recovery.opening_market_value)}
          </dd>
        </div>
        <div>
          <dt>期初浮盈亏</dt>
          <dd className={returnClass(recovery.opening_profit)}>
            {signedNumber(recovery.opening_profit)} ({formatPercent(recovery.opening_return_pct)})
          </dd>
        </div>
        <div>
          <dt>合并总成本 / 期末总资产</dt>
          <dd>
            {formatNumber(totalCost)} / {formatNumber(finalValue)}
          </dd>
        </div>
        <div>
          <dt>定投后账户总盈亏</dt>
          <dd className={returnClass(totalProfit)}>
            {signedNumber(totalProfit)} ({formatPercent(totalReturnPct)})
          </dd>
        </div>
        <div>
          <dt>定投回本结果</dt>
          <dd className={recovery.recovered ? "up-value" : "down-value"}>{recoveryStatus}</dd>
        </div>
        <div>
          <dt>旧仓不动回本结果</dt>
          <dd>{holdStatus}</dd>
        </div>
        <div>
          <dt>回本提速对比</dt>
          <dd className={recovery.recovered_while_hold_unrecovered || (recovery.recovery_days_saved_vs_hold ?? 0) > 0 ? "up-value" : undefined}>
            {speedText}
          </dd>
        </div>
        <div>
          <dt>较旧仓不动超额盈亏</dt>
          <dd className={returnClass(recovery.excess_profit_vs_hold)}>
            {signedNumber(recovery.excess_profit_vs_hold)} {currency}
          </dd>
        </div>
        <div>
          <dt>期间最大总浮亏</dt>
          <dd className="down-value">
            {formatNumber(recovery.max_total_loss_amount)} ({formatPercent(recovery.max_total_loss_pct)})
          </dd>
        </div>
        {benchmark && (
          <div>
            <dt>旧仓不动期末盈亏</dt>
            <dd className={returnClass(benchmark.profit)}>
              {signedNumber(benchmark.profit)} ({formatPercent(benchmark.return_pct)})
            </dd>
          </div>
        )}
      </dl>
    </section>
  );
}

export function DcaLumpSumBenchmarkCard({
  benchmark,
  dcaReturnPct,
  dcaProfit,
  currency,
  riskFreeRatePct = 0,
}: {
  benchmark: DcaLumpSumBenchmark | null | undefined;
  dcaReturnPct?: number | null;
  dcaProfit?: number | null;
  currency: string;
  riskFreeRatePct?: number;
}) {
  if (!benchmark) return null;
  const diffProfit = dcaProfit != null ? dcaProfit - benchmark.profit : null;
  const diffReturn = dcaReturnPct != null && benchmark.return_pct != null ? dcaReturnPct - benchmark.return_pct : benchmark.excess_dca_return_pp;
  return (
    <section className="dca-recovery-card" aria-label="一次性投入基准对照">
      <header className="dca-risk-section-head">
        <h4>与首日一次性投入（Lump Sum）对照</h4>
        <span>同笔本金 {formatNumber(benchmark.invested_amount)} {currency} · 起投日 {benchmark.invest_date}</span>
      </header>
      <dl className="dca-risk-grid">
        <div>
          <dt>一次性投入期末盈亏</dt>
          <dd className={returnClass(benchmark.profit)}>
            {signedNumber(benchmark.profit)} ({formatPercent(benchmark.return_pct)})
          </dd>
        </div>
        <div>
          <dt>定投相对一次性盈亏差</dt>
          <dd className={returnClass(diffProfit)}>
            {signedNumber(diffProfit)} ({signedNumber(diffReturn)} pp)
          </dd>
        </div>
        <div>
          <dt>一次性投入最大本金浮亏</dt>
          <dd className="down-value">{formatPercent(benchmark.max_loss_pct)}</dd>
        </div>
        <div>
          <dt>定投少承受本金浮亏</dt>
          <dd className={returnClass(benchmark.principal_loss_saved_pp)}>
            {benchmark.principal_loss_saved_pp != null ? `${signedNumber(benchmark.principal_loss_saved_pp)} pp` : "—"}
          </dd>
        </div>
        <div>
          <dt><DcaMetricHint title={`夏普比率使用 Rf = ${riskFreeRatePct}%`}>一次性投入年化波动 / 夏普</DcaMetricHint></dt>
          <dd>
            {formatPercent(benchmark.risk_metrics?.annualized_volatility_pct)} / {formatRatio(benchmark.risk_metrics?.sharpe_ratio)}
          </dd>
        </div>
      </dl>
    </section>
  );
}

export function DcaTakeProfitEventsCard({
  events,
  count,
  harvestedCash,
  realizedProfit,
  currency,
}: {
  events?: DcaTakeProfitEvent[];
  count?: number;
  harvestedCash?: number;
  realizedProfit?: number;
  currency: string;
}) {
  if (!count && (!events || events.length === 0)) return null;
  return (
    <section className="dca-risk-section" aria-label="止盈落袋记录">
      <header className="dca-risk-section-head">
        <h4>止盈落袋汇总（{count ?? events?.length ?? 0} 次）</h4>
        <span>
          累计落袋回款 {formatNumber(harvestedCash)} {currency} · 已实现盈亏{" "}
          <strong className={returnClass(realizedProfit)}>{signedNumber(realizedProfit)} {currency}</strong>
        </span>
      </header>
      {events && events.length > 0 && (
        <Table<DcaTakeProfitEvent>
          rowKey={(r) => `${r.date}-${r.units_sold}`}
          size="small"
          pagination={{ pageSize: 5, hideOnSinglePage: true }}
          scroll={{ x: 640 }}
          dataSource={events}
          columns={[
            { title: "止盈日期", dataIndex: "date", width: 105 },
            { title: "触发方式", dataIndex: "mode", render: (v) => (v === "trailing_stop" ? "移动止盈" : "目标止盈") },
            { title: "触发时收益率", dataIndex: "cycle_return_pct", align: "right", render: formatPercent },
            { title: "卖出股数", dataIndex: "units_sold", align: "right", render: formatQuantity },
            { title: "卖出净回款", dataIndex: "proceeds", align: "right", render: formatNumber },
            { title: "已实现盈亏", dataIndex: "realized_profit", align: "right", render: (v) => <span className={returnClass(v)}>{signedNumber(v)}</span> },
          ]}
        />
      )}
    </section>
  );
}
