"use client";

import { ThemedECharts as ReactECharts } from "@/components/themed-echarts";

import { useMemo } from "react";


type EquityPoint = {
  curve_time: string;
  equity: number;
  drawdown_pct: number;
  return_pct: number;
};

type TradeMarker = {
  trade_time: string;
  side: string;
  price: number;
  pnl: number | null;
  trade_type: string;
};

type EquityChartProps = {
  points: EquityPoint[];
  trades?: TradeMarker[];
};

/** 在曲线上找到与交易时间最接近的点，返回该点的权益值用于标记定位 */
function findNearestEquity(points: EquityPoint[], tradeTime: string): number {
  if (points.length === 0) return 0;
  let best = points[0];
  let bestDiff = Math.abs(new Date(best.curve_time).getTime() - new Date(tradeTime).getTime());
  for (const p of points) {
    const diff = Math.abs(new Date(p.curve_time).getTime() - new Date(tradeTime).getTime());
    if (diff < bestDiff) {
      bestDiff = diff;
      best = p;
    }
  }
  return best.equity;
}

/** 找到最大回撤区间：连续低于 0 的最深回撤段 */
function findDrawdownZone(points: EquityPoint[]): { start: string; end: string; peak: number; trough: number } | null {
  if (points.length < 2) return null;

  let maxDd = 0;
  let maxStart = 0;
  let maxEnd = 0;

  let inDrawdown = false;
  let ddStart = 0;

  for (let i = 0; i < points.length; i++) {
    const dd = Math.abs(points[i].drawdown_pct);
    if (dd > 0.01) {
      if (!inDrawdown) {
        ddStart = i;
        inDrawdown = true;
      }
      if (dd > maxDd) {
        maxDd = dd;
        maxStart = ddStart;
        maxEnd = i;
      }
    } else {
      inDrawdown = false;
    }
  }

  if (maxDd < 0.01) return null;

  return {
    start: points[maxStart].curve_time,
    end: points[maxEnd].curve_time,
    peak: points[Math.max(0, maxStart - 1)]?.equity ?? points[maxStart].equity,
    trough: points[maxEnd].equity,
  };
}

/** 将收益率曲线拆分为盈利段和亏损段，用于分段着色 */
function buildReturnSegments(points: EquityPoint[]): {
  positive: Array<[string, number | null]>;
  negative: Array<[string, number | null]>;
} {
  const positive: Array<[string, number | null]> = [];
  const negative: Array<[string, number | null]> = [];

  for (const p of points) {
    const key = p.curve_time;
    if (p.return_pct >= 0) {
      positive.push([key, p.return_pct]);
      negative.push([key, null]);
    } else {
      positive.push([key, null]);
      negative.push([key, p.return_pct]);
    }
  }

  return { positive, negative };
}

