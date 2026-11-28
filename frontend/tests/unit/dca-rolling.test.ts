import assert from "node:assert/strict";
import test from "node:test";
import { buildRollingChart, defaultRollingMonths, rollingDuration } from "../../src/lib/dca-rolling";
import { rollingFixture } from "../smoke/dca-rolling-fixtures";
import { DEFAULT_DCA_PARAMETERS } from "../../src/components/market-data/dca-settings-form";
import { buildEchartsThemeOption } from "../../src/lib/chart-theme";
import { STUDIO_THEMES } from "../../src/lib/theme";

test("滚动研究默认选择两年，历史不足时回落到实际最长可检验期限", () => {
  const result = rollingFixture(DEFAULT_DCA_PARAMETERS);
  assert.equal(defaultRollingMonths(result), 24);
  assert.equal(defaultRollingMonths({ ...result, max_months: 15 }), 15);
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
