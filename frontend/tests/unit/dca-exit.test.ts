import assert from "node:assert/strict";
import test from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import type { DcaEquityPoint, DcaExitQuote, DcaExitAnalysis } from "../../src/lib/api-types/dca";
import { buildExitChart, exitQuotes, firstExitAtTarget } from "../../src/lib/dca-exit";
import { DcaExitSummary } from "../../src/components/market-data/dca-exit-summary";
import { buildEchartsThemeOption } from "../../src/lib/chart-theme";
import { STUDIO_THEMES } from "../../src/lib/theme";

const quotes: DcaExitQuote[] = [-10, 0, 2, 6, -4, 3, -8].map((rate, index) => ({ date: `2026-01-${String(index + 5).padStart(2, "0")}`,
  invested_amount: 1000, estimated_exit_value: 1000 + rate * 10, estimated_sell_fee: 5, estimated_slippage_cost: 1,
  net_profit: rate * 10, net_return_pct: rate, gross_profit: rate * 10 + 6 }));

test("目标查询使用首次达标，零目标要求严格盈利，不以事后峰值代替首次机会", () => {
  assert.equal(firstExitAtTarget(quotes, 0)?.date, "2026-01-07");
  assert.equal(firstExitAtTarget(quotes, 5)?.date, "2026-01-08");
  assert.equal(firstExitAtTarget(quotes, 6)?.date, "2026-01-08");
  for (const target of [7, 100, NaN, Infinity, -1]) assert.equal(firstExitAtTarget(quotes, target), null);
  assert.equal(firstExitAtTarget([], 0), null);
});

test("退出曲线保留熊市反弹、再次亏损与买卖成本差异，空账户不生成虚假点", () => {
  const points = [{ date: "2026-01-01", exit_estimate: null }, ...quotes.map(quote => ({ date: quote.date, exit_estimate: quote }))] as DcaEquityPoint[];
  assert.deepEqual(exitQuotes(points), quotes);
  const option = buildExitChart(quotes, 5);
  assert.deepEqual(option.series[1].data, [-10, 0, 2, 6, -4, 3, -8]);
  assert.equal(option.series[0].data[0], -9.4);
  assert.equal(option.series[1].markLine!.data.length, 2);
  for (const theme of Object.values(STUDIO_THEMES)) assert.equal(JSON.stringify(buildEchartsThemeOption(option, theme)).includes("var(--"), false);
  assert.deepEqual(buildExitChart([], 0).series[0].data, []);
});

test("概览明确中途有机会但到期又亏损，并标记最高收益为事后信息", () => {
  const analysis: DcaExitAnalysis = { first_profitable_exit: quotes[2], first_rebound_exit: quotes[2], best_exit: quotes[3], latest_exit: quotes[6],
    profitable_window_count: 2, rebound_window_count: 2, profitable_exit_days: 3, longest_profitable_window_days: 2, ended_in_loss_after_profit: true };
  const html = renderToStaticMarkup(createElement(DcaExitSummary, { analysis, currency: "CNY" }));
  assert.match(html, /曾有 2 段盈利退出窗口/);
  assert.match(html, /2026-01-07/);
  assert.match(html, /区间最高退出收益率（事后）/);
  assert.match(html, /中途曾有盈利退出窗口，但最近估值日退出估算已转亏/);
  const empty = renderToStaticMarkup(createElement(DcaExitSummary, { analysis: { ...analysis, first_profitable_exit: null,
    first_rebound_exit: null, best_exit: null, latest_exit: null, profitable_window_count: 0, rebound_window_count: 0, ended_in_loss_after_profit: false }, currency: "CNY" }));
  assert.match(empty, /未出现盈利退出窗口/);
  assert.doesNotMatch(empty, /NaN|undefined/);
});