export function EquityChart({ points, trades = [] }: EquityChartProps) {
  // 把所有从 points / trades 派生的数据收进同一个 useMemo：markAreaData /
  // buyMarkers / sellMarkers 都是每次 render 重建的数组（之前是直接放在
  // 渲染体里、然后被下面的 useMemo 当作依赖，导致 option 在每次 render 都
  // 被无效重算，ECharts 也跟着多触发一次 notMerge 更新）。把这些派生量
  // 显式 memo 化后，option 的 deps 全部是稳定引用，memo 才真正生效。
  const derived = useMemo(() => {
    const firstPoint = points[0];
    const equitySeries = points.map((item) => item.equity);
    const returnSeries = points.map((item) => item.return_pct);
    const drawdownSeries = points.map((item) => -Math.abs(item.drawdown_pct));
    const percentValues = [...returnSeries, ...drawdownSeries, 0];
    const percentMin = percentValues.length > 0 ? Math.min(...percentValues) : 0;
    const percentMax = percentValues.length > 0 ? Math.max(...percentValues) : 0;
    const percentPadding = Math.max(1, Math.ceil((percentMax - percentMin) * 0.18));

    const drawdownZone = findDrawdownZone(points);
    const returnSegments = buildReturnSegments(points);

    const buyMarkers = trades
      .filter((t) => t.side.toLowerCase() === "buy")
      .map((t) => ({
        coord: [t.trade_time, findNearestEquity(points, t.trade_time)],
        value: `买 ${t.price.toFixed(2)}`,
      }));
    const sellMarkers = trades
      .filter((t) => t.side.toLowerCase() === "sell")
      .map((t) => ({
        coord: [t.trade_time, findNearestEquity(points, t.trade_time)],
        value: `卖 ${t.price.toFixed(2)}`,
      }));

    // firstPoint 在空 points 下为空；option 体使用这两个值时要求 non-null，
    // 沿用原代码的契约（空 points 会让 chart 抛错，属于"上游不应传入空数组"）。
    // 把这两个值也放进 derived，让所有依赖都在同一个 memo 块里稳定。
    const highestEquityPoint = firstPoint
      ? points.reduce((best, item) => (item.equity > best.equity ? item : best), firstPoint)
      : firstPoint;
    const worstDrawdownPoint = firstPoint
      ? points.reduce(
          (best, item) => (Math.abs(item.drawdown_pct) > Math.abs(best.drawdown_pct) ? item : best),
          firstPoint,
        )
      : firstPoint;

    const markAreaData: Array<[
      { name: string; xAxis: string; itemStyle: Record<string, unknown> },
      { xAxis: string },
    ]> = [];
    if (drawdownZone && worstDrawdownPoint) {
      markAreaData.push([
        {
          name: `最大回撤 ${Math.abs(worstDrawdownPoint.drawdown_pct).toFixed(2)}%`,
          xAxis: drawdownZone.start,
          itemStyle: {
            color: "rgba(var(--up-rgb), 0.08)",
            borderColor: "rgba(var(--up-rgb), 0.3)",
            borderWidth: 1,
            borderType: "dashed",
          },
        },
        { xAxis: drawdownZone.end },
      ]);
    }

    return {
      equitySeries,
      returnSeries,
      drawdownSeries,
      percentMin,
      percentMax,
      percentPadding,
      drawdownZone,
      returnSegments,
      buyMarkers,
      sellMarkers,
      markAreaData,
      highestEquityPoint,
      worstDrawdownPoint,
    };
  }, [points, trades]);

  const {
    equitySeries,
    returnSeries,
    drawdownSeries,
    percentMin,
    percentMax,
    percentPadding,
    drawdownZone,
    returnSegments,
    buyMarkers,
    sellMarkers,
    markAreaData,
    highestEquityPoint,
    worstDrawdownPoint,
  } = derived;

  const option = useMemo(
    () => ({
      color: ["var(--series-blue)", "var(--down)", "var(--up)", "var(--series-teal)", "var(--series-pink)"],
      tooltip: {
        trigger: "axis",
        backgroundColor: "var(--bg-surface)",
        borderWidth: 0,
        textStyle: { color: "var(--ink-1)", fontSize: 12 },
        formatter: (params: Array<{ axisValueLabel: string; color: string; seriesName: string; data: number | string | null }>) => {
          const lines = [`<strong>${params[0]?.axisValueLabel ?? "-"}</strong>`];
          for (const item of params) {
            if (item.data === null || item.data === undefined) continue;
            if (item.seriesName === "权益") {
              lines.push(`权益：<strong>${Number(item.data).toLocaleString()}</strong>`);
            } else if (item.seriesName === "收益率") {
              const val = Number(item.data);
              const color = val >= 0 ? "var(--up)" : "var(--down)";
              lines.push(`收益率：<span style="color:${color}">${val.toFixed(2)}%</span>`);
            } else if (item.seriesName === "回撤") {
              lines.push(`回撤：<span style="color:var(--down)">${Number(item.data).toFixed(2)}%</span>`);
            } else if (item.seriesName === "盈利段" || item.seriesName === "亏损段") {
              // 分段着色系列，tooltip 中不重复显示
              continue;
            }
          }
          return lines.join("<br/>");
        },
      },
      legend: {
        top: 0,
        data: ["权益", "收益率", "回撤"],
        textStyle: { color: "var(--ink-3)" },
      },
      grid: { left: 54, right: 42, top: 46, bottom: 44 },
      dataZoom: [
        {
          type: "inside",
          xAxisIndex: 0,
          filterMode: "none",
        },
        {
          type: "slider",
          xAxisIndex: 0,
          height: 20,
          bottom: 8,
          borderColor: "var(--line)",
          backgroundColor: "var(--bg-soft)",
          fillerColor: "rgba(var(--brand-rgb), 0.08)",
          handleStyle: { color: "var(--brand)" },
          textStyle: { color: "var(--ink-3)", fontSize: 10 },
          filterMode: "none",
        },
      ],
      xAxis: {
        type: "category",
        data: points.map((item) => item.curve_time),
        axisLabel: {
          color: "var(--ink-3)",
          showMaxLabel: true,
          showMinLabel: true,
          formatter: (value: string) => value.slice(5, 16).replace(" ", "\n"),
        },
        axisLine: { lineStyle: { color: "var(--line)" } },
        axisTick: { show: false },
      },
      yAxis: [
        {
          type: "value",
          name: "权益",
          nameTextStyle: { color: "var(--ink-3)" },
          axisLabel: {
            color: "var(--ink-3)",
            formatter: (value: number) => value.toLocaleString(),
          },
          splitLine: { lineStyle: { color: "var(--chart-grid)" } },
        },
        {
          type: "value",
          name: "收益 / 回撤",
          position: "right",
          min: Math.floor(percentMin - percentPadding),
          max: Math.ceil(percentMax + percentPadding),
          nameTextStyle: { color: "var(--ink-3)" },
          axisLabel: {
            color: "var(--ink-3)",
            formatter: (value: number) => `${value}%`,
          },
          splitLine: { show: false },
        },
      ],
      series: [
        // 盈利段着色（红涨）
        {
          name: "盈利段",
          type: "line",
          yAxisIndex: 1,
          data: returnSegments.positive,
          smooth: true,
          symbol: "none",
          lineStyle: { width: 0 },
          areaStyle: { color: "rgba(var(--up-rgb), 0.06)", origin: "auto" },
          stack: "return-zone",
          z: 0,
        },
        // 亏损段着色（绿跌）
        {
          name: "亏损段",
          type: "line",
          yAxisIndex: 1,
          data: returnSegments.negative,
          smooth: true,
          symbol: "none",
          lineStyle: { width: 0 },
          areaStyle: { color: "rgba(var(--down-rgb), 0.06)", origin: "auto" },
          stack: "return-zone",
          z: 0,
        },
        // 权益主线
        {
          name: "权益",
          type: "line",
          data: equitySeries,
          smooth: true,
          symbol: "none",
          itemStyle: { color: "var(--series-blue)" },
          lineStyle: { width: 2.5, color: "var(--series-blue)" },
          areaStyle: { color: "rgba(var(--brand-rgb), 0.05)" },
          markPoint: {
            symbolSize: 36,
            label: { color: "var(--ink-1)", fontSize: 11, formatter: "高点" },
            itemStyle: { color: "var(--series-blue)" },
            data: [{ coord: [highestEquityPoint.curve_time, highestEquityPoint.equity] }],
          },
          markArea: {
            silent: true,
            label: {
              position: "insideTop",
              color: "var(--accent-ink)",
              fontSize: 11,
              fontWeight: "bold",
            },
            data: markAreaData,
          },
          z: 2,
        },
        // 收益率曲线
        {
          name: "收益率",
          type: "line",
          yAxisIndex: 1,
          data: returnSeries,
          smooth: true,
          symbol: "none",
          itemStyle: { color: "var(--series-teal)" },
          lineStyle: { width: 1.5, color: "var(--series-teal)", type: "dashed" },
          markLine: {
            symbol: "none",
            lineStyle: { color: "rgba(var(--ink-4-rgb), 0.5)", type: "dashed" },
            label: { show: false },
            data: [{ yAxis: 0 }],
          },
          z: 1,
        },
        // 回撤曲线
        {
          name: "回撤",
          type: "line",
          yAxisIndex: 1,
          data: drawdownSeries,
          smooth: true,
          symbol: "none",
          itemStyle: { color: "var(--down)" },
          lineStyle: { width: 1.5, color: "var(--down)" },
          areaStyle: { color: "rgba(var(--down-rgb), 0.06)" },
          markPoint: {
            symbolSize: 36,
            label: { color: "var(--down)", fontSize: 11, formatter: "最深" },
            itemStyle: { color: "var(--down)" },
            data: [{ coord: [worstDrawdownPoint.curve_time, -Math.abs(worstDrawdownPoint.drawdown_pct)] }],
          },
          z: 1,
        },
        // 买入标记（仅在有交易数据时显示）
        ...(buyMarkers.length > 0
          ? [
              {
                name: "买入",
                type: "scatter",
                yAxisIndex: 0,
                data: buyMarkers.map((m) => ({ value: m.coord, label: m.value })),
                symbol: "triangle",
                symbolSize: 10,
                symbolRotate: 0,
                itemStyle: { color: "var(--up)", borderColor: "var(--ink-inverse)", borderWidth: 1 },
                z: 10,
              },
            ]
          : []),
        // 卖出标记
        ...(sellMarkers.length > 0
          ? [
              {
                name: "卖出",
                type: "scatter",
                yAxisIndex: 0,
                data: sellMarkers.map((m) => ({ value: m.coord, label: m.value })),
                symbol: "diamond",
                symbolSize: 10,
                itemStyle: { color: "var(--down)", borderColor: "var(--ink-inverse)", borderWidth: 1 },
                z: 10,
              },
            ]
          : []),
      ],
    }),
    // 所有从 points / trades 派生的值（markAreaData、buyMarkers、sellMarkers
    // 等）都已在上方 derived useMemo 中按引用稳定化。把所有用到的解构值都
    // 列出来不仅满足 react-hooks/exhaustive-deps，也跟 derived 同步变化——
    // 任何一个变都意味着 derived 已变，memo 失效等价于 [derived] 的失效条件。
    [
      buyMarkers,
      drawdownSeries,
      equitySeries,
      highestEquityPoint,
      markAreaData,
      percentMax,
      percentMin,
      percentPadding,
      points,
      returnSegments,
      returnSeries,
      sellMarkers,
      worstDrawdownPoint,
    ],
  );

  return (
    <div className="chart-frame equity-chart-frame">
      <ReactECharts className="equity-chart-echarts" option={option} notMerge lazyUpdate />
      {/* 图例说明叠加层 */}
      <div className="equity-chart-legend-bar">
        {buyMarkers.length > 0 || sellMarkers.length > 0 ? (
          <span className="equity-legend-item">
            <span className="equity-legend-icon buy-icon" /> 买入
            <span className="equity-legend-sep">|</span>
            <span className="equity-legend-icon sell-icon" /> 卖出
          </span>
        ) : null}
        {drawdownZone ? (
          <span className="equity-legend-item">
            <span className="equity-legend-icon dd-zone-icon" /> 最大回撤区间
          </span>
        ) : null}
      </div>
    </div>
  );
}
