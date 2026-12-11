import type { Chart } from "klinecharts";
import { resolveKlineCandleBodyWidth } from "./kline-geometry";

export const KLINE_TIME_RANGE_OPTIONS = [
  { key: "6", label: "最近半年" },
  { key: "12", label: "一年" },
  { key: "24", label: "两年" },
  { key: "36", label: "三年" },
  { key: "60", label: "五年" },
  { key: "120", label: "十年" },
];

/** 按最新行情日期回溯自然月，月末与闰日截到目标月份最后一天。 */
export function resolveKlineTimeRange(
  bars: readonly { bar_time: string }[],
  months: number,
): { from: number; to: number } | null {
  if (!bars.length || !Number.isInteger(months) || months <= 0) return null;
  const end = new Date(`${bars[bars.length - 1].bar_time.slice(0, 10)}T00:00:00Z`);
  if (!Number.isFinite(end.getTime())) return null;
  const start = new Date(end);
  start.setUTCDate(1);
  start.setUTCMonth(start.getUTCMonth() - months);
  const lastDay = new Date(Date.UTC(start.getUTCFullYear(), start.getUTCMonth() + 1, 0)).getUTCDate();
  start.setUTCDate(Math.min(end.getUTCDate(), lastDay));
  const startDate = start.toISOString().slice(0, 10);
  const from = bars.findIndex((bar) => bar.bar_time.slice(0, 10) >= startDate);
  return { from: Math.max(0, from), to: bars.length };
}

/**
 * KLineCharts 9.8 的公开 setter 把间距限制在 1px 以上，无法在普通屏幕容纳十年日线。
 * 在时间轴这一处统一实体宽度并扩展小数间距，保留原始行情和坐标。
 */
export function configureKlineBarSpace(chart: Chart): void {
  const internal = chart as Chart & {
    getChartStore(): {
      getTimeScaleStore(): {
        _barSpace: number;
        _gapBarSpace: number;
        _calcGapBarSpace(): number;
        setBarSpace(space: number, before?: () => void): void;
        adjustVisibleRange(): void;
      };
      getTooltipStore(): { recalculateCrosshair(force: boolean): void };
    };
    adjustPaneViewport(height: boolean, width: boolean, update: boolean, yAxis: boolean, force: boolean): void;
  };
  const store = internal.getChartStore();
  const timeScale = store.getTimeScaleStore();
  timeScale._calcGapBarSpace = () => resolveKlineCandleBodyWidth(timeScale._barSpace);
  timeScale._gapBarSpace = timeScale._calcGapBarSpace();
  const setBarSpace = timeScale.setBarSpace.bind(timeScale);
  timeScale.setBarSpace = (space, before) => {
    if (space >= 1) return setBarSpace(space, before);
    if (!Number.isFinite(space) || space <= 0 || space === timeScale._barSpace) return;
    timeScale._barSpace = space;
    timeScale._gapBarSpace = 1;
    before?.();
    timeScale.adjustVisibleRange();
    store.getTooltipStore().recalculateCrosshair(true);
    internal.adjustPaneViewport(false, true, true, true, false);
  };
}
