import test from "node:test";
import assert from "node:assert/strict";
import { createDcaWorkspace, openDcaPanel, openHistoryPanelFromTab, restoreTemporaryHistoryExit, selectHistoryChartStrategy, selectDcaMode, selectDcaInvestmentMode, selectDcaStrategy, toggleDcaExitOverlay, completeDcaRolling, completeDcaScenario } from "../../src/lib/dca-workspace";
import { DEFAULT_DCA_PARAMETERS, type DcaParameters } from "../../src/components/market-data/dca-settings-form";
import type { ScenarioRequest, ScenarioResponse } from "../../src/lib/dca-scenarios";
const parameters = { ...DEFAULT_DCA_PARAMETERS, base_quantity: 1000 } as DcaParameters;
const range = { symbol: "BRZE", start_date: "2026-01-01", end_date: "2026-10-23" };

test("研究数据选择算法总会开启历史盈利窗口，重复选择也生效", () => {
  const initial = createDcaWorkspace(parameters);
  const selected = selectHistoryChartStrategy(initial, "fixed");
  assert.equal(selected.exitOverlay.history, true);
  const off = { ...selected, exitOverlay: { ...selected.exitOverlay, history: false } };
  assert.equal(selectHistoryChartStrategy(off, "fixed").exitOverlay.history, true);
  const rolling = { ...selectDcaMode(initial, "rolling"), panel: null, exitOverlay: { history: false, rolling: true } };
  const changed = selectHistoryChartStrategy(rolling, "danjuan");
  assert.equal(changed.mode, "history");
  assert.equal(changed.strategy, "danjuan");
  assert.deepEqual(changed.exitOverlay, { history: true, rolling: true });
});

test("顶部 Tab 打开历史定投临时开启盈利窗口，离开时恢复原状态", () => {
  const initial = createDcaWorkspace(parameters);
  const opened = openHistoryPanelFromTab(initial);
  assert.equal(opened.exitOverlay.history, true);
  assert.equal(opened.temporaryHistoryExit, true);
  assert.equal(openHistoryPanelFromTab(opened).temporaryHistoryExit, true);
  const switched = restoreTemporaryHistoryExit(openDcaPanel(opened, "settings", { mode: "rolling" }));
  assert.equal(switched.exitOverlay.history, false);
  assert.equal(switched.temporaryHistoryExit, false);
  const closed = restoreTemporaryHistoryExit({ ...opened, panel: null });
  assert.equal(closed.exitOverlay.history, false);
  const alreadyOn = openHistoryPanelFromTab({ ...initial, exitOverlay: { ...initial.exitOverlay, history: true } });
  assert.equal(restoreTemporaryHistoryExit({ ...alreadyOn, panel: null }).exitOverlay.history, true);
});

test("历史定投首次打开默认查看数据，并保留手动选择的面板", () => {
  const state = createDcaWorkspace(parameters);
  assert.equal(state.panels.history, "data");
  const opened = openDcaPanel(state, state.panels.history, { mode: "history" });
  assert.equal(opened.panel, "data");
  const settings = openDcaPanel(opened, "settings");
  const reopened = openDcaPanel({ ...settings, panel: null }, settings.panels.history, { mode: "history" });
  assert.equal(reopened.panel, "settings");
  assert.equal(state.panels.scenario, "settings");
  assert.equal(state.panels.rolling, "settings");
});

