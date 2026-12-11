import assert from "node:assert/strict";
import test from "node:test";
import {
  buildRecoveryHistogramChart,
  buildRollingChart,
  buildRollingFanChart,
  defaultRollingMonths,
  estimateWeeklyMs,
  resolveDisplayRollingResult,
  rollingDuration,
  shouldAutoRunRolling,
} from "../../src/lib/dca-rolling";
import { rollingFixture } from "../smoke/dca-rolling-fixtures";
import { DEFAULT_DCA_PARAMETERS } from "../../src/components/market-data/dca-settings-form";
import { buildEchartsThemeOption } from "../../src/lib/chart-theme";
import { STUDIO_THEMES } from "../../src/lib/theme";

test("滚动研究默认选择两年，支持 3 个月起短中期并正确格式化期限", () => {
  const result = rollingFixture(DEFAULT_DCA_PARAMETERS);
  assert.equal(result.min_months, 3);
  assert.equal(defaultRollingMonths(result), 24);
  assert.equal(defaultRollingMonths({ ...result, max_months: 6 }), 6);
  assert.equal(rollingDuration(3), "3个月");
  assert.equal(rollingDuration(12), "1年");
  assert.equal(rollingDuration(13), "1年1个月");
  assert.equal(rollingDuration(24), "2年");
  assert.equal(rollingDuration(null), "未观察到");
});

test("盈利比例图保留缺失窗口空档，两套主题解析后没有未定义颜色", () => {
  const result = rollingFixture(DEFAULT_DCA_PARAMETERS);
  result.duration_rows[0].strategies[0].win_rate_pct = null;
  const option = buildRollingChart(result);
  assert.equal(option.series[0].data[0], null);
  assert.equal(option.series[0].connectNulls, false);
  assert.equal(option.series.length, 4);
  for (const theme of Object.values(STUDIO_THEMES)) {
    const resolved = buildEchartsThemeOption(option, theme);
    assert.equal(JSON.stringify(resolved).includes("var(--"), false);
  }
});

test("分位数扇形图与回本耗时分布图在两套主题下均无未解析颜色变量", () => {
  const result = rollingFixture(DEFAULT_DCA_PARAMETERS);
  const fan = buildRollingFanChart(result, "fixed");
  assert.equal(fan.series.length, 5);
  const hist = buildRecoveryHistogramChart(result.duration_rows[0].strategies[0]);
  assert.equal(hist.xAxis.data.length, 6);
  for (const theme of Object.values(STUDIO_THEMES)) {
    assert.equal(JSON.stringify(buildEchartsThemeOption(fan, theme)).includes("var(--"), false);
    assert.equal(JSON.stringify(buildEchartsThemeOption(hist, theme)).includes("var(--"), false);
  }
});

test("滚动回测自动触发、无闪烁旧结果保留与每周快速估算逻辑正确", () => {
  const result = rollingFixture(DEFAULT_DCA_PARAMETERS);
  assert.deepEqual(shouldAutoRunRolling({ status: "ready", result: null, auto_allowed: true }, false), { run: true, automatic: true });
  assert.deepEqual(shouldAutoRunRolling({ status: "ready", result: null, auto_allowed: false }, false), { run: false, automatic: false });
  assert.deepEqual(shouldAutoRunRolling({ status: "ready", result: null, auto_allowed: false }, true), { run: true, automatic: false });
  assert.deepEqual(shouldAutoRunRolling({ status: "ready", result, auto_allowed: true }, true), { run: false, automatic: false });
  assert.deepEqual(shouldAutoRunRolling({ status: "insufficient", result: null, auto_allowed: true }, true), { run: false, automatic: false });

  assert.deepEqual(resolveDisplayRollingResult(result, null, "done"), { result, stale: false });
  assert.deepEqual(resolveDisplayRollingResult(null, result, "loading"), { result, stale: true });
  assert.deepEqual(resolveDisplayRollingResult(null, result, "running"), { result, stale: true });
  assert.deepEqual(resolveDisplayRollingResult(null, result, "ready"), { result, stale: true });
  assert.deepEqual(resolveDisplayRollingResult(null, result, "cancelled"), { result: null, stale: false });
  assert.deepEqual(resolveDisplayRollingResult(null, result, "error"), { result: null, stale: false });

  assert.equal(estimateWeeklyMs(9000), 2000);
  assert.equal(estimateWeeklyMs(0), 0);
});
