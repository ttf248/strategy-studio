"use client";

import dynamic from "next/dynamic";
import { useCallback, useEffect, useMemo, useRef } from "react";
import type { ECharts } from "echarts";
import type { EChartsReactProps } from "echarts-for-react";
import { useStudioTheme } from "@/hooks/use-studio-theme";
import { getActiveTheme } from "@/lib/theme-store";
import { buildEchartsThemeOption, preserveChartInteraction, type ChartInteraction } from "@/lib/chart-theme";

const ReactECharts = dynamic(() => import("echarts-for-react"), { ssr: false });

/** 数据变化保留原更新方式；主题变化在同一实例更新颜色并保留缩放和图例选择。 */
export function ThemedECharts({ option, onChartReady, ...props }: EChartsReactProps) {
  const theme = useStudioTheme();
  const chartRef = useRef<ECharts | null>(null);
  const optionRef = useRef(option);
  useEffect(() => { optionRef.current = option; }, [option]);
  const resolved = useMemo(() => buildEchartsThemeOption(option, getActiveTheme()), [option]);
  const ready = useCallback((chart: ECharts) => { chartRef.current = chart; onChartReady?.(chart); }, [onChartReady]);
  useEffect(() => {
    const chart = chartRef.current;
    if (!chart || chart.isDisposed()) return;
    const previous = chart.getOption() as ChartInteraction;
    const next = buildEchartsThemeOption(optionRef.current, theme);
    // 主题切换不向 dataZoom 回写初值，也不重置用户隐藏的曲线。
    chart.setOption(preserveChartInteraction(next, previous), { notMerge: false, lazyUpdate: false });
  }, [theme]);
  return <ReactECharts {...props} option={resolved} onChartReady={ready} />;
}
