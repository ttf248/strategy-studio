import assert from "node:assert/strict";
import test from "node:test";
import type { AxisCreateTicksParams } from "klinecharts";
// @ts-expect-error Node 原生类型擦除需要显式扩展名。
import { createKlinePriceTicks, formatKlineMagnitude, formatKlinePrice, resolveKlinePricePrecision } from "../../src/lib/kline-axis.ts";

const prices = (...values: number[]) => values.map(value => ({ open: value, high: value, low: value, close: value }));

test("报价精度过滤行情浮点尾差，保留三位报价和低价证券的小数", () => {
  assert.equal(resolveKlinePricePrecision(prices(45.88, 24.049999237060547, 26.440000534057617, 71.58999633789062, 64.41000366210938)), 2);
  assert.equal(resolveKlinePricePrecision(prices(3.456, 3.4570000171661377)), 3);
  assert.equal(resolveKlinePricePrecision(prices(.012345)), 6);
  assert.equal(resolveKlinePricePrecision(prices(.00001234)), 8);
  assert.equal(resolveKlinePricePrecision(prices(NaN, Infinity)), 2);
  assert.equal(resolveKlinePricePrecision([]), 2);
});

test("历史零星细报价不撑宽价格轴，最新报价和常见三位报价仍保留所需精度", () => {
  const standard = prices(...Array.from({ length: 100 }, () => 45.88));
  assert.equal(resolveKlinePricePrecision([...prices(23.725), ...standard]), 2);
  assert.equal(resolveKlinePricePrecision([...standard, ...prices(23.725)]), 3);
  assert.equal(resolveKlinePricePrecision([...prices(...Array.from({ length: 20 }, () => 3.456)), ...standard]), 3);
  assert.equal(resolveKlinePricePrecision([{ open: 45.875, high: 45.945, low: 45.777, close: 45.88 }]), 2);
});

test("价格采用固定精度和千分位，大额价格不缩写，非法值和负零有明确显示", () => {
  assert.equal(formatKlinePrice(1234567.8, 2), "1,234,567.80");
  assert.equal(formatKlinePrice(3.45, 3), "3.450");
  assert.equal(formatKlinePrice(.00001234, 8), "0.00001234");
  assert.equal(formatKlinePrice(-.0001, 2), "0.00");
  for (const value of [undefined, null, NaN, Infinity]) assert.equal(formatKlinePrice(value, 2), "—");
});

test("成交量和收益金额的缩写覆盖单位边界、负值及四舍五入进位", () => {
  for (const [value, expected] of [
    [0, "0"], [999, "999"], [1000, "1K"], [12340, "12.34K"],
    [1000000, "1M"], [1000000000, "1B"], [1000000000000, "1T"],
    [-1500000, "-1.5M"], [999999, "1M"], [-999999999, "-1B"], [.00001234, "0.00001234"],
  ] as const) assert.equal(formatKlineMagnitude(value), expected);
  assert.equal(formatKlineMagnitude("1000000"), "1M");
  assert.equal(formatKlineMagnitude(""), "—");
  assert.equal(formatKlineMagnitude(NaN), "—");
});

const axis: AxisCreateTicksParams = {
  range: { from: 0, to: 100, range: 100, realFrom: 0, realTo: 100, realRange: 100 },
  bounding: { left: 0, top: 0, right: 80, bottom: 400, width: 80, height: 400 },
  defaultTicks: Array.from({ length: 9 }, (_, index) => ({ coord: 20 + index * 40, value: 95 - index * 10, text: "原始标签" })),
};

test("价格刻度保留坐标和值，疏化文字并避让最新价标签", () => {
  const ticks = createKlinePriceTicks(axis, 2, 55);
  assert.ok(ticks.length > 0);
  for (const [index, tick] of ticks.entries()) {
    assert.equal(tick.text, `${tick.value}.00`);
    assert.ok(axis.defaultTicks.some(item => item.coord === tick.coord && item.value === tick.value));
    assert.ok(Math.abs(tick.coord - 180) >= 20);
    if (index) assert.ok(tick.coord - ticks[index - 1].coord >= 48);
  }
});

test("最新价在屏外时按实际标签的边缘位置避让，无行情时仍保留刻度", () => {
  assert.ok(createKlinePriceTicks(axis, 2, 200).every(tick => Math.abs(tick.coord - 20) >= 20));
  assert.ok(createKlinePriceTicks(axis, 2, -200).every(tick => Math.abs(tick.coord - 392) >= 20));
  assert.ok(createKlinePriceTicks(axis, 2, undefined).some(tick => tick.coord === 20));
  assert.deepEqual(createKlinePriceTicks({ ...axis, defaultTicks: [] }, 2, 50), []);
});
