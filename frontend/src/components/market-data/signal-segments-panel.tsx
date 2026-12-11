"use client";

import { Empty, Pagination, Skeleton, Tooltip } from "antd";
import { useEffect, useMemo, useRef, useState } from "react";
import type { RecentSignalSegment, SignalSegmentSearchResponse } from "@/lib/api-types/signals";
import { useApiResource } from "@/lib/api-resource";
import { MetricCalculationPopover } from "@/components/signals/metric-calculation-popover";
import { useSegmentBenchmarkReturns } from "@/components/signals/benchmark-period";
import { BenchmarkReturnPopover } from "@/components/signals/benchmark-return-popover";
import { formatCurrencyAmount } from "@/components/signals/utils";
import type { KlineSignalSegmentsResource } from "@/hooks/use-kline-signal-segments";
import type { KlineVisibleDateRange } from "@/lib/kline-chart-model";
import { formatPercentagePoints } from "./period-comparison-panel";

export interface SignalSegmentsPanelProps {
  symbol: string | null;
  signalKeys: string[] | null;
  visibleRange?: KlineVisibleDateRange | null;
  resource: KlineSignalSegmentsResource;
  enabled?: boolean;
}

function useSegmentTablePageSize(itemCount: number) {
  const scrollRef = useRef<HTMLDivElement>(null);
  const [pageSize, setPageSize] = useState(5);
  useEffect(() => {
    const scroll = scrollRef.current;
    const table = scroll?.querySelector("table");
    if (!scroll || !table || itemCount === 0) return;
    let frame = 0;
    let measuredWidth = 0;
    let rowHeight = 0;
    const measure = () => {
      const width = scroll.clientWidth;
      const height = scroll.clientHeight;
      if (!width || !height) return;
      if (width !== measuredWidth) {
        measuredWidth = width;
        rowHeight = 0;
      }
      // 同一宽度下保留已观察到的最大行高，避免翻页后的换行差异反复改变分页。
      for (const row of table.querySelectorAll("tbody tr")) {
        rowHeight = Math.max(rowHeight, row.getBoundingClientRect().height);
      }
      if (!rowHeight) return;
      const headerHeight = table.tHead?.getBoundingClientRect().height ?? 0;
      setPageSize(Math.max(1, Math.min(itemCount, Math.floor((height - headerHeight - 1) / rowHeight))));
    };
    const observer = new ResizeObserver(() => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(measure);
    });
    observer.observe(scroll);
    observer.observe(table);
    return () => {
      observer.disconnect();
      cancelAnimationFrame(frame);
    };
  }, [itemCount]);
  return { scrollRef, pageSize };
}

const EMPTY_ITEMS: RecentSignalSegment[] = [];

type SegmentTableSortKey =
  | "start_time"
  | "holding_days"
  | "benchmark_return"
  | "direction_return"
  | "excess_return"
  | "max_gain"
  | "max_drawdown";

type SegmentTableSortDirection = "asc" | "desc";

type SegmentTableSortState = {
  key: SegmentTableSortKey;
  direction: SegmentTableSortDirection;
};

function compareNullableNumbers(
  left: number | null | undefined,
  right: number | null | undefined,
  direction: SegmentTableSortDirection,
): number {
  const leftMissing = left == null || Number.isNaN(left);
  const rightMissing = right == null || Number.isNaN(right);
  if (leftMissing && rightMissing) return 0;
  if (leftMissing) return 1;
  if (rightMissing) return -1;
  return direction === "asc" ? left - right : right - left;
}

// 闭环区间时间排序使用字符串比（ISO yyyy-mm-dd 字典序 == 时间序），
// 与 signal-workbench-main 的 compareNullableNumbers 数值约定保持语义一致。
function compareSegmentDate(
  left: string | null | undefined,
  right: string | null | undefined,
  direction: SegmentTableSortDirection,
): number {
  const leftMissing = !left;
  const rightMissing = !right;
  if (leftMissing && rightMissing) return 0;
  if (leftMissing) return 1;
  if (rightMissing) return -1;
  const cmp = left.localeCompare(right);
  return direction === "asc" ? cmp : -cmp;
}

function formatPct(value: number | null | undefined): string {
  if (value == null || Number.isNaN(value)) return "—";
  const pct = value * 100;
  const prefix = pct >= 0 ? "+" : "";
  return `${prefix}${pct.toFixed(2)}%`;
}

