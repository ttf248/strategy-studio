"use client";

import { useState, type ReactNode } from "react";
import { Alert, Button, Empty, Skeleton, Tabs } from "antd";
import { BarChartOutlined, CalendarOutlined, FundOutlined, HistoryOutlined } from "@ant-design/icons";
import type { DcaDetailsResponse } from "@/lib/api-types/dca";
import { buildPoolKlineHandoffHref, poolKlineHref, type PoolResults, type PoolJob, type PoolStrategy, type PoolRow } from "@/lib/dca-pools";
import { DcaPoolAllMetrics } from "./dca-pool-all-metrics";
import { buildRecoveryHistogramChart, buildRollingChart, buildRollingFanChart, rollingDuration, rollingChartMonth, type RollingResult } from "@/lib/dca-rolling";
import { initialDcaRecordView } from "@/lib/dca-record-navigation";
import { usePoolResource } from "@/hooks/use-dca-pools";
import { DcaEquityChart } from "./market-data/dca-equity-chart";
import { DcaPerformanceSummary } from "./market-data/dca-performance-summary";
import { DcaExecutionRecords } from "./market-data/dca-execution-records";
import { DcaRollingExtrema, type RollingWindowSelection } from "./market-data/dca-rolling-extrema";
import {
  DcaLumpSumBenchmarkCard,
  DcaRecoveryBenchmarkCard,
  DcaRiskMetricsGrid,
  DcaTakeProfitEventsCard,
} from "./market-data/dca-risk-metrics-card";
import { formatNumber, formatPercent, returnClass, signedNumber } from "./market-data/dca-format";
import { ThemedECharts } from "./themed-echarts";

export function DcaPoolDetail({ job, symbol, strategy, months, summary, onMonthsChange, initialStrategy, initialMonths }: {
  job: PoolJob; symbol: string; strategy: PoolStrategy; months: number; summary: PoolRow; initialStrategy: PoolStrategy; initialMonths: number; onMonthsChange: (months: number) => void;
}) {
  const [revision, setRevision] = useState(0);
  const [tab, setTab] = useState("overview");
  const detail = usePoolResource<DcaDetailsResponse | RollingResult>(
    ["succeeded", "insufficient"].includes(summary.status) ? `/api/dca-pools/jobs/${job.id}/items/${encodeURIComponent(symbol)}?strategy=${strategy}` : null, 0, revision);
  const alternateSummary = initialStrategy !== strategy || (job.mode === "rolling" && initialMonths !== months) || !summary.data_start_date && summary.status === "succeeded";
  const filters = new URLSearchParams({ strategy, months: String(months), query: symbol, page_size: "100" });
  const selectedSummary = usePoolResource<PoolResults>(alternateSummary ? `/api/dca-pools/jobs/${job.id}/results?${filters}` : null, 0, revision);
  const summaryRow = alternateSummary ? selectedSummary.data?.items.find(item => item.symbol === symbol) : summary;
  const complete = !summaryRow ? selectedSummary.error ? <Alert type="error" showIcon title={selectedSummary.error}
    action={<Button onClick={() => setRevision(value => value + 1)}>重试</Button>} /> : <Skeleton active />
    : <DcaPoolAllMetrics row={summaryRow} mode={job.mode} strategy={strategy} riskFreeRatePct={job.parameters.risk_free_rate_pct} />;
  if (!detail.data) return <div className="dca-pools-detail"><Tabs activeKey={tab} onChange={setTab} items={[
    { key: "overview", label: "收益研究", children: detail.error ? <Alert type="error" showIcon title={detail.error} action={<Button onClick={() => setRevision(v => v + 1)}>重试</Button>} />
      : !["succeeded", "insufficient"].includes(summary.status) ? <Alert type="info" title={summary.reason || "当前结果尚未完成"} />
        : <div className="dca-pools-detail-loading" role="status" aria-label="正在读取研究明细"><Skeleton active paragraph={{ rows: 8 }} /></div> },
    { key: "complete", label: "完整指标", children: complete },
  ]} /></div>;
  const data = detail.data;
  return <div className="dca-pools-detail">
    <div className="dca-pools-detail-context">
      <span className="dca-pools-detail-period"><CalendarOutlined aria-hidden />{data.data_start_date ?? "—"}<span>至</span>{"valuation_date" in data ? data.valuation_date ?? "—" : data.data_end_date}</span>
      <span className="dca-pools-detail-currency">{data.currency}</span>
      <span className="dca-pools-detail-source">使用任务行情快照</span>
      <a href={`${poolKlineHref(symbol)}&dca_mode=${job.mode}`} onClick={event => { event.currentTarget.href = buildPoolKlineHandoffHref(job, symbol, strategy, "pool-detail", months); }}>在 K 线定投打开 ↗</a>
    </div>
    {job.mode === "history" ? <HistoryDetail riskFreeRatePct={job.parameters.risk_free_rate_pct} data={data as DcaDetailsResponse} complete={complete} tab={tab} onTab={setTab} />
      : <RollingDetail job={job} onMonthsChange={onMonthsChange} data={data as RollingResult} symbol={symbol} strategy={strategy} months={months} complete={complete} tab={tab} onTab={setTab} />}
  </div>;
}

