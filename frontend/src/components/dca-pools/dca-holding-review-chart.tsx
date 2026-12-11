"use client";

import { useState } from "react";
import { Alert, Segmented, Select, Spin } from "antd";
import { ThemedECharts } from "@/components/themed-echarts";
import { formatNumber, formatPercent, signedNumber } from "@/components/market-data/dca-format";
import { usePoolResource } from "@/hooks/use-dca-pools";
import { buildApiPath } from "@/lib/api";

type Mode = "return" | "profit";
type Point = {
  date: string;
  current_pct: number;
  alternative_pct: number;
  current_profit: number;
  alternative_profit: number;
  gap_pct: number;
  gap_amount: number;
};
type Crossover = { date: string; leader: "current" | "alternative" };
type Curve = {
  start_date: string;
  end_date: string;
  points: Point[];
  crossovers: Crossover[];
  alternative_first_lead: string | null;
};

const currentColor = "var(--series-blue)";
const alternativeColor = "var(--series-teal)";
const gapColor = "var(--series-slate)";

function curveOption(curve: Curve, alternativeLabel: string, mode: Mode, focus?: string) {
  const showRate = mode === "return";
  const measure = showRate ? "%" : "元";
  const differenceUnit = showRate ? "个百分点" : "元";
  const dates = curve.points.map(point => point.date);
  const gap = curve.points.map(point => showRate ? point.gap_pct : point.gap_amount);
  const gapsByDate = new Map(dates.map((date, index) => [date, gap[index]]));
  const value = (number: number) => showRate ? formatPercent(number) : `${formatNumber(number)} 元`;
  const zeroLine = { yAxis: 0, lineStyle: { color: "var(--chart-axis)", type: "dashed" } };
  const focusLine = focus ? [{ xAxis: focus, lineStyle: { color: alternativeColor, type: "dashed" } }] : [];

  return {
    animation: false,
    aria: { enabled: true, decal: { show: false } },
    legend: { top: 0, type: "scroll", data: ["现行节奏", alternativeLabel] },
    grid: [{ left: 66, right: 20, top: 48, bottom: 128 },
      { left: 66, right: 20, height: 66, bottom: 40 }],
    tooltip: {
      trigger: "axis", confine: true,
      formatter: (items: { dataIndex: number }[]) => {
        const point = curve.points[items[0]?.dataIndex];
        if (!point) return "";
        const advantage = showRate ? point.gap_pct : point.gap_amount;
        return [
          point.date, `现行节奏　${value(showRate ? point.current_pct : point.current_profit)}`,
          `${alternativeLabel}　${value(showRate ? point.alternative_pct : point.alternative_profit)}`,
          `对照减现行　${signedNumber(advantage)} ${differenceUnit}`,
        ].join("<br />");
      },
    },
    axisPointer: { link: [{ xAxisIndex: "all" }] },
    xAxis: [
      { type: "category", data: dates, boundaryGap: false, axisLabel: { show: false }, axisLine: { onZero: false } },
      { type: "category", data: dates, gridIndex: 1, boundaryGap: false, axisLabel: { hideOverlap: true }, axisLine: { onZero: false } },
    ],
    yAxis: [
      { type: "value", name: showRate ? `累计收益率 (${measure})` : `累计收益额 (${measure})`, splitNumber: 4, minInterval: 0.01 },
      { type: "value", name: `收益差 (${differenceUnit})`, gridIndex: 1, splitNumber: 2 },
    ],
    dataZoom: [{ type: "inside", xAxisIndex: [0, 1], filterMode: "none", zoomOnMouseWheel: "ctrl", moveOnMouseWheel: false },
      { type: "slider", xAxisIndex: [0, 1], filterMode: "none", bottom: 5, height: 18 }],
    series: [
      {
        name: "现行节奏", type: "line", showSymbol: false, itemStyle: { color: currentColor }, lineStyle: { width: 2, type: "dashed" },
        data: curve.points.map(point => showRate ? point.current_pct : point.current_profit),
        markLine: { silent: true, symbol: "none", label: { show: false }, data: [zeroLine, ...focusLine] },
      },
      {
        name: alternativeLabel, type: "line", showSymbol: false, itemStyle: { color: alternativeColor }, lineStyle: { width: 2.5 },
        data: curve.points.map(point => showRate ? point.alternative_pct : point.alternative_profit),
      },
      {
        name: "对照减现行", type: "line", xAxisIndex: 1, yAxisIndex: 1, data: gap, showSymbol: false,
        itemStyle: { color: gapColor }, lineStyle: { width: 1.5 },
        markLine: { silent: true, symbol: "none", label: { show: false }, data: [zeroLine, ...focusLine] },
        markPoint: {
          symbol: "circle", label: { show: false },
          data: curve.crossovers.map(event => ({
            name: event.leader === "alternative" ? "对照反超" : "现行反超",
            coord: [event.date, gapsByDate.get(event.date)],
            symbolSize: event.date === focus ? 12 : 7,
            itemStyle: { color: event.leader === "alternative" ? alternativeColor : currentColor },
          })),
        },
      },
    ],
  };
}

