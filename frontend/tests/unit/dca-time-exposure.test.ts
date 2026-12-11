import assert from "node:assert/strict";
import test from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { DcaTimeExposure } from "../../src/components/market-data/dca-time-exposure";
import { rollingFixture } from "../smoke/dca-rolling-fixtures";
import { DEFAULT_DCA_PARAMETERS } from "../../src/components/market-data/dca-settings-form";

test("五年盈亏时间展示四算法、比例条、平均天数及累计和连续时间的区别", () => {
  const rows = rollingFixture(DEFAULT_DCA_PARAMETERS).duration_rows[0].strategies;
  for (const row of rows) {
    row.months = 60;
    row.time_exposure.observed_days.mean = 1825;
    row.time_exposure.profit_days.mean = 1095;
    row.time_exposure.flat_days.mean = 182.5;
    row.time_exposure.loss_days.mean = 547.5;
  }
  const html = renderToStaticMarkup(createElement(DcaTimeExposure, { rows, months: 60, selectedStrategy: "fixed", onSelect: () => {} }));
  assert.match(html, /持有5年 · 盈亏时间/);
  assert.equal((html.match(/role="img"/g) ?? []).length, 4);
  assert.match(html, /盈利时间 60.00%，持平时间 10.00%，亏损时间 30.00%/);
  assert.match(html, /平均 1,095.00 天/);
  assert.match(html, /平均 547.50 天/);
  assert.match(html, /累计亏损天数 P50 \/ P90/);
  assert.match(html, /最长连续亏损天数 P50 \/ P90/);
  assert.match(html, /各有效起点的平均值/);
  assert.doesNotMatch(html, /NaN|undefined/);
});

test("没有有效窗口时明确显示不可统计，不用零占比冒充结果", () => {
  const rows = rollingFixture(DEFAULT_DCA_PARAMETERS).duration_rows[0].strategies;
  for (const row of rows) {
    row.sample_count = 0;
    for (const metric of Object.values(row.time_exposure)) {
      metric.mean = metric.p50 = metric.p90 = metric.maximum = null;
    }
  }
  for (const data of [rows, []]) {
    const html = renderToStaticMarkup(createElement(DcaTimeExposure, { rows: data, months: 60, selectedStrategy: "fixed", onSelect: () => {} }));
    assert.equal((html.match(/暂无有效窗口，无法统计盈亏时间/g) ?? []).length, 4);
    assert.doesNotMatch(html, /role="img"|NaN|undefined/);
  }
});
