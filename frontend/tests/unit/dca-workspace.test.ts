import test from "node:test";
import assert from "node:assert/strict";
import {
  createDcaWorkspace,
  openDcaPanel,
  openHistoryPanelFromTab,
  restoreTemporaryHistoryExit,
  selectHistoryChartStrategy,
  selectDcaMode,
  selectDcaInvestmentMode,
  selectDcaStrategy,
  toggleDcaExitOverlay,
  completeDcaRolling,
  applyDcaParameters, setDcaSharedParameters, applyDcaHandoff, dismissDcaHandoff,
} from "../../src/lib/dca-workspace";
import { DEFAULT_DCA_PARAMETERS, type DcaParameters } from "../../src/components/market-data/dca-settings-form";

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
  assert.equal(state.panels.rolling, "settings");
});

test("工具栏三种投入模式独立切换，不提交其他草稿参数", () => {
  const state = setDcaSharedParameters(createDcaWorkspace(parameters), false);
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
});

test("数据入口默认跟随可视区间，显式固定的历史区间保留，合约草稿相互隔离", () => {
  const a = createDcaWorkspace(parameters), b = createDcaWorkspace(parameters);
  const next = openDcaPanel({ ...a, mode: "rolling" }, "data", { mode: "history", strategy: "danjuan", tab: "transactions" });
  assert.equal(next.mode, "history"); assert.equal(next.strategy, "danjuan"); assert.equal(next.range, null);
  assert.equal(next.tabs.history, "transactions"); assert.equal(b.strategy, "fixed"); assert.equal(b.showTrades, false);
  const reopened = openDcaPanel({ ...next, range, panel: null }, "data");
  assert.deepEqual(reopened.range, range); assert.equal(reopened.tabs.history, "transactions");
});

test("独立配置时各自保存参数与面板位置，切换滚动回测不会重写历史草稿", () => {
  const state = setDcaSharedParameters(createDcaWorkspace(parameters), false);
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
  const completed = completeDcaRolling(rolling);
  assert.equal(completed.panel, "data");
  const returned = selectDcaMode(completed, "history");
  assert.equal(returned.panel, "data");
  assert.equal(returned.strategy, "danjuan");
  assert.deepEqual(returned.range, range);
  assert.equal(selectDcaMode(returned, "rolling").panel, "data");
});

test("滚动回测后台完成不抢回正在阅读的其他模式，关闭后不自行重开", () => {
  const state = createDcaWorkspace(parameters);
  const hidden = completeDcaRolling({ ...state, mode: "history", panel: "settings" });
  assert.equal(hidden.mode, "history");
  assert.equal(hidden.panel, "settings");
  assert.equal(hidden.panels.rolling, "data");
  const closed = completeDcaRolling({ ...state, mode: "rolling", panel: null });
  assert.equal(closed.panel, null);
});

test("仅切换研究模式不自动显示买入点或固定历史日期", () => {
  const state = createDcaWorkspace(parameters);
  const returned = selectDcaMode(selectDcaMode(state, "rolling"), "history");
  assert.equal(returned.strategy, "fixed");
  assert.equal(returned.showTrades, false);
  assert.equal(returned.range, null);
  assert.equal(returned.parameters, state.parameters);
});

test("默认共享双向同步，独立配置后各自保留", () => {
  const state = createDcaWorkspace(DEFAULT_DCA_PARAMETERS);
  assert.equal(state.sharedParameters, true);
  assert.equal(state.parameters.base_amount, null);
  const historical = applyDcaParameters(state, { ...state.parameters, base_amount: 600 }, "history");
  assert.equal(historical.rolling.parameters.base_amount, 600);
  const rolling = applyDcaParameters(historical, { ...historical.rolling.parameters, risk_free_rate_pct: 2.5 }, "rolling");
  assert.equal(rolling.parameters.risk_free_rate_pct, 2.5);
  const independent = applyDcaParameters(setDcaSharedParameters(rolling, false), { ...rolling.parameters, base_amount: 900 }, "history");
  assert.equal(independent.parameters.base_amount, 900);
  assert.equal(independent.rolling.parameters.base_amount, 600);
  assert.equal(setDcaSharedParameters(independent, true).rolling.parameters.base_amount, 900);
});

test("股票池快照锁定区间及策略，恢复本地记忆还原双模式参数", () => {
  const state = { ...createDcaWorkspace(parameters), strategy: "alipay" as const };
  const next = applyDcaHandoff(state, { version: 1, createdAt: 100, mode: "history", strategy: "danjuan",
    symbol: range.symbol, source: "pool-table", sourceLabel: "科技股票池", startDate: range.start_date, endDate: range.end_date,
    parameters: { ...parameters, base_amount: 1500, risk_free_rate_pct: 2.5 } });
  assert.deepEqual(next.range, range);
  assert.equal(next.strategy, "danjuan");
  assert.equal(next.parameters.base_amount, 1500);
  assert.deepEqual(next.handoffNotice?.previousParameters, parameters);
  const dismissed = dismissDcaHandoff(next, true);
  assert.equal(dismissed.range, null);
  assert.equal(dismissed.strategy, "alipay");
  assert.deepEqual(dismissed.parameters, state.parameters);
  assert.deepEqual(dismissed.rolling, state.rolling);
  assert.equal(dismissed.handoffNotice, null);
  assert.equal(dismissDcaHandoff(next, false).parameters.base_amount, 1500);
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

test("滚动模式共用算法选择只修改该模式，历史算法和参数保留", () => {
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

test("各面板入口统一打开并恢复阅读位置，两种模式切换保留图层和研究状态", () => {
  let state = createDcaWorkspace(parameters);
  for (const mode of ["history", "rolling"] as const) {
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
  assert.deepEqual(selectDcaMode(state, "rolling").exitOverlay, { history: true, rolling: true });
});

test("收起面板后更改投入方式不会重新打开面板", () => {
  for (const mode of ["history", "rolling"] as const) {
    const state = { ...selectDcaMode(createDcaWorkspace(parameters), mode), panel: null };
    assert.equal(selectDcaInvestmentMode(state, "quantity").panel, null);
  }
});
