import type { KLineData } from "klinecharts";
import type { MarketDataPriceBar } from "./api-types/market-data";
import { adjustedPriceBar } from "./research-prices";
import { SIGNAL_META, toTimestamp, formatMetricValue, type BackendDisplayLine, type BackendIndicatorLayer,
  type ChartSignalEvent, type HoverTooltipMetric } from "./kline-chart-model";

/** 数据源变化时建立索引；缩放、平移和十字光标复用同一份复权行情。 */
export function indexKlineBars(bars: readonly MarketDataPriceBar[]) {
  const dataList: KLineData[] = [];
  const dataIndexByTimestamp = new Map<number, number>();
  const firstDataIndexByTimestamp = new Map<number, number>();
  bars.forEach((raw, dataIndex) => {
    const bar = adjustedPriceBar(raw);
    const timestamp = toTimestamp(bar.bar_time);
    dataList.push({ timestamp, open: bar.open, high: bar.high, low: bar.low, close: bar.close, volume: bar.volume });
    dataIndexByTimestamp.set(timestamp, dataIndex);
    if (!firstDataIndexByTimestamp.has(timestamp)) firstDataIndexByTimestamp.set(timestamp, dataIndex);
  });
  return { dataList, dataIndexByTimestamp, firstDataIndexByTimestamp };
}

export type KlineBarIndex = ReturnType<typeof indexKlineBars>;
export type IndexedKlinePoint = { dataIndex: number; timestamp: number; value: number };
export type IndexedKlineLine = BackendDisplayLine & { coordinates: IndexedKlinePoint[] };

export function indexKlineLines(lines: readonly BackendDisplayLine[], bars: KlineBarIndex): IndexedKlineLine[] {
  return lines.map(line => ({ ...line, coordinates: line.points.flatMap(point => {
    const dataIndex = bars.dataIndexByTimestamp.get(point.timestamp);
    return dataIndex == null ? [] : [{ dataIndex, timestamp: point.timestamp, value: point.value }];
  }) }));
}

/** API 保证日线/指标时间升序；保留视口两侧各一个点，使跨边界折线与完整路径一致。 */
export function visibleKlinePoints(points: readonly IndexedKlinePoint[], from: number, to: number): IndexedKlinePoint[] {
  const lowerBound = (target: number) => {
    let left = 0, right = points.length;
    while (left < right) {
      const middle = (left + right) >>> 1;
      if (points[middle].dataIndex < target) left = middle + 1;
      else right = middle;
    }
    return left;
  };
  return points.slice(Math.max(0, lowerBound(from) - 1), Math.min(points.length, lowerBound(to) + 1));
}

/** 查找保留原先 find 的首个同日点语义，及指标、事件的原始展示顺序。 */
export function indexKlineTooltip(lines: readonly BackendDisplayLine[], layers: readonly BackendIndicatorLayer[], events: readonly ChartSignalEvent[]) {
  const metrics = [];
  const signals = new Map<number, string[]>();
  for (const line of [...lines, ...layers.flatMap(layer => layer.lines)]) {
    const values = new Map<number, number>();
    for (const point of line.points) {
      if (!values.has(point.timestamp)) values.set(point.timestamp, point.value);
    }
    metrics.push({ label: line.label, color: line.color, values });
  }
  for (const event of events) {
    const timestamp = toTimestamp(event.bar_time);
    const group = signals.get(timestamp) ?? [];
    group.push(`${SIGNAL_META[event.signal_key]?.shortLabel ?? "信"} ${event.label}`);
    signals.set(timestamp, group);
  }
  return { metrics, signals };
}

/** 只格式化光标所在日，避免为全历史每个指标点常驻保存显示字符串。 */
export function lookupKlineTooltipMetrics(source: ReturnType<typeof indexKlineTooltip>, timestamp: number): HoverTooltipMetric[] {
  return source.metrics.flatMap(line => {
    const value = line.values.get(timestamp);
    return value === undefined ? [] : [{ label: line.label, value: formatMetricValue(value), color: line.color }];
  });
}