function formatDate(iso: string): string {
  if (!iso) return "—";
  return iso.slice(0, 10);
}

function formatDays(days: number | null | undefined): string {
  if (days == null || days <= 0) return "—";
  return `${days}天`;
}

function pctClass(value: number | null | undefined): string {
  if (value == null || Number.isNaN(value)) return "";
  return value >= 0 ? "up-value" : "down-value";
}

function normalizeSignalKeys(signalKeys: string[] | null): string[] {
  const seen = new Set<string>();
  const normalized: string[] = [];
  for (const rawKey of signalKeys ?? []) {
    const signalKey = String(rawKey || "").trim().toLowerCase();
    if (!signalKey || seen.has(signalKey)) continue;
    seen.add(signalKey);
    normalized.push(signalKey);
  }
  return normalized;
}

function formatRangeDate(range: KlineVisibleDateRange): string {
  return `${range.startDate} 至 ${range.endDate}`;
}

function resolveSingleContractAmount(
  summary: SignalSegmentSearchResponse["summary"],
  symbol: string,
): number | null | undefined {
  const symbolAmount = summary.by_symbol?.[symbol]?.asset_delta_amount;
  if (symbolAmount != null) return symbolAmount;
  if (summary.asset_delta_amount != null) return summary.asset_delta_amount;
  const buckets = Object.values(summary.asset_delta_by_currency ?? {});
  if (buckets.length === 0) return null;
  return buckets.reduce((total, bucket) => total + (bucket.delta_amount ?? 0), 0);
}

type KlineKpiCell = {
  label: string;
  value: string;
  tone?: string;
  tip: string;
};

function buildKlineKpiCells(
  summary: SignalSegmentSearchResponse["summary"],
  symbol: string,
): KlineKpiCell[] {
  const amount = resolveSingleContractAmount(summary, symbol);
  return [
    {
      label: "信号段",
      value: String(summary.segment_count),
      tip: "统计范围内以开始日期计入的信号段数量；同一信号段只计一次。",
    },
    {
      label: "已闭合",
      value: String(summary.closed_count),
      tip: "已出现退出信号、能够形成完整交易区间的信号段数量。",
    },
    {
      label: "进行中",
      value: String(summary.open_count),
      tip: "尚未出现退出信号的信号段，收益按当前可获得的最新价格盯市。",
    },
    {
      label: "胜率",
      value: summary.win_rate_pct != null ? `${summary.win_rate_pct.toFixed(1)}%` : "—",
      tone: summary.win_rate_pct == null ? "" : summary.win_rate_pct >= 50 ? "up-value" : "down-value",
      tip: `方向收益大于 0 的可评估信号段占比；当前 ${summary.win_count}/${summary.evaluable_count} 段。`,
    },
    {
      label: "段均收益",
      value: formatPct(summary.avg_direction_return),
      tone: pctClass(summary.avg_direction_return),
      tip: "所有可评估信号段方向收益的算术平均值；做空段按做空方向计算收益。",
    },
    {
      label: "研究盈亏",
      value: formatCurrencyAmount(amount, "", true),
      tone: amount == null ? "" : amount >= 0 ? "up-value" : "down-value",
      tip: "当前单合约每段做多信号投入 10,000 本币研究本金，盈亏按复权价格涨跌幅计算；不做汇率换算、不扣交易成本。",
    },
  ];
}

function SignalSegmentsKpiBlock({
  summary,
  symbol,
  title,
  descriptor,
  loading = false,
}: {
  summary: SignalSegmentSearchResponse["summary"] | null;
  symbol: string;
  title: string;
  descriptor: string;
  loading?: boolean;
}) {
  const cells = summary ? buildKlineKpiCells(summary, symbol) : [];
  return (
    <section className="kline-kpi-range" aria-label={`${title}信号 KPI`}>
      <header>
        <strong>{title}</strong>
        <span title={loading ? "正在更新" : descriptor}>{loading ? "正在更新" : descriptor}</span>
      </header>
      {summary ? (
        <div className="kline-segments-kpi">
          {cells.map((cell) => (
            <Tooltip key={cell.label} title={cell.tip} placement="top" mouseEnterDelay={0.1}>
              <div className={`kline-kpi-item is-explainable ${cell.tone ?? ""}`.trim()} tabIndex={0} aria-label={`${cell.label}: ${cell.value}。${cell.tip}`}>
                <span className="kline-kpi-label">{cell.label}</span>
                <strong>{cell.value}</strong>
              </div>
            </Tooltip>
          ))}
        </div>
      ) : (
        <div className="kline-kpi-empty">{loading ? "正在计算此范围的信号统计…" : "此范围暂无可统计的信号段"}</div>
      )}
    </section>
  );
}

