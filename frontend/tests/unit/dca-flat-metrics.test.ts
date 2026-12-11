import { test } from "node:test";
import assert from "node:assert/strict";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { DcaReturnPoint } from "../../src/components/market-data/dca-return-point";
import { DcaTimeBreakdown } from "../../src/components/market-data/dca-time-breakdown";
import { DcaAnnualizedReturn } from "../../src/components/market-data/dca-annualized-return";

test("极值时点统一展示收益率、同日盈亏及日期，缺失不会变成零", () => {
  const markup = renderToStaticMarkup(createElement(DcaReturnPoint, { currency: "CNY",
    point: { return_pct: 7.52, profit: 1926.40, date: "2026-06-22", invested_amount: 25617 } }));
  for (const value of ["7.52%", "1,926.40", "2026-06-22", "CNY"]) assert.ok(markup.includes(value));
  const missing = renderToStaticMarkup(createElement(DcaReturnPoint, { currency: "CNY" }));
  assert.ok(missing.includes("日期 —"));
  assert.ok(!missing.includes("0.00"));
});

test("盈亏时间组件兼容旧结果缺失字段，保留真实零值", () => {
  const markup = renderToStaticMarkup(createElement(DcaTimeBreakdown, { metrics: { profit_days: 0, profit_time_pct: 0 } }));
  assert.ok(markup.includes("0.00%"));
  assert.ok(markup.includes("— 天"));
  assert.ok(!markup.includes("NaN"));
  const xirr = renderToStaticMarkup(createElement(DcaAnnualizedReturn, { value: null, reason: "没有现金流变号" }));
  assert.ok(xirr.includes("—"));
  assert.ok(!xirr.includes("0.00%"));
});
