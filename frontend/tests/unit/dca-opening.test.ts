import assert from "node:assert/strict";
import test from "node:test";
import {
  applyOpeningFields,
  formatOpeningSummary,
  hasOpeningPosition,
  openingDraftFromFields,
  stripOpeningFields,
  validateOpeningDraft,
} from "../../src/lib/dca-opening";
import { DEFAULT_DCA_PARAMETERS } from "../../src/components/market-data/dca-settings-form";

test("已有持仓关闭时清除所有 opening 字段且不阻塞提交", () => {
  const draft = openingDraftFromFields(DEFAULT_DCA_PARAMETERS);
  assert.equal(draft.enabled, false);
  const validation = validateOpeningDraft(draft);
  assert.equal(validation.error, null);
  assert.deepEqual(validation.fields, {});
  const cleaned = applyOpeningFields({ ...DEFAULT_DCA_PARAMETERS, opening_amount: 10000, opening_return_pct: -20 }, {});
  assert.equal(hasOpeningPosition(cleaned), false);
  assert.equal("opening_amount" in cleaned, false);
  assert.equal("opening_cost" in cleaned, false);
});

test("按持有金额与涨跌幅校验并反推期初成本与浮盈亏", () => {
  const result = validateOpeningDraft({
    enabled: true,
    mode: "amount_return",
    amount: "10000",
    returnPct: "-20",
    cost: "",
    units: "",
  });
  assert.equal(result.error, null);
  assert.deepEqual(result.fields, { opening_amount: 10000, opening_return_pct: -20 });
  assert.deepEqual(result.preview, { estimatedCost: 12500, estimatedProfit: -2500 });
  const applied = applyOpeningFields(DEFAULT_DCA_PARAMETERS, result.fields);
  assert.equal(hasOpeningPosition(applied), true);
  assert.equal(formatOpeningSummary(applied, "CNY"), "已有持仓：金额 10,000 CNY（-20%）");
});

test("按总成本与持股数校验并互相排斥", () => {
  const result = validateOpeningDraft({
    enabled: true,
    mode: "cost_units",
    amount: "",
    returnPct: "",
    cost: "15000.5",
    units: "120.25",
  });
  assert.equal(result.error, null);
  assert.deepEqual(result.fields, { opening_cost: 15000.5, opening_units: 120.25 });
  const applied = applyOpeningFields({ ...DEFAULT_DCA_PARAMETERS, opening_amount: 8000, opening_return_pct: -10 }, result.fields);
  assert.equal("opening_amount" in applied, false);
  assert.equal(applied.opening_cost, 15000.5);
  assert.equal(applied.opening_units, 120.25);
  assert.match(formatOpeningSummary(applied, "USD") ?? "", /成本 15,000\.5 USD/);
  assert.equal(hasOpeningPosition(stripOpeningFields(applied)), false);
});

test("非法持有金额、-100% 涨跌幅与过多小数位会被拒绝", () => {
  assert.ok(validateOpeningDraft({ enabled: true, mode: "amount_return", amount: "0", returnPct: "-10", cost: "", units: "" }).error);
  assert.ok(validateOpeningDraft({ enabled: true, mode: "amount_return", amount: "1000", returnPct: "-100", cost: "", units: "" }).error);
  assert.ok(validateOpeningDraft({ enabled: true, mode: "amount_return", amount: "1000.123", returnPct: "10", cost: "", units: "" }).error);
  assert.ok(validateOpeningDraft({ enabled: true, mode: "cost_units", amount: "", returnPct: "", cost: "1000", units: "0" }).error);
  assert.ok(validateOpeningDraft({ enabled: true, mode: "cost_units", amount: "", returnPct: "", cost: "1000", units: "1.1234567" }).error);
});
