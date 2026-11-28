"use client";
import { useState } from "react";
import { Alert, Button, Spin, Table } from "antd";
import { useDcaResource } from "@/hooks/use-dca-comparison";
import type { DcaComparisonRequest, DcaModeComparison as ModeComparison } from "@/lib/api-types/dca";
import { investmentModeLabel } from "@/lib/dca-investment-mode";
import { formatNumber, formatPercent, formatQuantity, strategyLabel } from "./dca-format";

export function DcaModeComparison({ request, active }: { request: DcaComparisonRequest; active: boolean }) {
  const body = { ...request, investment_mode: "amount", include_curves: false };
  const key = JSON.stringify(body);
  const [submitted, setSubmitted] = useState<string | null>(null);
  const resource = useDcaResource<ModeComparison>("/api/market-data/dca-mode-comparison", body, active && submitted === key);
  const data = submitted === key ? resource.data : null;
  const rows = data?.modes.flatMap(mode => mode.strategies.map(row => ({ ...row, mode: mode.parameters.investment_mode,
    key: `${mode.parameters.investment_mode}:${row.strategy}` }))) ?? [];
  return <section aria-label="三模式同屏对照">
    <p>同区间、同算法对照，实际投入可能不同。</p>
    <Button onClick={() => { if (submitted === key) resource.refresh(); else setSubmitted(key); }} disabled={resource.loading}>计算三模式对照</Button>
    {resource.loading && <Spin size="small" />}
    {resource.error && <Alert type="error" title={resource.error} />}
    {data && <><p>金额基准 {formatNumber(data.base_amount)} {data.currency}；股数基准 {formatQuantity(data.base_quantity)} 股（份），起点对应市值 {formatNumber(data.quantity_anchor_amount)} {data.currency}。比较起点 {data.effective_start_date}</p>
      <Table rowKey="key" size="small" dataSource={rows} pagination={false} scroll={{ x: 1600 }} columns={[
        { title: "投入方式", dataIndex: "mode", render: investmentModeLabel }, { title: "算法", dataIndex: "strategy", render: v => strategyLabel(v, request.reference_symbol) },
        { title: "收益率", dataIndex: "return_pct", render: formatPercent }, { title: "XIRR", dataIndex: "xirr_pct", render: formatPercent },
        { title: "盈亏", dataIndex: "profit", render: formatNumber }, { title: "实际投入", dataIndex: "invested_amount", render: formatNumber },
        { title: "额外补资", dataIndex: "supplemental_contributions", render: formatNumber }, { title: "现金", dataIndex: "cash_balance", render: formatNumber },
        { title: "最大本金浮亏", render: (_, r) => formatNumber(r.account_metrics?.max_loss_amount) },
        { title: "最长亏损天数", render: (_, r) => r.account_metrics?.longest_loss_days ?? "—" },
        { title: "最大净值回撤", dataIndex: "max_drawdown_pct", render: formatPercent }, { title: "状态", render: (_, r) => r.reason ?? "可评估" },
      ]} />
      <h4>执行条件影响：理想金额减实际金额</h4>
      <Table rowKey="strategy" size="small" dataSource={data.execution_impacts} pagination={false} scroll={{ x: 950 }} columns={[
        { title: "算法", dataIndex: "strategy", render: v => strategyLabel(v, request.reference_symbol) },
        { title: "收益率差（百分点）", dataIndex: "return_pct_difference", render: formatNumber }, { title: "盈亏差", dataIndex: "profit_difference", render: formatNumber },
        { title: "投入差", dataIndex: "invested_amount_difference", render: formatNumber }, { title: "现金差", dataIndex: "cash_balance_difference", render: formatNumber },
        { title: "份额差", dataIndex: "units_difference", render: formatQuantity }, { title: "买入次数差", dataIndex: "buy_count_difference" },
      ]} /></>}
    <details className="kline-dca-explanation"><summary>计算说明</summary>
      <p>同一行情、区间和算法参数，两种金额模式共享基准金额；股数模式的资金会随价格变化。比较收益的同时检查本金和风险，理想与实际的差额不是单纯的手续费损失。</p><p>无起点前价格时，先统一校准。</p>
    </details>
  </section>;
}