function HistoryDetail({ data, complete, tab, onTab, riskFreeRatePct }: { riskFreeRatePct?: number; data: DcaDetailsResponse; complete: ReactNode; tab: string; onTab: (tab: string) => void }) {
  const [view, setView] = useState(initialDcaRecordView);
  const result = data.result;
  return <Tabs className="dca-pools-detail-tabs" activeKey={tab} onChange={onTab} items={[
    { key: "overview", label: "收益概览", icon: <FundOutlined aria-hidden />, children: <div className="dca-pools-detail-overview">
      {result.status === "ok" ? <dl className="dca-pools-detail-kpis" aria-label="期末表现">
        <div className="dca-pools-detail-kpi-primary"><dt>期末收益率</dt><dd className={returnClass(result.return_pct)}>{formatPercent(result.return_pct)}</dd><small>年化 IRR <span title={result.xirr_reason ?? undefined}>{formatPercent(result.xirr_pct)}</span></small></div>
        <div><dt>期末盈亏 <span>{data.currency}</span></dt><dd className={returnClass(result.profit)}>{formatNumber(result.profit)}</dd><small>按期末收盘估值</small></div>
        <div><dt>累计投入 <span>{data.currency}</span></dt><dd>{formatNumber(result.invested_amount)}</dd><small>含额外补资 {formatNumber(result.supplemental_contributions)}</small></div>
        <div><dt>期末总资产 <span>{data.currency}</span></dt><dd>{formatNumber(result.final_value)}</dd><small>持仓市值与现金合计</small></div>
      </dl> : <Alert type="info" showIcon title={result.reason || "当前区间没有可展示的定投结果"} />}
      <DcaRecoveryBenchmarkCard
        recovery={result.recovery_summary}
        benchmark={data.hold_only_benchmark}
        totalProfit={result.total_profit}
        totalReturnPct={result.total_return_pct}
        totalCost={result.total_cost}
        finalValue={result.final_value}
        currency={data.currency}
      />
      <DcaLumpSumBenchmarkCard
        benchmark={data.lump_sum_benchmark}
        riskFreeRatePct={riskFreeRatePct}
        dcaReturnPct={result.return_pct}
        dcaProfit={result.profit}
        currency={data.currency}
      />
      <DcaTakeProfitEventsCard
        events={data.take_profit_events}
        count={result.take_profit_count}
        harvestedCash={result.harvested_cash}
        realizedProfit={result.realized_profit}
        currency={data.currency}
      />
      <DcaRiskMetricsGrid riskFreeRatePct={riskFreeRatePct} metrics={result.risk_metrics} title="波动率与风险调整收益" />
      <section className="dca-pools-detail-section" aria-label="收益走势">
        <header className="dca-pools-detail-section-heading"><h3>收益走势</h3><span>观察累计收益与资金投入</span></header>
        {data.equity_curve.length ? <DcaEquityChart points={data.equity_curve} currency={data.currency} /> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="当前区间暂无收益曲线" />}
      </section>
    </div> },
    { key: "extremes", label: "区间极值", icon: <BarChartOutlined aria-hidden />, children: <div className="dca-pools-detail-section dca-pools-detail-extremes">
      <DcaPerformanceSummary result={result} currency={data.currency} />
    </div> },
    { key: "records", label: "执行记录", icon: <HistoryOutlined aria-hidden />, children: <div className="dca-pools-detail-section dca-pools-detail-records">
      <header className="dca-pools-detail-section-heading"><h3>定投执行记录 <span className="dca-pools-detail-count">{data.transactions.length}</span></h3><span>金额 · {data.currency} / 展开每期查看成交说明</span></header>
      <DcaExecutionRecords data={data} automaticBase={false} view={view} onChange={patch => setView(previous => ({ ...previous, ...patch }))} />
    </div> },
    { key: "complete", label: "完整指标", children: complete },
  ]} />;
}

