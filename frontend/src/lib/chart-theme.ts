import type { EChartsReactProps } from "echarts-for-react";
import { resolveChartTheme, type StudioTheme } from "./theme";

type ChartOption = EChartsReactProps["option"];
export type ChartInteraction = { dataZoom?: Array<Record<string, unknown>>; legend?: Array<{ selected?: Record<string, boolean> }> };

export function buildEchartsThemeOption(option: ChartOption, theme: StudioTheme): ChartOption {
  const c = theme.tokens;
  const axis = { axisLabel: { color: c["chart-text"] }, nameTextStyle: { color: c["chart-text"] }, axisLine: { lineStyle: { color: c["chart-axis"] } }, splitLine: { lineStyle: { color: c["chart-grid"] } } };
  const resolved = resolveChartTheme(option, theme);
  const styleAxis = (value: ChartOption) => ({ ...axis, ...value,
    axisLabel: { ...axis.axisLabel, ...value.axisLabel }, nameTextStyle: { ...axis.nameTextStyle, ...value.nameTextStyle },
    axisLine: { ...axis.axisLine, ...value.axisLine, lineStyle: { ...axis.axisLine.lineStyle, ...value.axisLine?.lineStyle } },
    splitLine: { ...axis.splitLine, ...value.splitLine, lineStyle: { ...axis.splitLine.lineStyle, ...value.splitLine?.lineStyle } },
  });
  const styleLegend = (value: ChartOption) => ({ ...value, textStyle: { color: c["ink-3"], ...value.textStyle } });
  return {
    color: theme.series, backgroundColor: c["chart-canvas"], textStyle: { color: c["chart-text"] }, ...resolved,
    xAxis: Array.isArray(resolved.xAxis) ? resolved.xAxis.map(styleAxis) : resolved.xAxis ? styleAxis(resolved.xAxis) : undefined,
    yAxis: Array.isArray(resolved.yAxis) ? resolved.yAxis.map(styleAxis) : resolved.yAxis ? styleAxis(resolved.yAxis) : undefined,
    legend: Array.isArray(resolved.legend) ? resolved.legend.map(styleLegend) : styleLegend(resolved.legend ?? {}),
    tooltip: { backgroundColor: c["bg-surface"], borderColor: c.line, textStyle: { color: c["ink-1"] }, ...resolved.tooltip },
  };
}

/** 只回写交互字段，避免把旧主题的滑块、边框等样式一起保留下来。 */
export function preserveChartInteraction(next: ChartOption, previous: ChartInteraction): ChartOption {
  const result = { ...next };
  if (Array.isArray(next.dataZoom)) result.dataZoom = next.dataZoom.map((zoom: Record<string, unknown>, index: number) => {
    const saved = previous.dataZoom?.[index];
    const interaction = saved ? Object.fromEntries(["start", "end", "startValue", "endValue", "rangeMode"].filter(key => key in saved).map(key => [key, saved[key]])) : {};
    return { ...zoom, ...interaction };
  });
  const legends = Array.isArray(next.legend) ? next.legend : [next.legend];
  result.legend = legends.map((legend: Record<string, unknown>, index: number) => ({ ...legend, ...(previous.legend?.[index]?.selected ? { selected: previous.legend[index].selected } : {}) }));
  return result;
}
