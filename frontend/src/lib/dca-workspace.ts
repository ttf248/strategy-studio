import type { DcaParameters } from "@/components/market-data/dca-settings-form";
import type { StrategyKey } from "./api-types/dca";
import type { DcaInvestmentMode } from "./dca-investment-mode";
import type { DcaKlineHandoffPayload } from "./dca-handoff";
import type { RollingStartStep } from "./dca-rolling";

export type DcaMode = "history" | "rolling";
export const DCA_MODE_LABELS: Record<DcaMode, string> = { history: "历史定投", rolling: "滚动回测" };
export type DcaHistoryTab = "overview" | "risk" | "modes" | "transactions" | "assets" | "funding";
export type DcaRollingTab = "summary" | "distribution" | "risk" | "extremes";
export type DcaTab = DcaHistoryTab | DcaRollingTab;
export type DcaPanel = "settings" | "data";
export type DcaRange = { symbol: string; start_date: string; end_date: string };
export type DcaRecordView = { filter: string; page: number; expanded: number[]; selectedSequence: number | null };
export type DcaWorkspaceState = {
  mode: DcaMode; panel: DcaPanel | null; expanded: boolean; sharedParameters: boolean;
  parameters: DcaParameters; historyDraft: DcaParameters | null; strategy: StrategyKey; showTrades: boolean; range: DcaRange | null;
  tabs: { history: DcaHistoryTab; rolling: DcaRollingTab };
  panels: Record<DcaMode, DcaPanel>;
  rolling: { parameters: DcaParameters; draft: DcaParameters | null; activated: boolean; strategy: StrategyKey; startStep: RollingStartStep; monthsOverride: number | null };
  handoffNotice: { sourceLabel: string; previousParameters: DcaParameters; previousState: DcaWorkspaceState } | null;
  records: Record<string, DcaRecordView>; assetPages: Record<string, number>;
  focus: { source: string; date: string; sequence: number; token: number } | null;
  exitOverlay: { history: boolean; rolling: boolean };
  temporaryHistoryExit: boolean;
};

