import assert from "node:assert/strict";
import test from "node:test";
import type { MarketDataPriceBar } from "../../src/lib/api-types/market-data";
// @ts-expect-error Node 原生类型擦除需要显式扩展名。
import { indexKlineBars, indexKlineLines, indexKlineTooltip, lookupKlineTooltipMetrics, visibleKlinePoints } from "../../src/lib/kline-chart-index.ts";
// @ts-expect-error Node 原生类型擦除需要显式扩展名。
import { toTimestamp, type BackendDisplayLine, type ChartSignalEvent } from "../../src/lib/kline-chart-model.ts";

const bars = [
  { bar_time: "2026-01-01 00:00:00", open: 10, high: 12, low: 8, close: 10, adj_close: 5, volume: 300 },
  { bar_time: "2026-01-02 00:00:00", open: 5, high: 6, low: 4, close: 5, adj_close: 5, volume: 200 },
] as MarketDataPriceBar[];
const timestamp = toTimestamp(bars[0].bar_time);
const line: BackendDisplayLine = { id: "ema", label: "EMA", color: "#2563eb", points: [
  { barTime: bars[0].bar_time, timestamp, value: 5 },
  { barTime: "outside", timestamp: 0, value: 100 },
  { barTime: bars[1].bar_time, timestamp: toTimestamp(bars[1].bar_time), value: 6 },
] };

test("行情索引保持复权 OHLC、成交量和同一时间戳的原有首末查找语义", () => {
  const index = indexKlineBars([...bars, { ...bars[0], close: 20, adj_close: 10 }]);
  assert.deepEqual(index.dataList[0], { timestamp, open: 5, high: 6, low: 4, close: 5, volume: 300 });
  assert.equal(index.firstDataIndexByTimestamp.get(timestamp), 0);
  assert.equal(index.dataIndexByTimestamp.get(timestamp), 2);
  assert.equal(index.dataList[2].close, 10);
});

test("曲线索引只保留存在于行情的点，不改变值、颜色和顺序", () => {
  const indexed = indexKlineLines([line], indexKlineBars(bars));
  assert.equal(indexed[0].color, line.color);
  assert.deepEqual(indexed[0].coordinates, [
    { dataIndex: 0, timestamp, value: 5 },
    { dataIndex: 1, timestamp: toTimestamp(bars[1].bar_time), value: 6 },
  ]);
});

test("视口保留相邻两端点，跨空洞的折线以及首尾边界不被截断", () => {
  const points = [0, 10, 20, 30].map(dataIndex => ({ dataIndex, timestamp: dataIndex, value: dataIndex }));
  assert.deepEqual(visibleKlinePoints(points, 11, 19), points.slice(1, 3));
  assert.deepEqual(visibleKlinePoints(points, 0, 10), points.slice(0, 2));
  assert.deepEqual(visibleKlinePoints(points, 21, 100), points.slice(2));
  assert.deepEqual(visibleKlinePoints([], 0, 10), []);
});

test("十字光标保留同日首个指标值和事件顺序，空日期不外推", () => {
  const duplicate: BackendDisplayLine = { ...line, points: [line.points[0], { ...line.points[0], value: 99 }] };
  const events = [
    { bar_time: bars[0].bar_time, signal_key: "ema_cross_20_100", label: "买入" },
    { bar_time: bars[0].bar_time, signal_key: "unknown", label: "卖出" },
  ] as ChartSignalEvent[];
  const source = indexKlineTooltip([duplicate], [{ key: "sub", label: "副图", layerKind: "sub", lines: [line] }], events);
  assert.deepEqual(lookupKlineTooltipMetrics(source, timestamp), [
    { label: "EMA", value: "5.0000", color: "#2563eb" },
    { label: "EMA", value: "5.0000", color: "#2563eb" },
  ]);
  assert.deepEqual(source.signals.get(timestamp), ["E 买入", "信 卖出"]);
  assert.deepEqual(lookupKlineTooltipMetrics(source, -1), []);
});

test("二十万点的视口查询只进行对数次索引读取，并复用原始点对象", () => {
  let reads = 0;
  const points = Array.from({ length: 200000 }, (_, index) => ({
    get dataIndex() { reads++; return index; }, timestamp: index, value: index,
  }));
  const selected = visibleKlinePoints(points, 100000, 100020);
  assert.equal(selected.length, 22);
  assert.equal(selected[0], points[99999]);
  assert.ok(reads <= 40, `查询读取了 ${reads} 次索引，不应线性扫描全历史`);
});
