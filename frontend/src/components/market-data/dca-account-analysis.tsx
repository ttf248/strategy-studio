"use client";
import { useState } from "react";
import { Segmented, Table } from "antd";
import { ThemedECharts } from "@/components/themed-echarts";
import type { DcaDetailsResponse } from "@/lib/api-types/dca";
import { formatNumber, formatPercent, formatQuantity } from "./dca-format";
import { DcaExitAnalysis } from "./dca-exit-analysis";
import { DcaRecoveryBenchmarkCard, DcaRiskMetricsGrid } from "./dca-risk-metrics-card";

export function DcaAccountAnalysis({ data }: { data: DcaDetailsResponse }) {
  const [view, setView] = useState("风险画像");
  const m = data.result.account_metrics;
  if (!m) return <p>暂无资金与风险记录。</p>;
  const metrics = [
    ["当前持股", formatQuantity(data.result.units)], ["平均持仓成本", formatNumber(m.average_cost)], ["账户回本价格", formatNumber(m.break_even_price)],
    ["单期最大投入", formatNumber(m.max_single_contribution)], ["最大月投入", formatNumber(m.max_monthly_contribution)],
    ["累计额外补资", formatNumber(data.result.supplemental_contributions)],
    ...(data.parameters.investment_mode !== "quantity" ? [["累计少投节省", formatNumber(m.saved_contributions)]] : []),
    ["较常规净投入差", formatNumber(data.result.net_contribution_vs_fixed)],
    ["平均资金占用", formatNumber(m.average_invested_amount)], [`资金占用积数（${data.currency}·天）`, formatNumber(m.capital_days)],
    ["资金占用天数", `${m.funding_days} 天`], ["最大本金浮亏", formatNumber(m.max_loss_amount)], ["最大本金亏损比例", formatPercent(m.max_loss_pct)],
    ["最大净值回撤", formatPercent(data.result.max_drawdown_pct)], ["最长连续亏损", `${m.longest_loss_days} 天`], ["当前连续亏损", `${m.current_loss_days} 天`],
    ["盈亏观察天数", `${m.observed_days} 天`],
    ["累计盈利时间", `${m.profit_days} 天 · ${formatPercent(m.profit_time_pct)}`],
    ["累计持平时间", `${m.flat_days} 天 · ${formatPercent(m.flat_time_pct)}`],
    ["累计亏损时间", `${m.loss_days} 天 · ${formatPercent(m.loss_time_pct)}`],
    ["最长连续盈利", `${m.longest_profit_days} 天`],
    ["首次亏损后回本", m.first_recovery_days != null ? `${m.first_recovery_days} 天 · ${m.first_recovery_date}` : m.has_loss ? "观察期内未回本" : "未发生亏损"],
    ["观察期内持续回本起点", m.sustained_recovery_date ?? (m.has_loss ? "尚未持续回本" : "未发生亏损")],
  ];
  return <section aria-label="资金需求与亏损经历">
    <Segmented block aria-label="资金与亏损视图" value={view} onChange={setView} options={["风险画像", "提前退出", "资金与回本"]} />
    {view === "资金与回本" && <>
    <DcaRecoveryBenchmarkCard
      recovery={data.result.recovery_summary}
      benchmark={data.hold_only_benchmark}
      totalProfit={data.result.total_profit}
      totalReturnPct={data.result.total_return_pct}
      totalCost={data.result.total_cost}
      finalValue={data.result.final_value}
      currency={data.currency}
    />
    <dl className="kline-dca-detail-metrics">{metrics.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
    <details className="kline-dca-explanation"><summary>计算说明</summary>
      <p className="kline-dca-note">平均资金占用＝累计注资按自然日加权的积数÷首笔投入至估值日的天数，包含未成交现金；不足一天不计算平均值。账户回本价格＝max（累计投入－现金，0）÷当前持股，不含未来卖出费用。平均持仓成本只计买入成本与费用。</p>
      <p className="kline-dca-note">本金亏损按总资产减累计投入计算，净值回撤剔除追加本金，两者含义不同。初始零收益不算回本；亏损按分判定，持续时间按自然日计。未回本区间截至当前估值日，持续回本只描述已观察历史。</p>
      <p className="kline-dca-note">累计盈亏时间从首笔注资日算至估值日，含首尾两日；休市日沿用前一交易日收盘状态。盈利、持平与亏损天数合计为盈亏观察天数，累计亏损天数包含多次亏损，区别于最长连续亏损。</p>
    </details>
    </>}
    {view === "风险画像" && <>
    <DcaRiskMetricsGrid metrics={data.result.risk_metrics} riskFreeRatePct={data.parameters.risk_free_rate_pct} title="波动率与风险调整收益（完整指标）" />
    <ThemedECharts notMerge style={{ height: 260 }} option={{ animation: false, tooltip: { trigger: "axis", confine: true },
      grid: { left: 65, right: 20, top: 30, bottom: 55 }, xAxis: { type: "category", data: data.equity_curve.map(p => p.date) },
      yAxis: { type: "value", name: `本金浮亏 · ${data.currency}` }, dataZoom: [{ type: "inside" }, { type: "slider", height: 18, bottom: 0 }],
      series: [{ name: "本金浮亏金额", type: "line", showSymbol: false, areaStyle: { opacity: .15 },
        data: data.equity_curve.map(p => Math.min(0, p.profit)), lineStyle: { color: "var(--series-teal)" } }] }} />
    <h4>历史水下净值回撤曲线（Underwater Chart）</h4>
    <ThemedECharts notMerge style={{ height: 230 }} option={{ animation: false, tooltip: { trigger: "axis", confine: true, valueFormatter: (v: number | null) => v == null ? "—" : `${v.toFixed(2)}%` },
      grid: { left: 56, right: 20, top: 26, bottom: 52 }, xAxis: { type: "category", data: data.equity_curve.map(p => p.date) },
      yAxis: { type: "value", max: 0, axisLabel: { formatter: "{value}%" } }, dataZoom: [{ type: "inside" }, { type: "slider", height: 18, bottom: 0 }],
      series: [{ name: "净值回撤", type: "line", showSymbol: false, areaStyle: { opacity: .18, color: "var(--down)" },
        data: data.equity_curve.map(p => p.drawdown_pct != null ? -Math.abs(p.drawdown_pct) : null),
        lineStyle: { color: "var(--down)", width: 1.5 }, itemStyle: { color: "var(--down)" } }] }} />
    </>}
    {view === "提前退出" && <DcaExitAnalysis data={data} />}
    {view === "资金与回本" && <>
    <h4>月度资金需求 · {data.currency}</h4>
    <Table rowKey="month" size="small" dataSource={data.account_history.monthly_contributions} pagination={{ pageSize: 12, hideOnSinglePage: true }} scroll={{ x: 650 }}
      columns={[{ title: "月份", dataIndex: "month" }, { title: "实际投入", dataIndex: "contribution", render: formatNumber },
        { title: "基础投入", dataIndex: "base_contribution", render: formatNumber }, { title: "额外补资", dataIndex: "supplemental_contribution", render: formatNumber },
        ...(data.parameters.investment_mode !== "quantity" ? [{ title: "少投节省", dataIndex: "saved_contribution", render: formatNumber }] : [])]} />
    <h4>亏损与回本区间</h4>
    <Table rowKey="start_date" size="small" dataSource={data.account_history.loss_periods} pagination={{ pageSize: 10, hideOnSinglePage: true }} scroll={{ x: 500 }}
      columns={[{ title: "开始亏损", dataIndex: "start_date" }, { title: "回本日期", dataIndex: "recovery_date", render: v => v ?? `尚未回本（截至 ${data.valuation_date}）` },
        { title: "持续自然日", dataIndex: "days" }, { title: "状态", dataIndex: "ongoing", render: v => v ? "观察尚未结束" : "已回本" }]} />
    </>}
  </section>;
}