export function SignalSegmentsKpiPanel({ symbol, signalKeys, visibleRange = null, resource, enabled = true }: SignalSegmentsPanelProps) {
  const normalizedSignalKeys = useMemo(() => normalizeSignalKeys(signalKeys), [signalKeys]);
  const historical = { summary: resource.data?.summary ?? null, loading: resource.loading, error: resource.error };
  const [settledVisibleRange, setSettledVisibleRange] = useState<KlineVisibleDateRange | null>(null);
  const visibleRangeKey = visibleRange ? `${visibleRange.startDate}:${visibleRange.endDate}` : "";
  useEffect(() => {
    if (!visibleRange) {
      queueMicrotask(() => setSettledVisibleRange(null));
      return;
    }
    const timer = window.setTimeout(() => setSettledVisibleRange(visibleRange), 220);
    return () => window.clearTimeout(timer);
  }, [visibleRange, visibleRangeKey]);
  const visible = useKlineSignalSegmentSummary(symbol, normalizedSignalKeys, settledVisibleRange, enabled && Boolean(settledVisibleRange));

  if (!symbol || normalizedSignalKeys.length === 0) {
    return <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="请先选择信号" className="kpi-state-empty" />;
  }

  if (historical.loading && !historical.summary) {
    return (
      <div className="kpi-state-skeleton">
        <Skeleton active paragraph={{ rows: 3 }} />
      </div>
    );
  }

  if (historical.error && !historical.summary) {
    return <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={historical.error} className="kpi-state-empty" />;
  }

  if (!historical.summary) {
    return <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="当前合约 / 信号暂无全历史摘要" className="kpi-state-empty" />;
  }

  return (
    <div className="kline-signal-overview-summary">
      <div className="kline-kpi-range-grid">
        <SignalSegmentsKpiBlock
          summary={visible.summary}
          symbol={symbol}
          title="可视范围内开仓"
          descriptor={settledVisibleRange ? formatRangeDate(settledVisibleRange) : "正在同步图表范围"}
          loading={Boolean(visibleRange) && (visible.loading || visibleRangeKey !== (settledVisibleRange ? `${settledVisibleRange.startDate}:${settledVisibleRange.endDate}` : ""))}
        />
        <SignalSegmentsKpiBlock
          summary={historical.summary}
          symbol={symbol}
          title="全历史"
          descriptor="全部已入库 K 线"
          loading={historical.loading}
        />
      </div>
      <small className="kline-scope-note">按开仓日期纳入；收益计算至完整信号段结束或实际盯市日，不在可视边界截断。</small>
    </div>
  );
}

function useKlineSignalSegmentSummary(
  symbol: string | null,
  signalKeys: string[] | null,
  dateRange: KlineVisibleDateRange | null = null,
  enabled = true,
): {
  loading: boolean;
  error: string | null;
  summary: SignalSegmentSearchResponse["summary"] | null;
} {
  const signature = [...(signalKeys ?? [])].sort().join(",");
  const startDate = dateRange?.startDate;
  const endDate = dateRange?.endDate;
  const body = JSON.stringify({ symbol, signal_keys: signature ? signature.split(",") : [],
    page: 1, page_size: 1, start_date: startDate, end_date: endDate });
  const requestInit = useMemo(() => ({ method: "POST", body }), [body]);
  const resource = useApiResource<SignalSegmentSearchResponse>(`kline-visible-summary:${body}`,
    "/api/signals/segments/search", { enabled: enabled && Boolean(symbol && signature && startDate && endDate), requestInit });
  return { loading: resource.loading, error: resource.error, summary: resource.data?.summary ?? null };
}

