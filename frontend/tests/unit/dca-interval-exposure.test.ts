import assert from "node:assert/strict";
import test from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import type { DcaComparisonResponse } from "../../src/lib/api-types/dca";
import { DcaIntervalExposure } from "../../src/components/market-data/dca-interval-exposure";
import { DcaTimeBreakdown } from "../../src/components/market-data/dca-time-breakdown";

function response(days: number): DcaComparisonResponse {
  const start = "2015-03-09";
  const end = new Date(Date.parse(start) + (days - 1) * 86400000).toISOString().slice(0, 10);
  return { data_start_date: start, valuation_date: end, reference_symbol: "510300.SS",
    strategies: ["fixed", "alipay", "alipay_change", "danjuan"].map(strategy => ({ strategy, status: "ok", reason: null,
      account_metrics: { observed_days: days, profit_days: days - 1, flat_days: 1, loss_days: 0,
        profit_time_pct: (days - 1) / days * 100, flat_time_pct: 100 / days, loss_time_pct: 0,
        longest_profit_days: days - 1, longest_loss_days: 0 } })) } as DcaComparisonResponse;
}

for (const days of [1, 47, 183, 365, 731, 1096, 1827, 3653]) {
  test(`任意区间 ${days} 天直接展示四算法实际天数，不套用固定年限或窗口均值`, () => {
    const data = response(days);
    const html = renderToStaticMarkup(createElement(DcaIntervalExposure, { data, selectedStrategy: "fixed", onSelect: () => {} }));
    assert.match(html, /区间盈亏时间/);
    assert.ok(html.includes(`${data.data_start_date} ～ ${data.valuation_date}`));
    assert.equal((html.match(/role="img"/g) ?? []).length, 4);
    assert.equal((html.match(/aria-pressed="true"/g) ?? []).length, 1);
    assert.equal((html.match(/aria-pressed="false"/g) ?? []).length, 3);
    assert.ok(html.includes(`观察 ${days.toLocaleString()} 天`));
    assert.ok(html.includes(`最长连续盈利 ${(days - 1).toLocaleString()} 天`));
    assert.doesNotMatch(html, /平均|NaN|undefined/);
    const compact = renderToStaticMarkup(createElement(DcaTimeBreakdown, { metrics: data.strategies[0].account_metrics!, compact: true }));
    assert.match(compact, /is-compact/);
    assert.ok(compact.includes(`${(days - 1).toLocaleString("zh-CN")} 天`));
  });
}

test("区间内无注资或预热数据不足时显示原因，不展示虚假的盈亏零占比", () => {
  const data = response(10);
  data.strategies[0] = { ...data.strategies[0], status: "empty", reason: "区间内没有新增投入" };
  data.strategies[1] = { ...data.strategies[1], status: "unavailable", reason: "均线预热数据不足", account_metrics: null };
  const html = renderToStaticMarkup(createElement(DcaIntervalExposure, { data, selectedStrategy: "fixed", onSelect: () => {} }));
  assert.match(html, /区间内没有新增投入/);
  assert.match(html, /均线预热数据不足/);
  assert.equal((html.match(/role="img"/g) ?? []).length, 2);
});