test("工具栏三种投入模式独立切换，不提交其他草稿参数，模拟旧结果作废", () => {
  const state = createDcaWorkspace(parameters);
  state.historyDraft = { ...parameters, base_amount: 999 };
  const history = selectDcaInvestmentMode(state, "ideal_amount");
  assert.equal(history.parameters.investment_mode, "ideal_amount");
  assert.equal(history.parameters.base_amount, null);
  assert.equal(history.historyDraft?.investment_mode, "ideal_amount");
  assert.equal(history.historyDraft?.base_amount, 999);
  assert.equal(history.panel, null);
  const rolling = selectDcaInvestmentMode(selectDcaMode(history, "rolling"), "quantity");
  assert.equal(rolling.rolling.parameters.investment_mode, "quantity");
  assert.equal(rolling.parameters.investment_mode, "ideal_amount");
  const old = completeDcaScenario(selectDcaMode(rolling, "scenario"), {} as ScenarioResponse, {} as ScenarioRequest);
  const scenario = selectDcaInvestmentMode(old, "ideal_amount");
  assert.equal(scenario.scenario.draft.parameters.investment_mode, "ideal_amount");
  assert.equal(scenario.scenario.result, null);
  assert.equal(scenario.scenario.submitted, null);
  assert.equal(scenario.panel, "settings");
  assert.equal(scenario.rolling.parameters.investment_mode, "quantity");
});
test("数据入口默认跟随可视区间，显式固定的历史区间保留，合约草稿相互隔离", () => {
  const a = createDcaWorkspace(parameters), b = createDcaWorkspace(parameters);
  const next = openDcaPanel({ ...a, mode: "scenario" }, "data", { mode: "history", strategy: "danjuan", tab: "transactions" });
  assert.equal(next.mode, "history"); assert.equal(next.strategy, "danjuan"); assert.equal(next.range, null);
  assert.equal(next.tabs.history, "transactions"); assert.equal(b.strategy, "fixed"); assert.equal(b.showTrades, false);
  const reopened = openDcaPanel({ ...next, range, panel: null }, "data");
  assert.deepEqual(reopened.range, range); assert.equal(reopened.tabs.history, "transactions");
  assert.equal(openDcaPanel(a, "data", { mode: "scenario" }).panel, "settings");
});
test("计算完成原位显示结果，已收起或已切换历史的用户不被抢回模拟", () => {
  const state = createDcaWorkspace(parameters), result = {} as ScenarioResponse, request = {} as ScenarioRequest;
  const complete = completeDcaScenario({ ...state, mode: "scenario", panel: "settings" }, result, request);
  assert.equal(complete.panel, "data"); assert.equal(complete.tabs.scenario, "overview");
  for (const panel of [null, "data"] as const) assert.equal(completeDcaScenario({ ...state, mode: "scenario", panel }, result, request).panel, panel);
  const history = completeDcaScenario({ ...state, panel: "settings" }, result, request);
  assert.equal(history.mode, "history"); assert.equal(history.panel, "settings"); assert.equal(history.scenario.result, result);
});

test("三种研究各自保存参数与面板位置，切换胜率不会重写历史或模拟草稿", () => {
  const state = createDcaWorkspace(parameters);
  state.parameters.base_quantity = 2000;
  state.rolling.parameters.base_quantity = 3000;
  state.rolling.draft = { ...parameters, base_quantity: 4000 };
  const history = openDcaPanel({ ...state, range }, "data", { mode: "history", strategy: "danjuan" });
  const rolling = selectDcaMode(history, "rolling");
  assert.equal(rolling.panel, "settings");
  assert.equal(rolling.rolling.activated, true);
  assert.equal(rolling.parameters.base_quantity, 2000);
  assert.equal(rolling.rolling.parameters.base_quantity, 3000);
  assert.equal(rolling.rolling.draft?.base_quantity, 4000);
  assert.equal(rolling.scenario, state.scenario);
  const completed = completeDcaRolling(rolling);
  assert.equal(completed.panel, "data");
  const returned = selectDcaMode(completed, "history");
  assert.equal(returned.panel, "data");
  assert.equal(returned.strategy, "danjuan");
  assert.deepEqual(returned.range, range);
  assert.equal(selectDcaMode(returned, "rolling").panel, "data");
});

test("胜率后台完成不抢回正在阅读的其他模式，关闭后不自行重开", () => {
  const state = createDcaWorkspace(parameters);
  const hidden = completeDcaRolling({ ...state, mode: "history", panel: "settings" });
  assert.equal(hidden.mode, "history");
  assert.equal(hidden.panel, "settings");
  assert.equal(hidden.panels.rolling, "data");
  const closed = completeDcaRolling({ ...state, mode: "rolling", panel: null });
  assert.equal(closed.panel, null);
  const scenarioCompleted = completeDcaScenario({ ...state, mode: "rolling", panel: "settings" }, {} as ScenarioResponse, {} as ScenarioRequest);
  assert.equal(scenarioCompleted.mode, "rolling");
  assert.equal(scenarioCompleted.panel, "settings");
});