export default function SignalSegmentsPanel({ symbol, resource }: { symbol: string | null; resource: KlineSignalSegmentsResource }) {
  const { loading, error, data, normalizedSignalKeys, isMultiSignal } = resource;
  // 稳定 items 引用：data 为 null 时保持同一个 []，避免下游 useMemo 把
  //   sortedItems 误判为已变更导致每次重排。data.items 自身在 data 不变时稳定。
  const items = useMemo(() => data?.items ?? EMPTY_ITEMS, [data]);
  const { benchmarkBySegmentId, benchmarkLoading } = useSegmentBenchmarkReturns(items);
  // 翻页 + 排序 state：参照 signal-workbench-main 的实现思路（同列二次点击切方向、
  // 跨列重置为 asc、排序变更自动回到第 1 页），仅在表格内部使用，不影响 KPI 摘要。
  const [currentPage, setCurrentPage] = useState(1);
  const [sortState, setSortState] = useState<SegmentTableSortState | null>(null);
  const { scrollRef, pageSize } = useSegmentTablePageSize(items.length);
  const total = items.length;
  const shouldPaginate = total > pageSize;
  const pageCount = Math.max(1, Math.ceil(total / pageSize));
  const visiblePage = Math.min(currentPage, pageCount);
  const sortedItems = useMemo(() => {
    if (!sortState) return items;
    return items
      .map((entry, index) => ({ entry, index }))
      .sort((left, right) => {
        const valueOf = (entry: RecentSignalSegment): number | string | null => {
          switch (sortState.key) {
            case "start_time":
              return entry.start_time ?? null;
            case "holding_days":
              return entry.holding_days ?? null;
            case "benchmark_return":
              return benchmarkBySegmentId[entry.segment_id]?.returnPct ?? null;
            case "direction_return":
              return entry.direction_return ?? null;
            case "excess_return":
              return entry.excess_return_pp ?? null;
            case "max_gain":
              return entry.max_gain ?? null;
            case "max_drawdown":
              return entry.max_drawdown ?? null;
            default:
              return null;
          }
        };
        const leftValue = valueOf(left.entry);
        const rightValue = valueOf(right.entry);
        const compared = sortState.key === "start_time"
          ? compareSegmentDate(
              typeof leftValue === "string" ? leftValue : null,
              typeof rightValue === "string" ? rightValue : null,
              sortState.direction,
            )
          : compareNullableNumbers(
              typeof leftValue === "number" ? leftValue : null,
              typeof rightValue === "number" ? rightValue : null,
              sortState.direction,
            );
        return compared === 0 ? left.index - right.index : compared;
      })
      .map((entry) => entry.entry);
  }, [benchmarkBySegmentId, items, sortState]);
  const pagedItems = useMemo(() => {
    const startIndex = (visiblePage - 1) * pageSize;
    return sortedItems.slice(startIndex, startIndex + pageSize);
  }, [pageSize, sortedItems, visiblePage]);

  function toggleSort(key: SegmentTableSortKey) {
    setCurrentPage(1);
    setSortState((current) => ({
      key,
      direction: current?.key === key && current.direction === "asc" ? "desc" : "asc",
    }));
  }

  if (!symbol || normalizedSignalKeys.length === 0) {
    return <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="请先选择信号" className="segment-state-empty" />;
  }

  if (loading && !data) {
    return (
      <div className="segment-state-skeleton">
        <Skeleton active paragraph={{ rows: 4 }} />
      </div>
    );
  }

  if (error && !data) {
    return <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={error} className="segment-state-empty" />;
  }

  if (items.length === 0) {
    return <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="当前信号暂无闭环段" className="segment-state-empty" />;
  }

  // 表格列定义：每列用 sortKey 标注（无 sortKey 表示不可排序），与
  // signal-workbench-main 的 sortKey/sections 数据结构保持一致。
  type SegmentHeaderColumn = {
    label: string;
    sortKey?: SegmentTableSortKey;
    ariaHelp?: string;
  };
  const headerColumns: SegmentHeaderColumn[] = [
    { label: "信号/方向" },
    { label: "持仓区间", sortKey: "start_time" },
    { label: "持仓", sortKey: "holding_days" },
    { label: "信号收益", sortKey: "direction_return" },
    { label: "同期基准", sortKey: "benchmark_return" },
    { label: "超额收益", sortKey: "excess_return" },
    { label: "最大浮盈", sortKey: "max_gain" },
    { label: "最大回撤", sortKey: "max_drawdown" },
  ];

  return (
    <div className="kline-signal-segments">
      <div className="kline-segment-table-scroll" ref={scrollRef}>
        <table className="data-table">
          <thead>
            <tr>
              {headerColumns.map((col, idx) => {
                const sortKey = col.sortKey;
                const isSortActive = sortKey != null && sortState?.key === sortKey;
                const sortIndicator = sortKey
                  ? isSortActive
                    ? sortState.direction === "asc"
                      ? "↑"
                      : "↓"
                    : "↕"
                  : "";
                const headerAriaLabel = sortKey
                  ? `${col.label}，点击按${isSortActive && sortState.direction === "asc" ? "逆序" : "正序"}排序`
                  : col.label;
                return (
                  <th key={`kline-seg-th-${idx}`}>
                    {sortKey ? (
                      <button
                        type="button"
                        className={`kline-segment-header-trigger is-sortable${isSortActive ? " is-active" : ""}`}
                        aria-label={headerAriaLabel}
                        onClick={() => toggleSort(sortKey)}
                      >
                        <span>{col.label}</span>
                        <span className="kline-segment-sort-indicator" aria-hidden>{sortIndicator}</span>
                      </button>
                    ) : (
                      <span>{col.label}</span>
                    )}
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody>
            {pagedItems.map((item: RecentSignalSegment) => (
              <tr key={item.segment_id} className={item.signal_status === 1 ? "is-open-segment" : ""}>
                <td>
                  {isMultiSignal ? <div className="kline-seg-signal-label">{item.signal_label}</div> : null}
                  <span className="kline-seg-direction">
                    <span className={`kline-seg-dot ${item.direction === "buy" ? "is-buy" : "is-sell"}`} />
                    {item.direction_label}
                  </span>
                  <span className="kline-seg-status">{item.status_label}</span>
                </td>
                <td>
                  <span className="kline-seg-dates">
                    {formatDate(item.start_time)} ~ {formatDate(item.end_time || item.latest_date)}{!item.end_time ? "（盯市）" : ""}
                  </span>
                </td>
                <td className="table-cell-numeric">{formatDays(item.holding_days)}</td>
                <td className={`table-cell-numeric ${pctClass(item.direction_return)}`}>
                  <MetricCalculationPopover item={item} kind="interval_return" className={pctClass(item.direction_return)}>
                    {formatPct(item.direction_return)}
                  </MetricCalculationPopover>
                </td>
                <td className={`table-cell-numeric ${pctClass(benchmarkBySegmentId[item.segment_id]?.returnPct)}`}>
                  <BenchmarkReturnPopover
                    benchmark={benchmarkBySegmentId[item.segment_id]}
                    className={pctClass(benchmarkBySegmentId[item.segment_id]?.returnPct)}
                  >
                    {benchmarkLoading && !benchmarkBySegmentId[item.segment_id]
                      ? "计算中"
                      : formatPct(benchmarkBySegmentId[item.segment_id]?.returnPct ?? null)}
                  </BenchmarkReturnPopover>
                </td>
                <td className={`table-cell-numeric ${pctClass(item.excess_return_pp)}`}>
                  <Tooltip title={item.excess_return_pp == null ? item.benchmark?.reason ?? "缺少可比较的同期收益。" : `${item.direction_label}信号收益 ${formatPct(item.direction_return)} − ${item.benchmark?.symbol ?? "510300.SS"} 持有收益 ${formatPct(item.benchmark_return)} = ${formatPercentagePoints(item.excess_return_pp)}。起止交易日：${item.benchmark?.firstBarDate} 至 ${item.benchmark?.lastBarDate}；按未舍入值计算。`} trigger={["hover", "focus"]}>
                    <span className="signal-metric-trigger" tabIndex={0} aria-label="查看超额收益计算过程">{formatPercentagePoints(item.excess_return_pp)}</span>
                  </Tooltip>
                </td>
                <td className={`table-cell-numeric ${pctClass(item.max_gain)}`}>
                  <MetricCalculationPopover item={item} kind="max_gain" className={pctClass(item.max_gain)}>
                    {formatPct(item.max_gain)}
                  </MetricCalculationPopover>
                </td>
                <td className={`table-cell-numeric ${pctClass(item.max_drawdown)}`}>
                  <MetricCalculationPopover item={item} kind="max_drawdown" className={pctClass(item.max_drawdown)}>
                    {formatPct(item.max_drawdown)}
                  </MetricCalculationPopover>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {shouldPaginate ? (
        <div className="kline-segment-table-pagination">
          <Pagination
            current={visiblePage}
            pageSize={pageSize}
            total={total}
            size="small"
            showSizeChanger={false}
            onChange={setCurrentPage}
          />
        </div>
      ) : null}
    </div>
  );
}
