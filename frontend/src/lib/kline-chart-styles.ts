import type { CandleType, LineType, PolygonType, TooltipShowRule, YAxisPosition, YAxisType } from "klinecharts";
import type { DeepPartial, Styles } from "klinecharts";
import type { KlineTradingChartMode } from "./kline-chart-model";
import { resolveChartTheme, type StudioTheme } from "./theme";

export function buildChartStyles(chartMode: KlineTradingChartMode, theme: StudioTheme): DeepPartial<Styles> {
  const solid = "solid" as LineType;
  const dashed = "dashed" as LineType;
  const font = 'Arial, "PingFang SC", "Microsoft YaHei", sans-serif';
  const up = "var(--chart-up)";
  const down = "var(--chart-down)";
  const neutral = "var(--ink-4)";
  const axisText = { show: true, color: "var(--chart-text)", size: 12, family: font, weight: 400, marginStart: 8, marginEnd: 8 };
  const crosshairText = {
    show: true, color: "var(--tooltip-text)", backgroundColor: "var(--tooltip-bg)", borderColor: "var(--tooltip-bg)",
    borderSize: 0, borderRadius: 2, size: 12, family: font, weight: 400,
    paddingLeft: 6, paddingRight: 6, paddingTop: 4, paddingBottom: 4,
  };
  const crosshairLine = { show: true, size: 1, color: "var(--ink-4)", style: dashed, dashedValue: [3, 3] };
  return resolveChartTheme<DeepPartial<Styles>>({
    grid: {
      show: true,
      horizontal: { show: true, size: 1, color: "var(--chart-grid)", style: solid },
      vertical: { show: true, size: 1, color: "var(--chart-grid)", style: solid },
    },
    candle: {
      type: (chartMode === "line" ? "area" : "candle_solid") as CandleType,
      bar: {
        upColor: up,
        downColor: down,
        noChangeColor: neutral,
        upBorderColor: up,
        downBorderColor: down,
        noChangeBorderColor: neutral,
        upWickColor: up,
        downWickColor: down,
        noChangeWickColor: neutral,
      },
      area: {
        lineSize: 1.5, lineColor: "var(--series-blue)", value: "close", smooth: false,
        backgroundColor: "transparent", point: { show: false },
      },
      priceMark: {
        show: true,
        high: { show: false },
        low: { show: false },
        last: {
          show: true,
          upColor: chartMode === "line" ? "var(--series-blue)" : "var(--chart-last-up)",
          downColor: chartMode === "line" ? "var(--series-blue)" : "var(--chart-last-down)",
          noChangeColor: chartMode === "line" ? "var(--series-blue)" : "var(--chart-last-flat)",
          line: { show: true, style: dashed, dashedValue: [2, 3], size: 1 },
          text: { ...crosshairText, paddingTop: 3, paddingBottom: 3 },
        },
      },
      // 行情明细由独立悬浮卡片展示，避免图表顶部重复绘制一套 OHLC。
      tooltip: { showRule: "none" as TooltipShowRule },
    },
    indicator: {
      bars: [{ style: "fill" as PolygonType, upColor: "rgba(var(--chart-up-rgb), 0.38)", downColor: "rgba(var(--chart-down-rgb), 0.38)", noChangeColor: "rgba(var(--ink-4-rgb), 0.38)" }],
      lines: [
        { color: "var(--series-amber)", size: 1, style: solid },
        { color: "var(--series-blue)", size: 1, style: solid },
        { color: "var(--series-purple)", size: 1, style: solid },
      ],
      lastValueMark: { show: false },
      tooltip: { text: { size: 11, family: font, weight: 400, color: "var(--ink-3)" } },
    },
    xAxis: {
      show: true,
      axisLine: { show: true, color: "var(--chart-axis)", size: 1 },
      tickLine: { show: false },
      tickText: axisText,
    },
    yAxis: {
      show: true,
      type: "normal" as YAxisType,
      position: "right" as YAxisPosition,
      inside: false,
      axisLine: { show: true, color: "var(--chart-axis)", size: 1 },
      tickLine: { show: false },
      tickText: axisText,
    },
    separator: {
      size: 1,
      color: "var(--chart-axis)",
      fill: true,
      activeBackgroundColor: "rgba(var(--brand-rgb), 0.06)",
    },
    crosshair: {
      show: true,
      horizontal: { show: true, line: crosshairLine, text: crosshairText },
      vertical: { show: true, line: crosshairLine, text: crosshairText },
    },
  }, theme);
}
