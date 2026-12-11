import assert from "node:assert/strict";
import test from "node:test";
import type { DcaDetailsResponse, DcaEquityPoint, DcaExitQuote } from "../../src/lib/api-types/dca";
import { exitBreakEvenPrice, exitOverlayGeometry, exitReturnGeometry, indexExitOverlay, type ExitProjectedPoint } from "../../src/lib/dca-exit-overlay";

const config = { fee_rate_bps: 0, minimum_fee: 0, slippage_bps: 0 };
const account = { units: 100, cash_balance: 0, invested_amount: 1000 };
const quote = { date: "2026-10-20", net_profit: 20 } as DcaExitQuote;

test("主图回本价同时覆盖最低与比例佣金，扣除现金并计入卖出滑点", () => {
  assert.equal(exitBreakEvenPrice(account, config), 10);
  assert.equal(exitBreakEvenPrice({ ...account, cash_balance: 100 }, config), 9);
  assert.equal(exitBreakEvenPrice({ ...account, cash_balance: 1100 }, config), 0);
  assert.ok(Math.abs(exitBreakEvenPrice(account, { fee_rate_bps: 10, minimum_fee: 5, slippage_bps: 10 })! - 1005 / (100 * .999)) < 1e-10);
  assert.ok(Math.abs(exitBreakEvenPrice(account, { fee_rate_bps: 100, minimum_fee: 5, slippage_bps: 0 })! - 1000 / .99 / 100) < 1e-10);
  assert.equal(exitBreakEvenPrice({ ...account, units: 0 }, config), null);
  assert.equal(exitBreakEvenPrice({ ...account, invested_amount: 0 }, config), null);
});

test("成本线与当日还原股价同比例换算至复权 K 线，不伪造缺失或休市的交易点", () => {
  const bars = [{ bar_time: "2026-10-20 00:00:00", close: 20, adj_close: 18 }, { bar_time: "2026-10-21 00:00:00", close: 21, adj_close: 19 }];
  const point = { ...account, price: 40, invested_amount: 4000, date: "2026-10-20", exit_estimate: quote } as DcaEquityPoint;
  const data = { parameters: config, equity_curve: [point, { ...point, date: "2026-10-21", exit_estimate: null }, { ...point, date: "2026-10-22" }],
    account_history: { exit_windows: [{ start_date: "2026-10-20", end_date: "2026-10-25" }] } } as DcaDetailsResponse;
  const result = indexExitOverlay(bars, data);
  assert.equal(result.length, 1);
  assert.equal(result[0].breakEven, 18);
  assert.equal(result[0].dataIndex, 0);
  assert.equal(result[0].state, "profit");
  assert.equal(result[0].window?.end_date, "2026-10-25");
  data.equity_curve[0].exit_estimate = { ...quote, net_profit: 0 };
  assert.equal(indexExitOverlay(bars, data)[0].state, "flat");
  data.equity_curve[0].exit_estimate = { ...quote, net_profit: -20 };
  assert.equal(indexExitOverlay(bars, data)[0].state, "loss");
});

test("时间带按实际连续 K 线分组、裁剪左右边界；回本线遇缺口或无持仓断开", () => {
  const point = { date: "2026-10-20", quote, close: 10, breakEven: 10, closeY: 30, state: "profit", window: null } as const;
  const points: ExitProjectedPoint[] = [
    { ...point, dataIndex: 0, x: -1, y: 20 }, { ...point, dataIndex: 1, x: 5, y: 15 },
    { ...point, dataIndex: 2, x: 11, y: null, state: "loss" }, { ...point, dataIndex: 3, x: 17, y: 10 },
    { ...point, dataIndex: 5, x: 29, y: 12 },
  ];
  const geometry = exitOverlayGeometry(points, 30, 3);
  assert.equal(geometry.runs[0].left, 0);
  assert.equal(geometry.runs.at(-1)!.right, 30);
  assert.equal(geometry.runs.length, 4);
  assert.equal(geometry.path.match(/M/g)?.length, 3);
  assert.equal(geometry.path.match(/L/g)?.length, 1);
  assert.doesNotMatch(geometry.path, /NaN|Infinity/);
});

function returnPoints(rates: number[]): ExitProjectedPoint[] {
  return rates.map((rate, index) => ({ dataIndex: index, date: `2026-10-${20 + index}`, x: index * 10,
    y: 10, closeY: 10, close: 10, breakEven: 10, state: rate > 0 ? "profit" : "loss", window: null,
    quote: { ...quote, net_return_pct: rate } }));
}

test("净退出收益率曲线按真实百分比绘制波动，正负共用零线且极值只统计可视点", () => {
  const points = returnPoints([50, -5, 2, 8, -2, 100]);
  points[0].x = -10; points[5].x = 101;
  const plot = exitReturnGeometry(points, 100, 100)!;
  assert.equal(plot.peak.quote.net_return_pct, 8);
  assert.equal(plot.trough.quote.net_return_pct, -5);
  assert.ok(plot.y(8) < plot.y(2));
  assert.ok(plot.y(2) < plot.zeroY);
  assert.ok(plot.y(-5) > plot.y(-2));
  assert.ok(plot.y(-2) > plot.zeroY);
  assert.equal(plot.line.match(/M/g)?.length, 1);
  assert.equal(plot.area.match(/Z/g)?.length, 1);
  assert.doesNotMatch(plot.line + plot.area, /NaN|Infinity/);
});

test("缺失收益率与不连续行情断开曲线，零收益及单点仍有有效尺度", () => {
  const points = returnPoints([1, NaN, 3, 4]);
  points[3].dataIndex = 6;
  const plot = exitReturnGeometry(points, 100, 100)!;
  assert.equal(plot.line.match(/M/g)?.length, 3);
  assert.equal(plot.area.match(/Z/g)?.length, 3);
  assert.doesNotMatch(plot.line + plot.area, /NaN|Infinity/);
  for (const rates of [[0], [2, 4], [-2, -4]]) {
    const result = exitReturnGeometry(returnPoints(rates), 100, 100)!;
    assert.ok(result.zeroY >= 12 && result.zeroY <= 88);
    assert.ok(Number.isFinite(result.y(rates[0])));
  }
  assert.equal(exitReturnGeometry([], 100, 100), null);
  assert.equal(exitReturnGeometry(returnPoints([NaN]), 100, 100), null);
  assert.equal(exitReturnGeometry(returnPoints([1]), 0, 100), null);
});
