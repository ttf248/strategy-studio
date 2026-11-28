"use client";

import { useState, type ReactNode } from "react";
import { Alert, Button, Empty, Skeleton, Tabs } from "antd";
import { BarChartOutlined, CalendarOutlined, FundOutlined, HistoryOutlined } from "@ant-design/icons";
import type { DcaDetailsResponse } from "@/lib/api-types/dca";
import type { PoolJob, PoolStrategy, PoolRow } from "@/lib/dca-pools";
import { DcaPoolAllMetrics } from "./dca-pool-all-metrics";
import { buildRollingChart, type RollingResult } from "@/lib/dca-rolling";
import { initialDcaRecordView } from "@/lib/dca-record-navigation";
import { usePoolResource } from "@/hooks/use-dca-pools";
import { DcaEquityChart } from "./market-data/dca-equity-chart";
import { DcaPerformanceSummary } from "./market-data/dca-performance-summary";
import { DcaExecutionRecords } from "./market-data/dca-execution-records";
import { DcaRollingExtrema } from "./market-data/dca-rolling-extrema";
import { formatNumber, formatPercent, returnClass } from "./market-data/dca-format";
import { ThemedECharts } from "./themed-echarts";

export function DcaPoolDetail({ job, symbol, strategy, months, summary }: {
  job: PoolJob; symbol: string; strategy: PoolStrategy; months: number; summary: PoolRow;
}) {
  const [revision, setRevision] = useState(0);
  const [tab, setTab] = useState("overview");
  const detail = usePoolResource<DcaDetailsResponse | RollingResult>(
    ["succeeded", "insufficient"].includes(summary.status) ? `/api/dca-pools/jobs/${job.id}/items/${encodeURIComponent(symbol)}?strategy=${strategy}` : null, 0, revision);
  const complete = <DcaPoolAllMetrics row={summary} mode={job.mode} strategy={strategy} />;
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
    </div>
    {job.mode === "history" ? <HistoryDetail data={data as DcaDetailsResponse} complete={complete} tab={tab} onTab={setTab} />
      : <RollingDetail data={data as RollingResult} strategy={strategy} months={months} complete={complete} tab={tab} onTab={setTab} />}
  </div>;
}

function HistoryDetail({ data, complete, tab, onTab }: { data: DcaDetailsResponse; complete: ReactNode; tab: string; onTab: (tab: string) => void }) {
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

function RollingDetail({ data, strategy, months, complete, tab, onTab }: { data: RollingResult; strategy: PoolStrategy; months: number; complete: ReactNode; tab: string; onTab: (tab: string) => void }) {
  const [windowLabel, setWindowLabel] = useState("");
  return <Tabs className="dca-pools-detail-tabs" activeKey={tab} onChange={onTab} items={[
    { key: "overview", label: "胜率走势", icon: <FundOutlined aria-hidden />, children: <section className="dca-pools-detail-section" aria-label="各期限定投胜率">
      <header className="dca-pools-detail-section-heading"><h3>各期限定投胜率</h3><span>按持有月数比较历史样本</span></header>
      <ThemedECharts option={buildRollingChart(data)} style={{ height: 340 }} />
    </section> },
    { key: "extremes", label: "区间极值", icon: <BarChartOutlined aria-hidden />, children: <div className="dca-pools-detail-section dca-pools-detail-extremes">
      <DcaRollingExtrema rows={data.duration_rows.find(row => row.months === months)?.strategies ?? []} months={months} strategy={strategy} currency={data.currency}
        onSelect={selection => setWindowLabel(`${selection.label}：${selection.window.start_date} — ${selection.window.end_date}；期末收益率 ${formatPercent(selection.window.return_pct)}；投入 ${formatNumber(selection.window.invested_amount)} ${data.currency}`)} />
      {windowLabel && <Alert title={windowLabel} type="info" showIcon />}
    </div> },
    { key: "complete", label: "完整指标", children: complete },
  ]} />;
}