test("仅切换研究模式不自动显示买入点或固定历史日期", () => {
  const state = createDcaWorkspace(parameters);
  const returned = selectDcaMode(selectDcaMode(state, "rolling"), "history");
  assert.equal(returned.strategy, "fixed");
  assert.equal(returned.showTrades, false);
  assert.equal(returned.range, null);
  assert.equal(returned.parameters, state.parameters);
});


test("新研究默认定额金额自动补资，两种模式设置各自保留", () => {
  assert.equal(DEFAULT_DCA_PARAMETERS.investment_mode, "amount");
  assert.equal(DEFAULT_DCA_PARAMETERS.base_amount, null);
  const state = createDcaWorkspace(DEFAULT_DCA_PARAMETERS);
  assert.equal(state.parameters.investment_mode, "amount");
  assert.equal(state.rolling.parameters.investment_mode, "amount");
  state.parameters = { ...state.parameters, investment_mode: "quantity", base_quantity: 500, base_amount: 600 };
  assert.equal(state.rolling.parameters.investment_mode, "amount");
  assert.equal(state.parameters.base_amount, 600);
  assert.deepEqual(state.exitOverlay, { history: false, rolling: false });
});

test("一份算法供历史图层共用，切换算法不改变买入点和盈利窗口的开关", () => {
  for (const showTrades of [false, true]) for (const visible of [false, true]) {
    const state = { ...createDcaWorkspace(parameters), showTrades, exitOverlay: { history: visible, rolling: false } };
    const next = selectDcaStrategy(state, "danjuan", "history");
    assert.equal(next.strategy, "danjuan");
    assert.equal(next.showTrades, showTrades);
    assert.deepEqual(next.exitOverlay, { history: visible, rolling: false });
    assert.equal(next.rolling.strategy, "fixed");
  }
});

test("胜率模式共用算法选择只修改该模式，历史算法和参数保留", () => {
  const state = createDcaWorkspace(parameters);
  state.strategy = "alipay";
  state.showTrades = true;
  state.exitOverlay.history = true;
  const next = selectDcaStrategy(state, "alipay_change", "rolling");
  assert.equal(next.strategy, "alipay");
  assert.equal(next.rolling.strategy, "alipay_change");
  assert.equal(next.parameters, state.parameters);
  assert.equal(next.rolling.parameters, state.rolling.parameters);
  assert.equal(next.showTrades, true);
  assert.equal(next.exitOverlay.history, true);
});

test("各面板入口统一打开并恢复阅读位置，三种模式切换保留图层和研究状态", () => {
  let state = createDcaWorkspace(parameters);
  for (const mode of ["history", "scenario", "rolling"] as const) {
    const next = selectDcaMode({ ...state, panel: null }, mode);
    assert.equal(next.mode, mode);
    assert.equal(next.panel, mode === "history" ? "data" : "settings");
    state = next;
  }
  state = toggleDcaExitOverlay(state);
  assert.deepEqual(state.exitOverlay, { history: false, rolling: true });
  state = selectDcaMode(state, "history");
  assert.deepEqual(state.exitOverlay, { history: false, rolling: true });
  state = toggleDcaExitOverlay(state);
  assert.deepEqual(state.exitOverlay, { history: true, rolling: true });
  state = selectDcaMode(state, "scenario");
  assert.equal(toggleDcaExitOverlay(state), state);
  assert.deepEqual(selectDcaMode(state, "rolling").exitOverlay, { history: true, rolling: true });
});

test("收起面板后更改投入方式不会重新打开面板", () => {
  for (const mode of ["history", "scenario", "rolling"] as const) {
    const state = { ...selectDcaMode(createDcaWorkspace(parameters), mode), panel: null };
    assert.equal(selectDcaInvestmentMode(state, "quantity").panel, null);
  }
});