function datePosition(curve: Curve, date: string) {
  const index = curve.points.findIndex(point => point.date === date);
  return index > 0 ? `${date} · ${index} 天后` : `${date} · 起始日`;
}

export function DcaHoldingReviewChart({ active, horizon, feeBps, revision, windows, alternative, alternativeLabel, symbol }: {
  active: boolean; horizon: number; feeBps: number; revision: number; windows: string[];
  alternative: "monthly" | "split"; alternativeLabel: string; symbol?: string;
}) {
  const [requestedStart, setRequestedStart] = useState<string>();
  const [requestedFocus, setRequestedFocus] = useState<{ request: string; date: string }>();
  const [mode, setMode] = useState<Mode>("return");
  const start = requestedStart && windows.includes(requestedStart) ? requestedStart : windows.at(-1);
  const path = active && start ? buildApiPath("/api/dca-pools/holding-review/curve", {
    start_date: start, horizon, fee_bps: feeBps, alternative, symbol,
  }) : null;
  const { data, error, key } = usePoolResource<Curve>(path, 0, revision);
  const first = data?.crossovers.find(event => event.leader === "alternative");
  const focus = requestedFocus?.request === key ? requestedFocus.date : first?.date ?? data?.crossovers[0]?.date;
  const last = data?.points.at(-1);

  if (!start) return null;
  return <section className="dca-review-curve" aria-label={symbol ? `${symbol} 收益对比曲线` : "定投组合收益对比曲线"}>
    <div className="dca-review-curve-toolbar">
      <h3>收益对比曲线</h3>
      <label>历史窗口起点 <Select aria-label="历史窗口起点" size="small" virtual={false} value={start}
        onChange={setRequestedStart} options={[...windows].reverse().map(day => ({ value: day, label: day }))} /></label>
      <Segmented<Mode> aria-label="收益曲线指标" size="small" value={mode} onChange={setMode} options={[
        { label: "累计收益率", value: "return" }, { label: "累计收益额", value: "profit" },
      ]} />
    </div>
    {error && <Alert type="error" showIcon title={error} />}
    {!error && !data && <div className="dca-review-curve-loading"><Spin /></div>}
    {data && last && <>
      <div className="dca-review-curve-summary">
        <div><span>历史模拟区间</span><strong>{data.start_date} 至 {data.end_date}</strong></div>
        <div><span>{first ? "对照首次反超" : "对照首次领先"}</span>
          <strong>{first ? datePosition(data, first.date) : data.alternative_first_lead
            ? datePosition(data, data.alternative_first_lead) : "该窗口未领先"}</strong></div>
        <div><span>到期收益差（对照 − 现行）</span><strong>{signedNumber(last.gap_amount)} 元 · {signedNumber(last.gap_pct)} 个百分点</strong></div>
      </div>
      {data.crossovers.length > 0 && <div className="dca-review-curve-events">
        <label>反超记录 <Select aria-label="反超记录" size="small" virtual={false} value={focus}
          onChange={date => setRequestedFocus({ request: key, date })}
          options={data.crossovers.map(event => ({
            value: event.date, label: `${event.date} · ${event.leader === "alternative" ? "对照反超" : "现行反超"}`,
          }))} /></label>
        <span>共 {data.crossovers.length} 次领先方切换</span>
      </div>}
      <ThemedECharts notMerge option={curveOption(data, alternativeLabel, mode, focus)}
        className="dca-review-curve-canvas" style={{ height: symbol ? 370 : 410 }} />
      <p className="dca-pools-snapshot-meta">收益差为正时对照领先，为负时现行领先。圆点标记反超日，颜色对应反超的方案。</p>
    </>}
  </section>;
}