function RollingDetail({ data, symbol, strategy, months, complete, tab, onTab, job, onMonthsChange }: {
  job: PoolJob; onMonthsChange: (months: number) => void;
  data: RollingResult; symbol: string; strategy: PoolStrategy; months: number; complete: ReactNode; tab: string; onTab: (tab: string) => void;
}) {
  const [windowSelection, setSelectedWindow] = useState<{ months: number; strategy: PoolStrategy; selection: RollingWindowSelection }>();
  const selectedWindow = windowSelection?.months === months && windowSelection.strategy === strategy ? windowSelection.selection : null;
  const onEvents = { click: (event: Parameters<typeof rollingChartMonth>[1]) => {
    const month = rollingChartMonth(data, event);
    if (month != null) onMonthsChange(month);
  } };
  const rows = data.duration_rows.find(row => row.months === months)?.strategies ?? [];
  const activeRow = rows.find(item => item.strategy === strategy);
  return <Tabs className="dca-pools-detail-tabs" activeKey={tab} onChange={onTab} items={[
    { key: "overview", label: "回本与胜率", icon: <FundOutlined aria-hidden />, children: <div className="dca-pools-detail-overview">
      {activeRow && (
        <dl className="dca-pools-detail-kpis" aria-label={`${rollingDuration(months)}核心历史统计`}>
          <div className="dca-pools-detail-kpi-primary"><dt>{rollingDuration(months)} 历史胜率</dt><dd>{formatPercent(activeRow.win_rate_pct)}</dd><small>中位收益 {formatPercent(activeRow.median_return_pct)}</small></div>
          <div><dt>中位到期盈亏 <span>{data.currency}</span></dt><dd className={returnClass(activeRow.profit_distribution?.p50)}>{signedNumber(activeRow.profit_distribution?.p50)}</dd><small>P10 ～ P90：{formatPercent(activeRow.p10_return_pct)} ～ {formatPercent(activeRow.p90_return_pct)}</small></div>
          <div><dt>历史回本成功率</dt><dd>{formatPercent(activeRow.recovery?.recovery_rate_pct)}</dd><small>中位回本 {activeRow.recovery?.p50_days != null ? `${Math.round(activeRow.recovery.p50_days)} 天` : "—"}</small></div>
          <div><dt>年化波动 / 夏普 P50</dt><dd>{formatPercent(activeRow.volatility?.annualized_volatility_pct?.p50)}</dd><small>夏普 {activeRow.volatility?.sharpe_ratio?.p50?.toFixed(2) ?? "—"}（Rf = {job.parameters.risk_free_rate_pct ?? 0}%）</small></div>
        </dl>
      )}
      <section className="dca-pools-detail-section" aria-label="各期限定投胜率">
        <header className="dca-pools-detail-section-heading"><h3>各期限定投胜率</h3><span>按持有月数比较历史样本</span></header>
        <ThemedECharts option={buildRollingChart(data)} onEvents={onEvents} style={{ height: 300 }} />
      </section>
      <section className="dca-pools-detail-section" aria-label="到期收益率分位数扇形图">
        <header className="dca-pools-detail-section-heading"><h3>到期收益率分位数扇形图（P10 ～ P90）</h3><span>不同持有期限的历史分布区间</span></header>
        <ThemedECharts option={buildRollingFanChart(data, strategy)} onEvents={onEvents} style={{ height: 280 }} />
      </section>
      {activeRow?.recovery?.bins && activeRow.recovery.sample_count > 0 && (
        <section className="dca-pools-detail-section" aria-label="回本耗时分布">
          <header className="dca-pools-detail-section-heading"><h3>{rollingDuration(months)} 历史回本耗时分布</h3><span>按自然日统计各区间占比</span></header>
          <ThemedECharts option={buildRecoveryHistogramChart(activeRow)} style={{ height: 260 }} />
        </section>
      )}
    </div> },
    { key: "extremes", label: "区间极值", icon: <BarChartOutlined aria-hidden />, children: <div className="dca-pools-detail-section dca-pools-detail-extremes">
      <DcaRollingExtrema rows={rows} months={months} strategy={strategy} currency={data.currency} onSelect={selection => setSelectedWindow({ months, strategy, selection })} />
      {selectedWindow && (
        <Alert
          type="info"
          showIcon
          title={`${selectedWindow.label}：${selectedWindow.window.start_date} — ${selectedWindow.window.end_date}`}
          description={`期末收益率 ${formatPercent(selectedWindow.window.return_pct)}；投入 ${formatNumber(selectedWindow.window.invested_amount)} ${data.currency}`}
          action={
            <a href={`${poolKlineHref(symbol)}&dca_mode=history`} onClick={event => { event.currentTarget.href = buildPoolKlineHandoffHref(job, symbol, selectedWindow.strategy, "pool-rolling-extreme", months, selectedWindow.window); }}>
              打开 K 线历史复盘 ↗
            </a>
          }
        />
      )}
    </div> },
    { key: "complete", label: "完整指标", children: complete },
  ]} />;
}
