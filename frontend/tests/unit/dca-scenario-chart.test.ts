import assert from "node:assert/strict";
import test from "node:test";
import { joinScenarioBars, scenarioChartDetails, scenarioPriceConnection } from "../../src/lib/dca-scenario-chart";
import type { ScenarioDetails } from "../../src/lib/dca-scenarios";
import type { MarketDataPriceBar } from "../../src/lib/api-types/market-data";

const bar = (date: string, close = 100, adjusted = close): MarketDataPriceBar => ({ symbol: "1810.HK", interval: "1d",
  bar_time: `${date} 00:00:00`, open: close, high: close, low: close, close, adj_close: adjusted, volume: 1000, source: "yahoo" });
function fixture(): ScenarioDetails {
  return { context: { symbol: "1810.HK", valuation_date: "2026-10-21", price: 100 },
    price_bars: [{ ...bar("2026-10-22", 110), open: 100, low: 100 }, { ...bar("2026-10-23", 120), open: 110, low: 110 }],
    details: { opening_position: { valuation_date: "2026-10-21", price: 100, units: 1000, market_value: 100000,
      cost: 120000, profit: -20000 }, equity_curve: [
      { date: "2026-10-22", profit: 10000, return_pct: 10000 / 100000 * 100, total_profit: -10000, total_return_pct: -10000 / 120000 * 100 },
      { date: "2026-10-23", profit: 20000, return_pct: 20000 / 100000 * 100, total_profit: 0, total_return_pct: 0 },
    ] } } as ScenarioDetails;
}
test("完整拼接未来日线并延续复权尺度，不修改历史数据或交易原价", () => {
  const history = [bar("2026-10-20"), bar("2026-10-21", 100, 80), bar("2026-10-22", 999)];
  const detail = fixture();
  const original = structuredClone({ history, detail });
  const joined = joinScenarioBars(history, detail);
  assert.equal(joined.length, 4);
  assert.equal(joined.at(-1)?.bar_time, "2026-10-23 00:00:00");
  assert.equal(joined.at(-1)?.close, 120);
  assert.equal(joined.at(-1)?.adj_close, 96);
  assert.deepEqual(scenarioPriceConnection(joined, "2026-10-21"), {
    index: 2, close: 80, open: 80, nextDate: "2026-10-22", connected: true,
  });
  assert.deepEqual({ history, detail }, original);
  assert.equal(joinScenarioBars(history, null), history);
});

test("历史跳空保持原价，模拟从最新收盘衔接；首日收盘变化不是开盘断点", () => {
  const detail = fixture();
  detail.context = { ...detail.context, price: 45.88, valuation_date: "2026-10-23" };
  detail.price_bars = [{ ...bar("2026-10-26", 44.95), open: 45.88, high: 45.88 }];
  const history = [bar("2026-10-19", 30.04), bar("2026-10-20", 45.57), bar("2026-10-23", 45.88)];
  const joined = joinScenarioBars(history, detail);
  assert.deepEqual(joined.slice(0, 3), history);
  assert.deepEqual(scenarioPriceConnection(joined, "2026-10-23"), {
    index: 3, close: 45.88, open: 45.88, nextDate: "2026-10-26", connected: true,
  });
  assert.equal(joined.at(-1)?.close, 44.95);
  assert.equal(scenarioPriceConnection([...history, { ...detail.price_bars[0], open: 30.04 }], "2026-10-23")?.connected, false);
  assert.equal(scenarioPriceConnection(history, "2026-10-23"), null);
  assert.equal(scenarioPriceConnection(detail.price_bars, "2026-10-23"), null);
});
test("可视历史不含估值日时补估值锚点，未来收益从零起算，累计包含旧仓亏损", () => {
  const detail = fixture();
  const joined = joinScenarioBars([bar("2026-10-20")], detail);
  assert.equal(joined[1].source, "dca-valuation");
  assert.equal(joined[1].close, 100);
  const future = scenarioChartDetails(detail, "future")!;
  const total = scenarioChartDetails(detail, "total")!;
  assert.equal(future.equity_curve.length, 3);
  assert.equal(future.equity_curve[0].profit, 0);
  assert.equal(future.equity_curve[0].return_pct, 0);
  assert.equal(total.equity_curve[0].profit, -20000);
  assert.equal(total.equity_curve[0].return_pct, -20000 / 120000 * 100);
  assert.equal(future.equity_curve[1].profit, 10000);
  assert.equal(total.equity_curve[1].profit, -10000);
  assert.equal(total.equity_curve.at(-1)?.return_pct, 0);
  assert.equal(detail.details.equity_curve[0].profit, 10000);
});
