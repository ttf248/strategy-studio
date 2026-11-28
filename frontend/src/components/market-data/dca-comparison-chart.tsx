"use client";

import { investmentModeLabel } from "@/lib/dca-investment-mode";
import { ThemedECharts as ReactECharts } from "@/components/themed-echarts";

import { useMemo, useState } from "react";
import { Segmented } from "antd";
import type { DcaComparisonResponse, DcaComparisonPoint } from "@/lib/api-types/dca";
import { DCA_STRATEGIES, formatNumber, strategyLabel } from "./dca-format";

type Mode = "profit" | "unit_nav" | "drawdown_pct" | "position_pct" | "return_pct";
const MODES = [{ label: "收益金额", value: "profit" }, { label: "单位净值", value: "unit_nav" },
  { label: "净值回撤", value: "drawdown_pct" }, { label: "持仓比例", value: "position_pct" }, { label: "累计收益率", value: "return_pct" }];
const COLORS = ["var(--series-slate)", "var(--series-blue)", "var(--series-amber)", "var(--series-purple)"];

export function DcaComparisonChart({ data }: { data: DcaComparisonResponse }) {
  const [mode, setMode] = useState<Mode>("profit");
  const option = useMemo(() => {
    const dates = [...new Set(data.curves.flatMap((curve) => curve.points.map((p) => p.date)))].sort();
    return {
      animation: false, aria: { enabled: true }, tooltip: { trigger: "axis", confine: true },
      legend: { top: 0, type: "scroll", textStyle: { fontSize: 11 } },
      grid: { left: 66, right: 18, top: 45, bottom: 52 },
      xAxis: { type: "category", data: dates, boundaryGap: false, axisLabel: { hideOverlap: true } },
      yAxis: { type: "value", scale: mode === "unit_nav", name: mode === "profit" ? data.currency || "币种待确认" : mode === "unit_nav" ? "净值" : "%", splitNumber: 4 },
      dataZoom: [{ type: "inside", filterMode: "none" }, { type: "slider", bottom: 0, height: 18, filterMode: "none" }],
      series: DCA_STRATEGIES.flatMap((strategy, index) => {
        const curve = data.curves.find((item) => item.strategy === strategy);
        if (!curve) return [];
        const points = new Map<string, DcaComparisonPoint>(curve.points.map((point) => [point.date, point]));
        return [{ name: `${strategyLabel(strategy, data.reference_symbol)}${strategy === "fixed" ? "（基准）" : ""}`, type: "line",
          showSymbol: dates.length === 1, connectNulls: false, data: dates.map((day) => points.get(day)?.[mode] ?? null),
          itemStyle: { color: COLORS[index] }, lineStyle: { width: strategy === "fixed" ? 2.5 : 2, type: strategy === "fixed" ? "dashed" : "solid" },
          tooltip: { valueFormatter: (value: number | null) => value == null ? "—" : mode === "unit_nav" ? value.toFixed(4) : `${formatNumber(value)}${mode.endsWith("pct") ? "%" : ""}` },
        }];
      }),
    };
  }, [data, mode]);
  return <section aria-label="四策略对比曲线" className="kline-dca-comparison-chart">
    <div className="kline-dca-chart-toolbar"><Segmented value={mode} options={MODES} onChange={(value) => setMode(value as Mode)} />
      <span>{investmentModeLabel(data.parameters.investment_mode)} · 本金可能不同 · 点击图例显隐</span></div>
    <ReactECharts option={option} notMerge className="kline-dca-comparison-canvas" />
    <details className="kline-dca-explanation"><summary>计算说明</summary>
      <p className="kline-dca-note">净值剔除外部注资影响并计入费用、滑点和股息；回撤按净值历史峰值计算。累计收益率＝收益÷累计注资。</p>
    </details>
  </section>;
}
