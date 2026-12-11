"use client";

import { ThemedECharts as ReactECharts } from "@/components/themed-echarts";

import { useMemo, useState } from "react";
import { Segmented } from "antd";
import type { DcaEquityPoint } from "@/lib/api-types/dca";
import { formatNumber, formatPercent } from "./dca-format";

type ChartMode = "return" | "profit" | "assets";

export function DcaEquityChart({ points, currency }: { points: DcaEquityPoint[]; currency: string }) {
  const [mode, setMode] = useState<ChartMode>("return");
  const option = useMemo(() => {
    const curves = mode === "assets"
      ? [{ name: "累计注资", field: "invested_amount" as const, color: "var(--series-amber)" }, { name: "持仓市值", field: "market_value" as const, color: "var(--series-teal)" },
        { name: "剩余现金", field: "cash_balance" as const, color: "var(--series-slate)" }, { name: "总资产", field: "total_assets" as const, color: "var(--series-blue)" }]
      : [{ name: mode === "return" ? "累计收益率" : "累计收益金额", field: mode === "return" ? "return_pct" as const : "profit" as const, color: "var(--series-blue)" }];
    const dates = points.map((point) => point.date);
    return {
      animation: false,
      aria: { enabled: true },
      tooltip: { trigger: "axis", confine: true },
      legend: { top: 0, type: "scroll", textStyle: { fontSize: 11 } },
      grid: [{ left: 70, right: 24, top: 48, bottom: 140 }, { left: 70, right: 24, height: 54, bottom: 52 }],
      axisPointer: { link: [{ xAxisIndex: "all" }] },
      xAxis: [
        { type: "category", data: dates, boundaryGap: false, axisLine: { onZero: false }, axisLabel: { show: false } },
        { type: "category", data: dates, boundaryGap: false, gridIndex: 1, axisLine: { onZero: false }, axisLabel: { hideOverlap: true } },
      ],
      yAxis: [
        { type: "value", name: mode === "return" ? "%" : currency, splitNumber: 4, axisLabel: { formatter: "{value}" } },
        { type: "value", gridIndex: 1, name: "注资 / 买入", splitNumber: 1, splitLine: { show: false } },
      ],
      dataZoom: [{ type: "inside", xAxisIndex: [0, 1], filterMode: "none" }, { type: "slider", xAxisIndex: [0, 1], bottom: 0, height: 20, filterMode: "none" }],
      series: [
        ...curves.map((curve) => ({
          name: curve.name, type: "line", showSymbol: points.length === 1, symbolSize: 6, connectNulls: false,
          data: points.map((point) => point[curve.field]), itemStyle: { color: curve.color }, lineStyle: { width: 2 },
          tooltip: { valueFormatter: (value: number | null) => mode === "return" ? formatPercent(value) : formatNumber(value) },
          ...(mode !== "assets" ? { markLine: { silent: true, symbol: "none", label: { show: false }, data: [{ yAxis: 0 }] } } : {}),
        })),
        { name: "当日注资", type: "bar", xAxisIndex: 1, yAxisIndex: 1, barMaxWidth: 12,
          data: points.map((point) => point.contribution), itemStyle: { color: "var(--series-amber)" },
          tooltip: { valueFormatter: (value: number | null) => formatNumber(value) } },
        { name: "当日模拟买入", type: "bar", xAxisIndex: 1, yAxisIndex: 1, barMaxWidth: 12,
          data: points.map((point) => point.purchase_amount), itemStyle: { color: "var(--brand)" },
          tooltip: { valueFormatter: (value: number | null) => formatNumber(value) } },
      ],
    };
  }, [currency, mode, points]);

  return (
    <section aria-label="定投收益曲线" className="kline-dca-equity">
      <div className="kline-dca-chart-toolbar">
        <Segmented<ChartMode> value={mode} onChange={setMode} options={[
          { label: "累计收益率", value: "return" }, { label: "累计收益额", value: "profit" }, { label: "资金与资产", value: "assets" },
        ]} />
        <span>{points.length} 个交易日 · 可拖动底部滑块缩放</span>
      </div>
      <ReactECharts option={option} notMerge className="kline-dca-equity-chart" style={{ height: 400 }} />
      <details className="kline-dca-explanation"><summary>计算说明</summary>
        <p className="kline-dca-note">收益按含现金的总资产及累计注资计算；下方分别显示定期注资与模拟买入金额，初始本金已计入累计注资。金额单位：{currency}。</p>
      </details>
    </section>
  );
}
