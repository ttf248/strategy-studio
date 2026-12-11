"use client";

import { useEffect, useRef } from "react";
import { Segmented, Table, Tag } from "antd";
import type { TableColumnsType } from "antd";
import type { DcaDetailsResponse, DcaTransaction } from "@/lib/api-types/dca";
import { formatNumber, formatQuantity } from "./dca-format";
import { DcaQuantityDetails } from "./dca-allocation-details";
import type { DcaRecordView } from "@/lib/dca-workspace";
import { DCA_RECORD_PAGE_SIZE } from "@/lib/dca-record-navigation";

function executionLabel(row: DcaTransaction) {
  if (row.status === "skipped") return "跳过买入";
  if (row.partial_fill) return "部分买入";
  return "按计划买入";
}
function reason(row: DcaTransaction) {
  return row.reason || "已按本次计划模拟买入";
}
function DecisionDetails({ row, data, automaticBase }: { row: DcaTransaction; data: DcaDetailsResponse; automaticBase: boolean }) {
  return <div className="kline-dca-decision">
    <strong>第 {row.sequence} 期 · {row.status === "skipped" ? "这次为什么没买" : "这次买入说明"}</strong>
    <p className="kline-dca-decision-result">{reason(row)}。</p>
    <DcaQuantityDetails row={row} data={data} automaticBase={automaticBase} />
    <details className="kline-dca-explanation"><summary>查看成交计算</summary>
    <p>参考收盘价 {formatNumber(row.price)}；预定数量 {formatQuantity(row.requested_units)}，模拟买入 {formatQuantity(row.units)} 股（份），模拟成交价 {formatNumber(row.execution_price)}，费用 {formatNumber(row.fee)}{row.price_limit != null ? `，买入价格上限 ${formatNumber(row.price_limit)}` : ""}。</p>
    </details>
  </div>;
}

export function DcaExecutionRecords({ data, automaticBase, view, onChange, onLocate }: {
  data: DcaDetailsResponse; automaticBase: boolean; view: DcaRecordView;
  onChange: (patch: Partial<DcaRecordView>) => void; onLocate?: (row: DcaTransaction) => void;
}) {
  const { transactions } = data;
  const amountMode = data.parameters.investment_mode !== "quantity";
  const root = useRef<HTMLElement>(null);
  const { filter } = view;
  useEffect(() => {
    if (view.selectedSequence == null) return;
    const frame = window.requestAnimationFrame(() => root.current?.querySelector(`[data-row-key="${view.selectedSequence}"]`)?.scrollIntoView({ block: "nearest" }));
    return () => window.cancelAnimationFrame(frame);
  }, [view.selectedSequence, view.page]);
  const filtered = transactions.filter((row) => filter === "all" || (filter === "unfilled" ? row.unfilled_units > 0 : row.status === filter));
  const columns: TableColumnsType<DcaTransaction> = [
    { title: "计划日期", dataIndex: "trade_date", width: 110, render: (date: string, row) => onLocate ? <button className="dca-record-locate" title="在 K 线定位此计划" aria-label={`在K线定位 ${date} 第${row.sequence}期`} onClick={() => onLocate(row)}>{date} ↗</button> : date },
    { title: "执行结果", width: 145, render: (_, row) => <Tag color={row.status === "skipped" ? "default" : row.unfilled_units > 0 || row.partial_fill ? "gold" : "green"}>{executionLabel(row)}</Tag> },
    { title: "买入金额", dataIndex: "amount", align: "right", width: 115, render: formatNumber },
    { title: amountMode ? "计划金额" : "计划股数", dataIndex: amountMode ? "planned_amount" : "planned_units", align: "right", width: 100, render: formatNumber },
    { title: amountMode ? "预算结转" : "零散结转", dataIndex: amountMode ? "budget_cash" : "pending_units", align: "right", width: 100, render: formatNumber },
    ...(amountMode ? [{ title: "额外补资", dataIndex: "supplemental_contribution", align: "right" as const, width: 110, render: formatNumber }] : []),
    { title: "成交股数", dataIndex: "units", align: "right", width: 80, render: formatQuantity },
    { title: "现金余额", dataIndex: "cash_balance", align: "right", width: 120, render: formatNumber },
    { title: "执行说明", render: (_, row) => <span className="kline-dca-record-reason">{reason(row)}</span>, width: 240 },
  ];
  const counts = { all: transactions.length, filled: transactions.filter((r) => r.status === "filled").length,
    skipped: transactions.filter((r) => r.status === "skipped").length, unfilled: transactions.filter((r) => r.unfilled_units > 0).length };
  return <section ref={root} aria-label="定投执行记录">
    <Segmented motionName="" aria-label="执行记录筛选" value={filter} onChange={(filter) => onChange({ filter, page: 1, selectedSequence: null })} options={[
      { label: `全部 ${counts.all}`, value: "all" }, { label: `模拟买入 ${counts.filled}`, value: "filled" },
      { label: `跳过买入 ${counts.skipped}`, value: "skipped" }, { label: `交易未成交 ${counts.unfilled}`, value: "unfilled" },
    ]} />
    {onLocate && <p className="kline-dca-note">点击日期定位 K 线</p>}
    <details className="kline-dca-explanation"><summary>计算说明</summary>
      <p className="kline-dca-note">{data.parameters.investment_mode === "ideal_amount" ? "按策略建议金额全额买入小数份额，无费用与滑点，忽略交易规则。额外补资为本期超出基准的部分。" : amountMode ? "按策略建议金额自动补足资金，未使用预算结转到下期。额外补资为本期超出基准金额的部分。" : "零散股数结转到下期；价格、成交量或单笔上限导致的未成交不自动追单。"}</p>
    </details>
    <Table<DcaTransaction> rowKey="sequence" columns={columns} dataSource={[...filtered].reverse()} size="small"
      rowClassName={(row) => row.sequence === view.selectedSequence ? "dca-record-selected" : ""}
      scroll={{ x: 840 }} pagination={{ current: view.page, pageSize: DCA_RECORD_PAGE_SIZE, onChange: (page) => onChange({ page, selectedSequence: null }), showSizeChanger: false, hideOnSinglePage: true }}
      locale={{ emptyText: "没有符合条件的执行记录" }} expandable={{ expandedRowKeys: view.expanded, onExpandedRowsChange: (keys) => onChange({ expanded: keys.map(Number) }), expandedRowRender: (row) => <DecisionDetails row={row} data={data} automaticBase={automaticBase} /> }} />
  </section>;
}
