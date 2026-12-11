"use client";
import { useMemo, useState } from "react";
import { Button, InputNumber, Select, Table } from "antd";
import type { DcaDetailsResponse } from "@/lib/api-types/dca";
import { buildExitChart, exitQuotes, firstExitAtTarget } from "@/lib/dca-exit";
import { ThemedECharts } from "@/components/themed-echarts";
import { DcaExitSummary } from "./dca-exit-summary";
import { formatNumber, formatPercent, strategyLabel } from "./dca-format";

export function DcaExitAnalysis({ data }: { data: DcaDetailsResponse }) {
  const [target, setTarget] = useState(5);
  const [selectedDate, setSelectedDate] = useState<string | null>(null);
  const quotes = useMemo(() => exitQuotes(data.equity_curve), [data.equity_curve]);
  const option = useMemo(() => buildExitChart(quotes, target), [quotes, target]);
  const summary = data.result.exit_analysis;
  if (!summary) return null;
  const firstTarget = firstExitAtTarget(quotes, target);
  const initialDate = summary.first_rebound_exit?.date ?? summary.first_profitable_exit?.date;
  const selected = quotes.find(quote => quote.date === selectedDate) ?? quotes.find(quote => quote.date === initialDate) ?? quotes.at(-1);
  return <section className="dca-exit-analysis" aria-label="反弹盈利窗口与退出估算">
    <h3>{strategyLabel(data.result.strategy, data.reference_symbol)} · 反弹与提前退出</h3>
    <DcaExitSummary analysis={summary} currency={data.currency} />
    <p className="kline-dca-note">按收盘价清仓估算，已扣退出费用与滑点。</p>
    <div className="dca-exit-controls"><label>目标净收益率<InputNumber aria-label="退出目标净收益率" min={0} max={10000} step={.5} value={target} onChange={value => { if (value != null) setTarget(value); }} />%</label>
      <span aria-live="polite">{firstTarget ? `首次达到：${firstTarget.date} · ${formatPercent(firstTarget.net_return_pct)}` : "截至观察期末未达到目标"}</span>
      <Button size="small" disabled={!firstTarget} onClick={() => setSelectedDate(firstTarget!.date)}>查看首次达标日</Button></div>
    {quotes.length > 0 && <>
      <ThemedECharts notMerge option={option} style={{ height: 300 }} onEvents={{ click: (event: { dataIndex?: number; seriesType?: string }) => {
        if (event.seriesType === "line" && event.dataIndex != null && quotes[event.dataIndex]) setSelectedDate(quotes[event.dataIndex].date);
      } }} />
      <p className="kline-dca-note">点击曲线查看当日估算；目标 0% 为严格盈利。</p>
      <label className="dca-exit-date">退出估值日期<Select aria-label="退出估值日期" showSearch optionFilterProp="label" value={selected?.date} onChange={setSelectedDate}
        options={quotes.map(quote => ({ value: quote.date, label: quote.date }))} /></label>
      {selected && <dl className="kline-dca-detail-metrics" aria-label="所选日退出估算">
        <div><dt>截至该日累计注资</dt><dd>{formatNumber(selected.invested_amount)} {data.currency}</dd></div>
        <div><dt>账面盈亏</dt><dd>{formatNumber(selected.gross_profit)}</dd></div>
        <div><dt>估算卖出费用</dt><dd>{formatNumber(selected.estimated_sell_fee)}</dd></div>
        <div><dt>估算卖出滑点成本</dt><dd>{formatNumber(selected.estimated_slippage_cost)}</dd></div>
        <div><dt>估算可取回总额（含现金）</dt><dd>{formatNumber(selected.estimated_exit_value)}</dd></div>
        <div><dt>扣退出成本后盈亏</dt><dd>{formatNumber(selected.net_profit)} · {formatPercent(selected.net_return_pct)}</dd></div>
      </dl>}
    </>}
    <h4>逐段盈利退出窗口</h4>
    <Table rowKey="start_date" size="small" pagination={{ pageSize: 8, hideOnSinglePage: true }} scroll={{ x: 1000 }} dataSource={data.account_history.exit_windows}
      locale={{ emptyText: "观察期内没有扣退出成本后盈利的窗口" }} columns={[
        { title: "首次可盈利估值日", dataIndex: "start_date", render: value => <Button size="small" type="link" onClick={() => setSelectedDate(value)}>{value}</Button> },
        { title: "状态持续至（含休市）", dataIndex: "end_date" }, { title: "持续自然日", dataIndex: "days" },
        { title: "窗口来源", render: (_, row) => row.after_loss ? "亏损后转正" : "此前未亏损" },
        { title: "窗口内最高收益日（事后）", render: (_, row) => <Button size="small" type="link" onClick={() => setSelectedDate(row.peak.date)}>{row.peak.date}</Button> },
        { title: "当日退出估算盈亏 / 收益率", render: (_, row) => `${formatNumber(row.peak.net_profit)} / ${formatPercent(row.peak.net_return_pct)}` },
        { title: "之后不再盈利", render: (_, row) => row.closed_on ?? `仍盈利（截至 ${data.valuation_date}）` },
      ]} />
    <details className="kline-dca-explanation"><summary>计算说明</summary>
      <p className="kline-dca-note">按每日收盘后停止定投并一次清仓估算，使用当日累计注资、持仓和现金，不计后续投入；卖出费率 {data.parameters.fee_rate_bps} bp、最低 {formatNumber(data.parameters.minimum_fee)}、滑点 {data.parameters.slippage_bps} bp，沿用当前参数。未模拟税费、成交量、整手、限价及实际成交限制。</p>
      <p className="kline-dca-note">窗口按扣退出成本后的收益严格大于零划分，休市延续最近估值状态，休市日期不代表可下单。最高收益日依赖事后完整行情，不能作为当时已知的卖点；本页评估历史机会，不自动执行止盈。</p>
    </details>
  </section>;
}
