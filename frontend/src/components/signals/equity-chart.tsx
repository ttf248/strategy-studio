"use client";

import { ThemedECharts as ReactECharts } from "@/components/themed-echarts";

import React, { useEffect, useMemo, useState } from "react";
import { apiFetch } from "@/lib/api";
import type { MarketDataPriceBar } from "@/lib/api-types/market-data";
import type { SignalEquityOpenPosition, SignalEquityPoint, SignalSegmentSummary } from "@/lib/api-types/signals";
import { resolveSymmetricYAxisBounds } from "@/lib/chart-range";
import { formatFractionAsPercent, formatPercent } from "@/lib/format-utils";


import { seriesThemeColor } from "@/lib/theme";
const BUY_COLOR = "var(--up)";
const SELL_COLOR = "var(--down)";
const ZERO_LINE_COLOR = "rgba(var(--shadow-color-rgb), 0.32)";
const BENCHMARK_SYMBOL = "510300.SS";
const BENCHMARK_LABEL = "沪深300ETF";
const BENCHMARK_COLOR = "var(--series-purple)";

type ChartMode = "amount" | "return";
type TradeAction = "buy" | "sell";

type CurrencySeries = {
  currency: string;
  amountValues: number[];
  returnValues: number[] | null;
};

type HeatmapEvent = {
  symbol: string;
  name: string;
  currency?: string | null;
  actionLabel: string;
};

type HeatmapBin = {
  startTime: string;
  endTime: string;
  buyEvents: HeatmapEvent[];
  sellEvents: HeatmapEvent[];
  buyCount: number;
  sellCount: number;
};

type SignalEquityChartProps = {
  points: SignalEquityPoint[];
  benchmarkBars?: MarketDataPriceBar[];
  openPositions?: SignalEquityOpenPosition[] | null;
  summary?: SignalSegmentSummary | null;
  windowDescriptor: string;
};