export function createDcaWorkspace(
  parameters: DcaParameters,
  options: { initialMode?: DcaMode; initialPanel?: DcaPanel | null; initialRollingStartStep?: RollingStartStep } = {},
): DcaWorkspaceState {
  const mode = options.initialMode ?? "history";
  const panel = options.initialPanel ?? null;
  const startStep = options.initialRollingStartStep ?? "daily";
  return {
    mode,
    panel,
    expanded: false,
    sharedParameters: true,
    parameters: structuredClone(parameters),
    historyDraft: null,
    strategy: "fixed",
    showTrades: false,
    range: null,
    tabs: { history: "overview", rolling: "summary" },
    panels: { history: "data", rolling: "settings" },
    rolling: { parameters: structuredClone(parameters), draft: null, activated: mode === "rolling", strategy: "fixed", startStep, monthsOverride: null },
    handoffNotice: null,
    records: {},
    assetPages: {},
    focus: null,
    exitOverlay: { history: false, rolling: false },
    temporaryHistoryExit: false,
  };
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

function isHistoryTab(tab: DcaTab): tab is DcaHistoryTab {
  return tab === "overview" || tab === "risk" || tab === "modes" || tab === "transactions" || tab === "assets" || tab === "funding";
}

function isRollingTab(tab: DcaTab): tab is DcaRollingTab {
  return tab === "summary" || tab === "distribution" || tab === "risk" || tab === "extremes";
}

export function openDcaPanel(
  state: DcaWorkspaceState,
  panel: DcaPanel,
  options: { mode?: DcaMode; strategy?: StrategyKey; tab?: DcaTab } = {},
): DcaWorkspaceState {
  const mode = options.mode ?? state.mode;
  return {
    ...state,
    mode,
    panel,
    panels: { ...state.panels, ...(state.panel ? { [state.mode]: state.panel } : {}), [mode]: panel },
    rolling: mode === "rolling" ? { ...state.rolling, activated: true, strategy: options.strategy ?? state.rolling.strategy } : state.rolling,
    strategy: mode === "history" ? options.strategy ?? state.strategy : state.strategy,
    tabs: options.tab ? mode === "history" && isHistoryTab(options.tab) ? { ...state.tabs, history: options.tab }
      : mode === "rolling" && isRollingTab(options.tab) ? { ...state.tabs, rolling: options.tab } : state.tabs : state.tabs,
  };
}

/** 同一模式只有一份算法选择，图层显隐独立；跨模式保留各自算法和参数。 */
export function selectDcaStrategy(state: DcaWorkspaceState, strategy: StrategyKey, mode: DcaMode): DcaWorkspaceState {
  return mode === "rolling"
    ? { ...state, rolling: { ...state.rolling, strategy } }
    : { ...state, strategy, focus: null };
}

/** 研究数据卡片选择历史算法时，同时确保盈利窗口开启。 */
export function selectHistoryChartStrategy(state: DcaWorkspaceState, strategy: StrategyKey): DcaWorkspaceState {
  return {
    ...selectDcaStrategy(state, strategy, "history"),
    mode: "history",
    temporaryHistoryExit: false,
    exitOverlay: { ...state.exitOverlay, history: true },
  };
}

export function selectDcaMode(state: DcaWorkspaceState, mode: DcaMode): DcaWorkspaceState {
  return openDcaPanel(state, state.panels[mode], { mode });
}

export function toggleDcaExitOverlay(state: DcaWorkspaceState): DcaWorkspaceState {
  return { ...state, exitOverlay: { ...state.exitOverlay, [state.mode]: !state.exitOverlay[state.mode] } };
}

/** 工具栏立即切换当前研究的投入方式，未提交的其他参数不混入本次请求。 */
export function selectDcaInvestmentMode(state: DcaWorkspaceState, investment_mode: DcaInvestmentMode): DcaWorkspaceState {
  const change = (parameters: DcaParameters): DcaParameters => ({ ...parameters, investment_mode });
  const next = applyDcaParameters(state, change(state.mode === "history" ? state.parameters : state.rolling.parameters), state.mode);
  return state.mode === "history"
    ? { ...next, historyDraft: state.historyDraft ? change(state.historyDraft) : null }
    : { ...next, panel: state.panel ? "settings" : null, panels: { ...state.panels, rolling: "settings" },
      rolling: { ...next.rolling, activated: true, draft: state.rolling.draft ? change(state.rolling.draft) : null } };
}

export function completeDcaRolling(state: DcaWorkspaceState): DcaWorkspaceState {
  const showResult = state.mode === "rolling" && state.panel === "settings";
  return { ...state, panels: { ...state.panels, rolling: "data" }, panel: showResult ? "data" : state.panel };
}

export function setDcaSharedParameters(state: DcaWorkspaceState, shared: boolean): DcaWorkspaceState {
  if (state.sharedParameters === shared) return state;
  const next = { ...state, sharedParameters: shared };
  if (!shared) return next;
  const synced = applyDcaParameters(next, state.mode === "history" ? state.parameters : state.rolling.parameters, state.mode);
  return state.mode === "history" ? { ...synced, historyDraft: state.historyDraft }
    : { ...synced, rolling: { ...synced.rolling, draft: state.rolling.draft } };
}

export function applyDcaParameters(state: DcaWorkspaceState, next: DcaParameters, origin: DcaMode): DcaWorkspaceState {
  const history = origin === "history" || state.sharedParameters;
  const rolling = origin === "rolling" || state.sharedParameters;
  return {
    ...state,
    ...(history && { parameters: structuredClone(next), historyDraft: null, focus: null }),
    ...(rolling && { rolling: { ...state.rolling, parameters: structuredClone(next), draft: null } }),
  };
}

export function applyDcaHandoff(state: DcaWorkspaceState, payload: DcaKlineHandoffPayload): DcaWorkspaceState {
  const previousState = state.handoffNotice?.previousState ?? state;
  const next = openDcaPanel(applyDcaParameters(state, payload.parameters, payload.mode), "data", {
    mode: payload.mode, strategy: payload.strategy, tab: payload.mode === "history" ? "overview" : "summary",
  });
  return {
    ...next,
    range: payload.mode === "history" && payload.startDate && payload.endDate
      ? { symbol: payload.symbol, start_date: payload.startDate, end_date: payload.endDate } : next.range,
    rolling: { ...next.rolling, startStep: payload.rollingStartStep ?? next.rolling.startStep, monthsOverride: payload.rollingMonths ?? next.rolling.monthsOverride },
    handoffNotice: { sourceLabel: payload.sourceLabel, previousParameters: structuredClone(previousState.parameters), previousState },
  };
}

export function dismissDcaHandoff(state: DcaWorkspaceState, restorePrevious: boolean): DcaWorkspaceState {
  if (!state.handoffNotice) return state;
  if (!restorePrevious) return { ...state, handoffNotice: null };
  const previous = state.handoffNotice.previousState;
  return { ...state, parameters: previous.parameters, historyDraft: previous.historyDraft, strategy: previous.strategy, range: previous.range,
    sharedParameters: previous.sharedParameters, rolling: previous.rolling, focus: null, handoffNotice: null };
}
