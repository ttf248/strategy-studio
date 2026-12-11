import assert from "node:assert/strict";
import test from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { DcaRollingExtrema } from "../../src/components/market-data/dca-rolling-extrema";
import { DEFAULT_DCA_PARAMETERS } from "../../src/components/market-data/dca-settings-form";
import { rollingFixture } from "../smoke/dca-rolling-fixtures";

test("三年关键时刻分别呈现期末、途中极值及独立的金额窗口", () => {
  const rows = rollingFixture(DEFAULT_DCA_PARAMETERS).duration_rows.at(-1)!.strategies;
  const html = renderToStaticMarkup(createElement(DcaRollingExtrema, { rows, months: 36, strategy: "fixed", currency: "HKD", onSelect: () => {} }));
  assert.match(html, /持有3年 · 关键时刻/);
  assert.match(html, /aria-label="期末最高收益率"/);
  assert.match(html, /aria-label="途中最高收益率"/);
  assert.match(html, /63\.00%/);
  assert.match(html, /5,000\.00/);
  assert.match(html, /9,000\.00/);
  assert.match(html, /截至窗口到期尚未修复/);
  assert.equal((html.match(/aria-label="查看[^"<>]*窗口明细"/g) ?? []).length, 10);
  assert.match(html, /四算法极值对照 · 3年/);
});

test("极值无样本、无回撤和非正最高收益均使用真实状态", () => {
  const rows = rollingFixture(DEFAULT_DCA_PARAMETERS).duration_rows.at(-1)!.strategies;
  rows[0].sample_count = 0;
  const render = () => renderToStaticMarkup(createElement(DcaRollingExtrema, { rows, months: 36, strategy: "fixed", currency: "HKD", onSelect: () => {} }));
  assert.match(render(), /本期限没有有效窗口/);
  assert.ok(!render().includes('aria-label="期末最高收益率"'));
  rows[0].sample_count = 1;
  rows[0].extrema.path.max_drawdown = null;
  rows[0].extrema.terminal.highest_return!.value = -5;
  assert.match(render(), /未发生回撤/);
  assert.match(render(), /-5\.00%/);
});
