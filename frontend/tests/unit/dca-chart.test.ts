import assert from "node:assert/strict";
import test from "node:test";
import type { DcaTransaction } from "../../src/lib/api-types/dca";
// @ts-expect-error Node 原生类型擦除需要显式扩展名。
import { buildDcaReturnPlot, indexDcaChartData } from "../../src/lib/dca-chart.ts";

const bars = [
  { bar_time: "2026-10-20 00:00:00", close: 20, adj_close: 18 },
  { bar_time: "2026-10-21 00:00:00", close: 21, adj_close: 19 },
];
const filled = { sequence: 1, trade_date: "2026-10-20", status: "filled", units: 200, price: 40, execution_price: 40.4 } as DcaTransaction;

test("买入与跳过计划都匹配对应日 K，零股成交和缺失日期不伪造成交易", () => {
  const skipped = { ...filled, status: "skipped" as const, units: 0, execution_price: null };
  const result = indexDcaChartData(bars, [filled, skipped, { ...filled, units: 0 },
    { ...filled, trade_date: "2026-10-19" }, { ...filled, execution_price: null }], []);
  assert.equal(result.trades.length, 2);
  assert.equal(result.trades[0].dataIndex, 0);
  assert.equal(result.trades[0].row, filled);
  assert.equal(result.trades[1].row, skipped);
  assert.equal(result.trades[1].anchorPrice, 18);
  assert.equal(indexDcaChartData(bars, [{ ...skipped, trade_date: "2026-10-19" }], []).trades.length, 0);
});

test("拆股还原价与复权 K 线不同，点位按当日收盘价比例换算并保留真实交易价", () => {
  const [buy] = indexDcaChartData(bars, [filled], []).trades;
  assert.ok(Math.abs(buy.anchorPrice - 18.18) < 1e-10);
  assert.equal(buy.row.execution_price, 40.4);
  assert.equal(indexDcaChartData(bars, [{ ...filled, price: 0 }], []).trades.length, 0);
});

test("收益使用接口金额和 K 线精确时间，不对缺失日期外推、不把负收益变成零", () => {
  const { profits } = indexDcaChartData(bars, [], [
    { date: "2026-10-19", profit: 1000, return_pct: 10 }, { date: "2026-10-20", profit: -250, return_pct: -2.5 }, { date: "2026-10-21", profit: 0, return_pct: 0 },
  ]);
  assert.equal(profits.size, 2);
  assert.deepEqual(profits.get(Date.parse("2026-10-20T00:00:00")), { date: "2026-10-20", profit: -250, returnPct: -2.5 });
  assert.equal(profits.get(Date.parse("2026-10-21T00:00:00"))?.profit, 0);
  assert.equal(profits.get(Date.parse("2026-10-21T00:00:00"))?.returnPct, 0);
});

test("收益率为空或非法时保留金额，收益率不补零", () => {
  const { profits } = indexDcaChartData(bars, [], [
    { date: "2026-10-20", profit: 0, return_pct: null }, { date: "2026-10-21", profit: 100, return_pct: NaN },
  ]);
  assert.equal(profits.size, 2);
  for (const point of profits.values()) assert.equal(point.returnPct, null);
});

test("收益率独立缩放且保留负值、零值与缺失断点", () => {
  const plot = buildDcaReturnPlot([{ x: 10, value: -5 }, { x: 20, value: 0 }, { x: 30, value: null }, { x: 40, value: 10 }], 160)!;
  assert.equal(plot.points.length, 3);
  assert.equal(plot.path.match(/M/g)?.length, 2);
  assert.equal(plot.path.match(/L/g)?.length, 1);
  assert.ok(plot.points[0].y > plot.points[1].y && plot.points[1].y > plot.points[2].y);
  assert.ok(plot.ticks[0].value >= 10 && plot.ticks.at(-1)!.value <= -5);
  assert.ok(plot.points.every((p) => p.y >= 160 * .42 && p.y <= 160 * .9));
});

test("全零、单点和无收益率数据不会生成非法坐标或误导曲线", () => {
  const plot = buildDcaReturnPlot([{ x: 10, value: 0 }], 144)!;
  assert.equal(plot.points.length, 1);
  assert.ok(Number.isFinite(plot.points[0].y));
  assert.equal(plot.ticks[1].value, 0);
  assert.equal(buildDcaReturnPlot([{ x: 10, value: null }, { x: 20, value: Infinity }], 144), null);
  assert.equal(buildDcaReturnPlot([{ x: 10, value: 10 }], 0), null);
});
