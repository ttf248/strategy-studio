import assert from "node:assert/strict";
import test from "node:test";
import { DEFAULT_DCA_PARAMETERS as defaults, countCustomizedAdvancedFields, formatDcaNaturalSummary,
  normalizeDcaParameters, validateDcaConfig } from "../../src/lib/dca-config-rules";

test("理想金额统一清除成本与限制，普通收盘模拟只清除价格上限", () => {
  const draft = { ...defaults, investment_mode: "ideal_amount" as const, execution_mode: "bounded_close" as const,
    fee_rate_bps: 20, minimum_fee: 5, slippage_bps: 12, price_limit_bps: 400, volume_participation_pct: 15 };
  assert.deepEqual(normalizeDcaParameters(draft, "kline-history"), { ...defaults, investment_mode: "ideal_amount" });
  assert.equal(normalizeDcaParameters({ ...draft, investment_mode: "amount" }, "pool-history").price_limit_bps, 400);
  assert.equal(normalizeDcaParameters({ ...defaults, fee_rate_bps: 20, price_limit_bps: 400 }, "kline-history").price_limit_bps, 200);
});

test("股票池校验金额和日期，预设规范化回填自动金额", () => {
  const dates = { startDate: "2024-01-01", endDate: "2024-12-31", todayIso: "2025-01-01" };
  const draft = { ...defaults };
  assert.ok(validateDcaConfig({ draft, surface: "pool-history", poolKey: "tech", ...dates }).fieldErrors.base_amount);
  const normalized = normalizeDcaParameters(draft, "pool-history");
  assert.equal(normalized.base_amount, 1000);
  assert.ok(validateDcaConfig({ draft: normalized, surface: "pool-history", poolKey: "tech", ...dates }).valid);
  assert.ok(validateDcaConfig({ draft: normalized, surface: "pool-history", poolKey: "tech", ...dates, endDate: "2026-01-01" }).fieldErrors.dates);
  assert.ok(validateDcaConfig({ draft, surface: "kline-rolling" }).valid);
});

test("持仓输入互斥且拒绝 -100% 和超限精度", () => {
  const draft = { ...defaults, opening_amount: 1000, opening_return_pct: -100, opening_cost: 800, opening_units: 50 };
  assert.equal(normalizeDcaParameters(draft, "kline-history").opening_cost, undefined);
  assert.match(validateDcaConfig({ draft, surface: "kline-history" }).fieldErrors.opening ?? "", /-100/);
  assert.equal(normalizeDcaParameters({ ...defaults, opening_cost: 800, opening_units: 50 }, "kline-history").opening_units, 50);
  assert.ok(validateDcaConfig({ draft: { ...defaults, opening_cost: 2, opening_units: 1.0000001 }, surface: "kline-history" }).fieldErrors.opening);
});

test("专业参数计数忽略默认与禁用字段，自然语言包含有效规则", () => {
  const draft = { ...defaults, base_amount: 1000, weekdays: [3], take_profit_mode: "target_return" as const,
    reinvest_dividends: true, reference_symbol: "qqq", ma_window: 500 as const, risk_free_rate_pct: 2.5, price_limit_bps: 999 };
  assert.equal(countCustomizedAdvancedFields(draft), 3);
  assert.equal(formatDcaNaturalSummary(draft, { currency: "HKD" }), "每周三 · 每期 1,000 HKD · 红利复投 · 目标止盈 +20%");
});
