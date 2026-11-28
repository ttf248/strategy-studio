import assert from "node:assert/strict";
import test from "node:test";
import { createScenarioState, validateScenarioDraft, type ScenarioContext } from "../../src/lib/dca-scenarios";
import { DEFAULT_DCA_PARAMETERS } from "../../src/components/market-data/dca-settings-form";

const context = { annual_volatility_pct: 30, assumed_volume: 100000 } as ScenarioContext;
test("情景资金与历史参数隔离，持仓成本和股数不猜默认值", () => {
  const historical = { ...DEFAULT_DCA_PARAMETERS, base_quantity: 400 };
  const state = createScenarioState(historical, "danjuan");
  assert.equal("cash" in state.draft, false);
  assert.equal(state.draft.cost, null);
  assert.equal(state.draft.units, null);
  assert.equal(state.draft.parameters.base_quantity, 400);
  assert.notEqual(state.draft.parameters, historical);
  assert.equal(state.strategy, "danjuan");
  assert.equal(state.draft.months, 12);
  assert.equal(state.draft.seed, 42);
  assert.deepEqual(state.draft.assumptions.map((a) => a.return_pct), [-40, 0, 40, 0]);
});
test("持仓与人工波动率校验，不把零波动率误当作未填写", () => {
  const draft = { ...createScenarioState(DEFAULT_DCA_PARAMETERS, "fixed").draft, cost: 10000, units: 100.5 };
  assert.equal(validateScenarioDraft(draft, context), null);
  assert.match(validateScenarioDraft({ ...draft, units: 0 }, context)!, /持股/);
  assert.match(validateScenarioDraft({ ...draft, cost: 100.001 }, context)!, /两位/);
  assert.match(validateScenarioDraft({ ...draft, units: 1.0000001 }, context)!, /六位/);
  assert.match(validateScenarioDraft(draft, { ...context, annual_volatility_pct: null })!, /人工/);
  assert.equal(validateScenarioDraft({ ...draft, manual_volatility: 0 }, { ...context, annual_volatility_pct: null }), null);
  assert.match(validateScenarioDraft(draft, { ...context, assumed_volume: null })!, /成交量/);
  assert.equal(validateScenarioDraft({ ...draft, parameters: { ...draft.parameters, investment_mode: "ideal_amount" } },
    { ...context, assumed_volume: null }), null);
});
test("情景参数必须有界且无需配置资金池", () => {
  const draft = { ...createScenarioState(DEFAULT_DCA_PARAMETERS, "fixed").draft, cost: 10000, units: 100 };
  assert.equal(validateScenarioDraft(draft, context), null);
  assert.match(validateScenarioDraft({ ...draft, assumptions: draft.assumptions.map(a => ({ ...a, return_pct: -100 })) }, context)!, /涨跌幅/);
});