function escapeHtml(value: unknown): string {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function amountEntries(value: SignalEquityPoint["equity_amounts"]): Array<[string, number]> {
  if (!value || typeof value !== "object" || Array.isArray(value)) return [];
  return Object.entries(value)
    .filter((entry): entry is [string, number] => typeof entry[1] === "number" && Number.isFinite(entry[1]));
}

function formatAmount(value: number | null | undefined, currency?: string | null): string {
  if (value == null || !Number.isFinite(value)) return "—";
  return `${value >= 0 ? "+" : ""}${currency ? `${currency} ` : ""}${value.toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`;
}

function formatPrice(value: number | null | undefined): string {
  if (value == null || !Number.isFinite(value)) return "—";
  return value.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

function actionForEntry(direction: string): TradeAction {
  return direction === "sell" ? "sell" : "buy";
}

function actionForExit(direction: string): TradeAction {
  return direction === "sell" ? "buy" : "sell";
}

function calculateMaxDrawdown(values: number[]): number {
  let peak = Number.NEGATIVE_INFINITY;
  let maxDrawdown = 0;
  for (const value of values) {
    peak = Math.max(peak, value);
    maxDrawdown = Math.max(maxDrawdown, peak - value);
  }
  return maxDrawdown;
}

function dateKey(value: string | null | undefined): string {
  return String(value || "").slice(0, 10);
}

function buildBenchmarkSeries(points: SignalEquityPoint[], bars: MarketDataPriceBar[], scaleCapital: number | null) {
  if (points.length === 0 || bars.length === 0) return null;
  const sortedBars = [...bars]
    .filter((bar) => Number.isFinite(Number(bar.adj_close ?? bar.close)) && Number(bar.adj_close ?? bar.close) > 0)
    .sort((left, right) => left.bar_time.localeCompare(right.bar_time));
  if (sortedBars.length === 0) return null;

  let barIndex = 0;
  let baseClose: number | null = null;
  const closeValues: Array<number | null> = [];
  const returnValues: Array<number | null> = [];
  for (const point of points) {
    const targetDate = dateKey(point.time);
    while (barIndex < sortedBars.length && dateKey(sortedBars[barIndex].bar_time) <= targetDate) {
      barIndex += 1;
    }
    const bar = barIndex > 0 ? sortedBars[barIndex - 1] : null;
    const close = bar ? Number(bar.adj_close ?? bar.close) : null;
    if (close != null && Number.isFinite(close) && close > 0) {
      baseClose ??= close;
      const returnPct = (close / baseClose - 1) * 100;
      closeValues.push(close);
      returnValues.push(returnPct);
    } else {
      closeValues.push(null);
      returnValues.push(null);
    }
  }
  if (returnValues.filter((value) => value != null).length < 2) return null;
  const amountValues = scaleCapital != null && scaleCapital > 0
    ? returnValues.map((value) => value == null ? null : value / 100 * scaleCapital)
    : null;
  return { closeValues, returnValues, amountValues };
}

function buildCurrencySeries(points: SignalEquityPoint[], summary?: SignalSegmentSummary | null): CurrencySeries[] {
  const currencies = Array.from(new Set(points.flatMap((point) => amountEntries(point.equity_amounts).map(([currency]) => currency)))).sort();
  return currencies.map((currency) => {
    const amountValues = points.map((point) => amountEntries(point.equity_amounts)
      .find(([entryCurrency]) => entryCurrency === currency)?.[1] ?? 0);
    const minimumCapital = summary?.minimum_capital_by_currency?.[currency]?.minimum_capital;
    const returnValues = minimumCapital != null && minimumCapital > 0
      ? amountValues.map((amount) => amount / minimumCapital * 100)
      : null;
    return { currency, amountValues, returnValues };
  });
}

function buildHeatmapBins(points: SignalEquityPoint[], maximumBins = 36): HeatmapBin[] {
  const binCount = Math.min(maximumBins, Math.max(1, points.length));
  const bins: HeatmapBin[] = Array.from({ length: binCount }, (_, binIndex) => {
    const startIndex = Math.floor(binIndex * points.length / binCount);
    const endIndex = Math.max(startIndex, Math.floor((binIndex + 1) * points.length / binCount) - 1);
    return {
      startTime: points[startIndex]?.time ?? "",
      endTime: points[endIndex]?.time ?? points[startIndex]?.time ?? "",
      buyEvents: [],
      sellEvents: [],
      buyCount: 0,
      sellCount: 0,
    };
  });

  const binIndexFor = (pointIndex: number) =>
    Math.min(binCount - 1, Math.floor(pointIndex * binCount / points.length));

  for (const [pointIndex, point] of points.entries()) {
    const bin = bins[binIndexFor(pointIndex)];
    const entries = Array.isArray(point.entries_here) ? point.entries_here : [];
    const exits = Array.isArray(point.exits_here) ? point.exits_here : [];
    // 计数优先用服务端每桶真实计数（长区间降采样后 entries_here/exits_here 只是
    // 截断样本）；未降采样（逐日）时无 buy_count/sell_count，回退到按样本逐条计数。
    if (typeof point.buy_count === "number" || typeof point.sell_count === "number") {
      bin.buyCount += point.buy_count ?? 0;
      bin.sellCount += point.sell_count ?? 0;
    } else {
      for (const entry of entries) {
        if (actionForEntry(entry.direction) === "buy") bin.buyCount += 1; else bin.sellCount += 1;
      }
      for (const exit of exits) {
        if (actionForExit(exit.direction) === "buy") bin.buyCount += 1; else bin.sellCount += 1;
      }
    }
    // 展示样本（tooltip 只显示前 6 条）：用样本事件即可，无需全量。
    for (const entry of entries) {
      const action = actionForEntry(entry.direction);
      (action === "buy" ? bin.buyEvents : bin.sellEvents).push({
        symbol: entry.symbol,
        name: entry.name,
        currency: entry.currency,
        actionLabel: action === "buy" ? "买入开仓" : "卖出开仓",
      });
    }
    for (const exit of exits) {
      const action = actionForExit(exit.direction);
      (action === "buy" ? bin.buyEvents : bin.sellEvents).push({
        symbol: exit.symbol,
        name: exit.name,
        currency: exit.currency,
        actionLabel: action === "buy" ? "买入平仓" : "卖出平仓",
      });
    }
  }
  return bins;
}

function heatmapCellData(bins: HeatmapBin[], action: TradeAction) {
  const counts = bins.map((bin) => action === "buy" ? bin.buyCount : bin.sellCount);
  const rowIndex = action === "buy" ? 0 : 1;
  return counts.map((count, binIndex) => ({
    value: [binIndex, rowIndex, count],
    itemStyle: {
      borderColor: "var(--ink-inverse)",
      borderWidth: 1,
    },
  }));
}

function heatmapTooltip(params: unknown, bins: HeatmapBin[]): string {
  const item = params as { data?: { value?: [number, number, number] } };
  const [binIndex, rowIndex, count] = item.data?.value ?? [];
  if (binIndex == null || rowIndex == null || count == null) return "";
  const bin = bins[binIndex];
  if (!bin) return "";
  const events = rowIndex === 0 ? bin.buyEvents : bin.sellEvents;
  const actionLabel = rowIndex === 0 ? "买入" : "卖出";
  const period = bin.startTime === bin.endTime
    ? bin.startTime
    : `${bin.startTime} 至 ${bin.endTime}`;
  const lines = [
    `<div style="font-weight:600;margin-bottom:4px">${escapeHtml(period)}</div>`,
    `<div>${actionLabel}信号：<b>${count}</b> 个</div>`,
  ];
  for (const event of events.slice(0, 6)) {
    lines.push(`<div style="margin-top:3px">${escapeHtml(event.actionLabel)} · ${escapeHtml(event.name)}（${escapeHtml(event.symbol)}）${event.currency ? ` · ${escapeHtml(event.currency)}` : ""}</div>`);
  }
  // count 为该桶真实总数（长区间降采样后可能大于展示样本数）。
  const shown = Math.min(events.length, 6);
  if (count > shown) lines.push(`<div style="margin-top:4px;color:var(--ink-4)">另有 ${count - shown} 个信号</div>`);
  return lines.join("");
}

function tooltipForPoint(
  point: SignalEquityPoint,
  mode: ChartMode,
  series: CurrencySeries[],
  pointIndex: number,
  lastIndex: number,
  openPositions: SignalEquityOpenPosition[] | null | undefined,
  benchmark?: ReturnType<typeof buildBenchmarkSeries>,
  benchmarkCurrency = "CNY",
): string {
  const lines = [`<div style="font-weight:600;margin-bottom:4px">${escapeHtml(point.time)}</div>`];
  for (const item of series) {
    const value = mode === "return" ? item.returnValues?.[pointIndex] : item.amountValues[pointIndex];
    const text = mode === "return" ? formatPercent(value, { signed: "always" }) : formatAmount(value, item.currency);
    lines.push(`<div>${mode === "return" ? "累计收益率" : "研究盈亏"}（${escapeHtml(item.currency)}）：<b style="color:${(value ?? 0) >= 0 ? BUY_COLOR : SELL_COLOR}">${escapeHtml(text)}</b></div>`);
  }
  if (benchmark) {
    const returnValue = benchmark.returnValues[pointIndex];
    const amountValue = benchmark.amountValues?.[pointIndex];
    const close = benchmark.closeValues[pointIndex];
    const benchmarkText = mode === "return"
      ? formatPercent(returnValue, { signed: "always" })
      : formatAmount(amountValue, benchmarkCurrency);
    lines.push(`<div>${escapeHtml(BENCHMARK_LABEL)}（归一化）：<b style="color:${BENCHMARK_COLOR}">${escapeHtml(benchmarkText)}</b>${close == null ? "" : ` · 收盘 ${escapeHtml(formatPrice(close))}`}</div>`);
  }
  const shownEntries = Array.isArray(point.entries_here) ? point.entries_here : [];
  for (const entry of shownEntries) {
    const action = actionForEntry(entry.direction) === "buy" ? "买入" : "卖出";
    lines.push(
      `<div style="margin-top:5px;border-top:1px solid var(--line-soft);padding-top:4px"><b style="color:${action === "买入" ? BUY_COLOR : SELL_COLOR}">${action}开仓</b> ${escapeHtml(entry.direction_label || entry.direction)} ${escapeHtml(entry.name)}（${escapeHtml(entry.symbol)}）`,
      `<div style="padding-left:8px">入场价：${escapeHtml(formatPrice(entry.start_price))} ${escapeHtml(entry.currency ?? "")}</div></div>`,
    );
  }
  // 降采样时 entries_here 是截断样本，entries_count 给出该时间桶的真实开仓总数。
  if (typeof point.entries_count === "number" && point.entries_count > shownEntries.length) {
    lines.push(`<div style="margin-top:3px;color:var(--ink-4)">另有 ${point.entries_count - shownEntries.length} 笔开仓</div>`);
  }
  const shownExits = Array.isArray(point.exits_here) ? point.exits_here : [];
  for (const exit of shownExits) {
    const action = actionForExit(exit.direction) === "buy" ? "买入" : "卖出";
    const days = exit.holding_days == null ? "—" : `${exit.holding_days} 天`;
    lines.push(
      `<div style="margin-top:5px;border-top:1px solid var(--line-soft);padding-top:4px"><b style="color:${action === "买入" ? BUY_COLOR : SELL_COLOR}">${action}平仓</b> ${escapeHtml(exit.direction_label || exit.direction)} ${escapeHtml(exit.name)}（${escapeHtml(exit.symbol)}）`,
      `<div style="padding-left:8px">入场 ${escapeHtml(formatPrice(exit.start_price))} → 出场 ${escapeHtml(formatPrice(exit.end_price))} · 持仓 ${escapeHtml(days)}</div>`,
      `<div style="padding-left:8px">方向收益：${escapeHtml(formatFractionAsPercent(exit.direction_return, { signed: "always" }))} · 盈亏：${escapeHtml(formatAmount(exit.delta_amount, exit.currency))}</div></div>`,
    );
  }
  if (typeof point.exits_count === "number" && point.exits_count > shownExits.length) {
    lines.push(`<div style="margin-top:3px;color:var(--ink-4)">另有 ${point.exits_count - shownExits.length} 笔平仓</div>`);
  }
  if (pointIndex === lastIndex && Array.isArray(openPositions) && openPositions.length > 0) {
    lines.push(`<div style="margin-top:6px;border-top:1px dashed var(--line);padding-top:4px;font-weight:600">当前仍在持仓（最近 ${openPositions.length} 个）</div>`);
    for (const position of openPositions) {
      lines.push(`<div style="margin-top:4px"><b>持仓中</b> ${escapeHtml(position.direction_label || position.direction)} ${escapeHtml(position.name)}（${escapeHtml(position.symbol)}） · 盯市盈亏 ${escapeHtml(formatAmount(position.unrealized_amount, position.currency))}</div>`);
    }
  }
  return lines.join("");
}

export const SignalEquityChart = React.memo(function SignalEquityChart({ points, benchmarkBars, openPositions, summary, windowDescriptor }: SignalEquityChartProps) {
  const [chartMode, setChartMode] = useState<ChartMode>("amount");
  const [benchmarkState, setBenchmarkState] = useState<{ bars: MarketDataPriceBar[]; requestKey: string }>({ bars: [], requestKey: "" });
  const currencySeries = useMemo(() => buildCurrencySeries(points, summary), [points, summary]);
  const hasResearchReturnSeries = currencySeries.some((series) => series.returnValues !== null);
  const mode = chartMode === "return" && hasResearchReturnSeries ? "return" : "amount";
  // seriesForMode 之前是每次 render 都新建数组（filter 出来的引用总是新的），
  // 让下面 option 的 useMemo 引用失效、ECharts 跟着多触发一次 notMerge 更新。
  // 这里收进 useMemo，依赖只有 [currencySeries, mode] 两个值稳定量。
  const seriesForMode = useMemo(
    () => (mode === "return"
      ? currencySeries.filter((series) => series.returnValues !== null)
      : currencySeries),
    [currencySeries, mode],
  );
  const benchmarkRange = useMemo(() => {
    if (points.length === 0) return null;
    const start = dateKey(points[0].time);
    const end = dateKey(points[points.length - 1].time);
    return start && end ? { start, end } : null;
  }, [points]);
  const benchmarkRangeKey = benchmarkRange ? `${BENCHMARK_SYMBOL}:${benchmarkRange.start}:${benchmarkRange.end}` : "";

  useEffect(() => {
    let cancelled = false;
    if (benchmarkBars !== undefined) return () => { cancelled = true; };
    if (!benchmarkRange) return () => { cancelled = true; };
    const query = new URLSearchParams({
      symbol: BENCHMARK_SYMBOL,
      interval: "1d",
      start: benchmarkRange.start,
      end: benchmarkRange.end,
      limit: "4000",
    });
    apiFetch<MarketDataPriceBar[]>(`/api/market-data/bars?${query.toString()}`, { retries: 0 })
      .then((bars) => {
        if (!cancelled) setBenchmarkState({ bars: Array.isArray(bars) ? bars : [], requestKey: benchmarkRangeKey });
      })
      .catch(() => {
        if (!cancelled) setBenchmarkState({ bars: [], requestKey: benchmarkRangeKey });
      });
    return () => { cancelled = true; };
  }, [benchmarkBars, benchmarkRange, benchmarkRangeKey]);

  const benchmarkCurrency = summary?.minimum_capital_by_currency?.CNY
    ? "CNY"
    : currencySeries[0]?.currency ?? "CNY";
  const benchmarkScaleCapital = summary?.minimum_capital_by_currency?.[benchmarkCurrency]?.minimum_capital ?? null;
  const benchmark = useMemo(
    () => buildBenchmarkSeries(
      points,
      benchmarkBars ?? (benchmarkState.requestKey === benchmarkRangeKey ? benchmarkState.bars : []),
      benchmarkScaleCapital,
    ),
    [benchmarkBars, benchmarkRangeKey, benchmarkScaleCapital, benchmarkState, points],
  );

  const option = useMemo(() => {
    if (points.length === 0 || seriesForMode.length === 0) return null;
    const times = points.map((point) => point.time);
    const benchmarkValues = benchmark
      ? mode === "return" ? benchmark.returnValues : (benchmark.amountValues ?? [])
      : [];
    const valueSets = [
      ...seriesForMode.map((series) => mode === "return" ? series.returnValues ?? [] : series.amountValues),
      ...(benchmarkValues.length > 0 ? [benchmarkValues.filter((value): value is number => value != null)] : []),
    ];
    const { min: yMin, max: yMax } = resolveSymmetricYAxisBounds(valueSets);
    const heatmapBins = buildHeatmapBins(points);
    const heatmapTimes = heatmapBins.map((bin) => bin.startTime === bin.endTime
      ? bin.startTime
      : `${bin.startTime.slice(0, 10)}~${bin.endTime.slice(0, 10)}`);
    const buyHeatMaximum = Math.max(1, ...heatmapBins.map((bin) => bin.buyEvents.length));
    const sellHeatMaximum = Math.max(1, ...heatmapBins.map((bin) => bin.sellEvents.length));
    const lineNames = seriesForMode.map((series) => `${mode === "return" ? "累计收益率" : "研究盈亏"}（${series.currency}）`);
    const benchmarkName = `${BENCHMARK_LABEL}（归一化）`;
    const buyHeatSeriesIndex = seriesForMode.length + (benchmark ? 1 : 0);
    const sellHeatSeriesIndex = buyHeatSeriesIndex + 1;

    return {
      animationDuration: 280,
      tooltip: {
        trigger: "axis",
        confine: true,
        axisPointer: { type: "cross", crossStyle: { color: ZERO_LINE_COLOR, type: "dashed" } },
        formatter: (params: unknown) => {
          const entries = params as Array<{ seriesType?: string; dataIndex?: number }>;
          const pointIndex = entries.find((entry) => entry.seriesType === "line")?.dataIndex;
          return pointIndex == null || !points[pointIndex]
            ? ""
            : tooltipForPoint(points[pointIndex], mode, seriesForMode, pointIndex, points.length - 1, openPositions, benchmark, benchmarkCurrency);
        },
      },
      legend: {
        data: [...lineNames, ...(benchmark ? [benchmarkName] : []), "买入热度", "卖出热度"],
        top: 4,
        right: 18,
        textStyle: { color: "var(--ink-3)", fontSize: 11 },
        itemWidth: 12,
        itemHeight: 10,
      },
      visualMap: [
        {
          show: false,
          type: "continuous",
          min: 0,
          max: buyHeatMaximum,
          dimension: 2,
          seriesIndex: buyHeatSeriesIndex,
          inRange: { color: ["rgba(var(--up-rgb), 0.035)", "rgba(var(--up-rgb), 0.92)"] },
        },
        {
          show: false,
          type: "continuous",
          min: 0,
          max: sellHeatMaximum,
          dimension: 2,
          seriesIndex: sellHeatSeriesIndex,
          inRange: { color: ["rgba(var(--down-rgb), 0.035)", "rgba(var(--down-rgb), 0.92)"] },
        },
      ],
      grid: [
        { left: 68, right: 22, top: 36, bottom: 156 },
        { left: 68, right: 22, height: 54, bottom: 68 },
      ],
      dataZoom: [
        { type: "inside", xAxisIndex: [0, 1], filterMode: "none" },
        { type: "slider", xAxisIndex: [0, 1], height: 18, bottom: 20, borderColor: "var(--line)", fillerColor: "rgba(var(--up-rgb), 0.12)" },
      ],
      xAxis: [
        {
          type: "category", gridIndex: 0, data: times, boundaryGap: false,
          axisLabel: { fontSize: 11, color: "var(--ink-3)", hideOverlap: true },
          axisLine: { show: true, lineStyle: { color: "var(--line)" } }, axisTick: { show: false },
        },
        {
          type: "category", gridIndex: 1, data: heatmapTimes, boundaryGap: true,
          axisLabel: { show: false }, axisLine: { show: false }, axisTick: { show: false },
        },
      ],
      yAxis: [
        {
          type: "value", gridIndex: 0, min: yMin, max: yMax,
          axisLabel: { fontSize: 11, color: "var(--ink-3)", formatter: (value: number) => mode === "return" ? `${value.toFixed(0)}%` : value.toLocaleString("en-US") },
          splitLine: { lineStyle: { color: "var(--line-soft)" } }, axisLine: { show: true, lineStyle: { color: "var(--line)" } }, axisTick: { show: false }, splitNumber: 6,
        },
        {
          type: "category", gridIndex: 1, data: ["买入", "卖出"], inverse: true,
          axisLabel: { fontSize: 10, color: "var(--ink-3)" }, axisLine: { show: false }, axisTick: { show: false }, splitLine: { show: false },
        },
      ],
      series: [
        ...seriesForMode.map((series, index) => ({
          name: `${mode === "return" ? "累计收益率" : "研究盈亏"}（${series.currency}）`,
          type: "line",
          data: mode === "return" ? series.returnValues : series.amountValues,
          smooth: true,
          smoothMonotone: "x",
          showSymbol: false,
          lineStyle: { width: 2.5, color: seriesThemeColor(series.currency) },
          areaStyle: seriesForMode.length === 1 ? { color: `${seriesThemeColor(series.currency)}33` } : undefined,
          markLine: index === 0 ? { symbol: "none", silent: true, data: [{ yAxis: 0, lineStyle: { type: "dashed", color: ZERO_LINE_COLOR, width: 1 } }] } : undefined,
          z: 3,
        })),
        ...(benchmark ? [{
          name: benchmarkName,
          type: "line",
          data: mode === "return" ? benchmark.returnValues : benchmark.amountValues,
          smooth: true,
          smoothMonotone: "x",
          showSymbol: false,
          connectNulls: false,
          lineStyle: { width: 2, type: "dashed", color: BENCHMARK_COLOR },
          itemStyle: { color: BENCHMARK_COLOR },
          z: 2,
        }] : []),
        {
          name: "买入热度", type: "heatmap", xAxisIndex: 1, yAxisIndex: 1,
          data: heatmapCellData(heatmapBins, "buy"),
          emphasis: { itemStyle: { borderColor: BUY_COLOR, borderWidth: 1.5 } },
          tooltip: { trigger: "item", formatter: (params: unknown) => heatmapTooltip(params, heatmapBins) },
          z: 5,
        },
        {
          name: "卖出热度", type: "heatmap", xAxisIndex: 1, yAxisIndex: 1,
          data: heatmapCellData(heatmapBins, "sell"),
          emphasis: { itemStyle: { borderColor: SELL_COLOR, borderWidth: 1.5 } },
          tooltip: { trigger: "item", formatter: (params: unknown) => heatmapTooltip(params, heatmapBins) },
          z: 5,
        },
      ],
    };
  }, [benchmark, benchmarkCurrency, mode, openPositions, points, seriesForMode]);

  // returnEntries 提到 useMemo：每 render 都 Object.entries + filter 一遍是浪费，
  // 这里 summary 变化（切段、换币种）才会重算；deps 走根 prop summary (React Compiler
  // 规则：deps 必须是 derived 变量从属的根 props，不再拆 minimum_capital_by_currency
  // 子字段)。
  const returnEntries = useMemo(
    () =>
      Object.entries(summary?.minimum_capital_by_currency ?? {})
        .filter(([, bucket]) => bucket.return_pct != null),
    [summary],
  );
  const returnHeadline = returnEntries.length === 1
    ? formatFractionAsPercent(returnEntries[0][1].return_pct, { signed: "always" })
    : returnEntries.length > 1 ? `${returnEntries.length} 币种` : "—";
  const returnLabel = returnEntries.length === 1 ? `累计收益 (${returnEntries[0][0]})` : "累计收益";
  const maxDrawdown = seriesForMode.length === 1 && seriesForMode[0].returnValues
    ? calculateMaxDrawdown(seriesForMode[0].returnValues)
    : null;
  // KPI 卡 4 项：上屏纯展示，summary/seriesForMode 变化（切信号段、换币种、换模式）才重算；
  // 切图表模式 / 调整 zoom 不该让 kpis 数组引用变。React Compiler 提示：
  // source deps 必须是 derived 变量从属的根 props（这里即 summary / seriesForMode），
  // 不能再拆到 win_rate_pct / segment_count 这些子字段。
  const kpis = useMemo(() => [
    { label: returnLabel, value: returnHeadline, tone: returnHeadline.startsWith("-") ? "is-down" : "is-up" },
    { label: "最大回撤", value: maxDrawdown == null ? "按币种查看" : `-${maxDrawdown.toFixed(2)}%`, tone: "is-down" },
    { label: "胜率", value: summary?.win_rate_pct == null ? "—" : `${summary.win_rate_pct.toFixed(1)}%`, tone: "" },
    { label: "信号段", value: String(summary?.segment_count ?? 0), tone: "" },
  ], [returnLabel, returnHeadline, maxDrawdown, summary]);

  if (!option) {
    return <div className="signal-equity-chart-empty">当前筛选条件下没有可绘制研究盈亏曲线的信号段数据。</div>;
  }

  return (
    <section className="signal-card signal-equity-card">
      <header className="signal-card-header signal-equity-card-header">
        <div>
          <strong>{mode === "amount" ? "研究盈亏与交易热点" : "累计收益率与交易热点"}</strong>
          <small>{windowDescriptor} · 收益率 = 研究盈亏 ÷ 对应最低资金，与 KPI 口径一致。</small>
        </div>
        <div className="signal-equity-kpi-grid" aria-label="收益曲线核心指标">
          {kpis.map((kpi) => <div key={kpi.label} className={`signal-equity-kpi ${kpi.tone}`.trim()}><strong>{kpi.value}</strong><small>{kpi.label}</small></div>)}
        </div>
      </header>
      <div className="signal-equity-chart-actions" role="group" aria-label="收益图口径切换">
        <button type="button" className={mode === "amount" ? "is-active" : ""} onClick={() => setChartMode("amount")}>研究盈亏金额</button>
        <button type="button" className={mode === "return" ? "is-active" : ""} onClick={() => setChartMode("return")} disabled={!hasResearchReturnSeries}>研究累计收益率</button>
        <span className="signal-equity-heatmap-note">交易热力图：颜色越深，区间内买入或卖出信号越集中；紫色虚线为沪深300ETF归一化走势</span>
      </div>
      <div className="signal-equity-chart-body" aria-label="研究盈亏、研究累计收益率和买卖信号热力图">
        <ReactECharts className="signal-equity-chart-echarts" option={option} notMerge lazyUpdate />
      </div>
    </section>
  );
});
