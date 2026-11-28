import type { DcaParameters } from "@/components/market-data/dca-settings-form";
import type { DcaInvestmentMode } from "./dca-investment-mode";
import { createScenarioState, type ScenarioState, type ScenarioRequest, type ScenarioResponse, type StrategyKey } from "./dca-scenarios";

export type DcaMode = "history" | "scenario" | "rolling";
export const DCA_MODE_LABELS: Record<DcaMode, string> = { history: "历史定投", rolling: "定投胜率", scenario: "持仓模拟" };
export type DcaTab = "overview" | "transactions" | "assets" | "funding" | "distribution" | "risk" | "modes";
export type DcaPanel = "settings" | "data";
export type DcaRange = { symbol: string; start_date: string; end_date: string };
export type DcaRecordView = { filter: string; page: number; expanded: number[]; selectedSequence: number | null };
export type DcaWorkspaceState = {
  mode: DcaMode; panel: DcaPanel | null; expanded: boolean;
  parameters: DcaParameters; historyDraft: DcaParameters | null; scenarioParametersDraft: DcaParameters | null; strategy: StrategyKey; showTrades: boolean; range: DcaRange | null;
  scenario: ScenarioState; tabs: Record<DcaMode, DcaTab>;
  panels: Record<DcaMode, DcaPanel>;
  rolling: { parameters: DcaParameters; draft: DcaParameters | null; activated: boolean; strategy: StrategyKey };
  records: Record<string, DcaRecordView>; assetPages: Record<string, number>;
  focus: { source: string; date: string; sequence: number; token: number } | null;
  exitOverlay: { history: boolean; rolling: boolean };
  temporaryHistoryExit: boolean;
};
export function createDcaWorkspace(parameters: DcaParameters): DcaWorkspaceState {
  return { mode: "history", panel: null, expanded: false, parameters: structuredClone(parameters), historyDraft: null, scenarioParametersDraft: null, strategy: "fixed", showTrades: false, range: null,
    scenario: createScenarioState(parameters, "fixed"), tabs: { history: "overview", scenario: "overview", rolling: "overview" },
    panels: { history: "data", scenario: "settings", rolling: "settings" },
    rolling: { parameters: structuredClone(parameters), draft: null, activated: false, strategy: "fixed" },
    records: {}, assetPages: {}, focus: null, exitOverlay: { history: false, rolling: false }, temporaryHistoryExit: false };
}
/** 顶部 Tab 进入历史研究时临时显示盈利窗口，离开后恢复原本的关闭状态。 */
export function openHistoryPanelFromTab(state: DcaWorkspaceState): DcaWorkspaceState {
  const opened = openDcaPanel(state, state.panels.history, { mode: "history" });
  if (state.panel && state.mode === "history") return opened;
  if (state.exitOverlay.history) return opened;
  return { ...opened, temporaryHistoryExit: true, exitOverlay: { ...opened.exitOverlay, history: true } };
}

export function restoreTemporaryHistoryExit(state: DcaWorkspaceState): DcaWorkspaceState {
  if (!state.temporaryHistoryExit || (state.panel && state.mode === "history")) return state;
  return { ...state, temporaryHistoryExit: false, exitOverlay: { ...state.exitOverlay, history: false } };
}

export function openDcaPanel(state: DcaWorkspaceState, panel: DcaPanel,
  options: { mode?: DcaMode; strategy?: StrategyKey; tab?: DcaTab } = {}): DcaWorkspaceState {
  const mode = options.mode ?? state.mode;
  const panelView = mode === "scenario" && !state.scenario.result ? "settings" : panel;
  return { ...state, mode, panel: mode === "scenario" && !state.scenario.result ? "settings" : panel,
    panels: { ...state.panels, ...(state.panel ? { [state.mode]: state.panel } : {}), [mode]: panelView },
    rolling: mode === "rolling" ? { ...state.rolling, activated: true } : state.rolling,
    strategy: mode === "history" ? options.strategy ?? state.strategy : state.strategy,
    tabs: options.tab ? { ...state.tabs, [mode]: options.tab } : state.tabs };
}

/** 同一模式只有一份算法选择，图层显隐独立；跨模式保留各自算法和参数。 */
export function selectDcaStrategy(state: DcaWorkspaceState, strategy: StrategyKey, mode: "history" | "rolling"): DcaWorkspaceState {
  return mode === "rolling" ? { ...state, rolling: { ...state.rolling, strategy } }
    : { ...state, strategy, focus: null };
}

/** 研究数据卡片选择历史算法时，同时确保盈利窗口开启。 */
export function selectHistoryChartStrategy(state: DcaWorkspaceState, strategy: StrategyKey): DcaWorkspaceState {
  return { ...selectDcaStrategy(state, strategy, "history"), mode: "history", temporaryHistoryExit: false,
    exitOverlay: { ...state.exitOverlay, history: true } };
}

export function selectDcaMode(state: DcaWorkspaceState, mode: DcaMode): DcaWorkspaceState {
  return openDcaPanel(state, state.panels[mode], { mode });
}

export function toggleDcaExitOverlay(state: DcaWorkspaceState): DcaWorkspaceState {
  if (state.mode === "scenario") return state;
  return { ...state, exitOverlay: { ...state.exitOverlay, [state.mode]: !state.exitOverlay[state.mode] } };
}

/** 工具栏立即切换当前研究的投入方式，未提交的其他参数不混入本次请求。 */
export function selectDcaInvestmentMode(state: DcaWorkspaceState, investment_mode: DcaInvestmentMode): DcaWorkspaceState {
  const change = (parameters: DcaParameters): DcaParameters => ({ ...parameters, investment_mode });
  if (state.mode === "history") return { ...state, focus: null, parameters: change(state.parameters),
    historyDraft: state.historyDraft ? change(state.historyDraft) : null };
  if (state.mode === "rolling") return { ...state, panel: state.panel ? "settings" : null, panels: { ...state.panels, rolling: "settings" },
    rolling: { ...state.rolling, activated: true, parameters: change(state.rolling.parameters), draft: state.rolling.draft ? change(state.rolling.draft) : null } };
  return { ...state, focus: null, panel: state.panel ? "settings" : null, panels: { ...state.panels, scenario: "settings" },
    scenarioParametersDraft: state.scenarioParametersDraft ? change(state.scenarioParametersDraft) : null,
    scenario: { ...state.scenario, draft: { ...state.scenario.draft, parameters: change(state.scenario.draft.parameters) },
      submitted: null, result: null, error: null, progress: null, pathId: null } };
}

export function completeDcaRolling(state: DcaWorkspaceState): DcaWorkspaceState {
  const showResult = state.mode === "rolling" && state.panel === "settings";
  return { ...state, panels: { ...state.panels, rolling: "data" }, panel: showResult ? "data" : state.panel };
}
export function completeDcaScenario(state: DcaWorkspaceState, result: ScenarioResponse, request: ScenarioRequest): DcaWorkspaceState {
  const showResult = state.mode === "scenario" && state.panel === "settings";
  return { ...state, panel: showResult ? "data" : state.panel,
    panels: { ...state.panels, scenario: "data" },
    tabs: showResult ? { ...state.tabs, scenario: "overview" } : state.tabs,
    scenario: { ...state.scenario, result, submitted: request, loading: false, error: null, pathId: null,
      progress: { type: "progress", completed: 800, total: 800, scenario: null, stage: "计算完成" } } };
}
