"use client";

import { useEffect, useMemo, useState } from "react";
import type { KlineVisibleDateRange } from "@/lib/kline-chart-model";
import { DEFAULT_DCA_PARAMETERS, type DcaParameters } from "@/components/market-data/dca-settings-form";
import { useDcaRolling } from "./use-dca-rolling";
import { useDcaComparison, useDcaDetails, useDcaResource } from "./use-dca-comparison";
import type { ScenarioState, ScenarioDetails, ScenarioRequest, ScenarioResponse, StrategyKey } from "@/lib/dca-scenarios";
import { scenarioChartDetails } from "@/lib/dca-scenario-chart";
import { createDcaWorkspace, openDcaPanel, restoreTemporaryHistoryExit, selectHistoryChartStrategy, selectDcaMode, selectDcaInvestmentMode, selectDcaStrategy, toggleDcaExitOverlay, completeDcaRolling, completeDcaScenario, type DcaMode, type DcaPanel, type DcaTab, type DcaWorkspaceState } from "@/lib/dca-workspace";
import type { DcaRecordView } from "@/lib/dca-workspace";
import type { DcaTransaction } from "@/lib/api-types/dca";
import { initialDcaRecordView, revealDcaRecord } from "@/lib/dca-record-navigation";
import type { DcaInvestmentMode } from "@/lib/dca-investment-mode";

/** 每个合约只有一个当前模式；设置、数据和主图共同消费同一份选择。 */
export function useDcaWorkspace({ symbol, visibleRange, enabled, chartEnabled, fullscreen }: {
  symbol: string; visibleRange: KlineVisibleDateRange | null; enabled: boolean; chartEnabled: boolean; fullscreen: boolean;
}) {
  const [states, setStates] = useState<Record<string, DcaWorkspaceState>>({});
  const [scrollPositions] = useState(() => new Map<string, number>());
  const [chartPositions] = useState(() => new Map<string, { timestamp: number; barSpace: number; rightBars: number }>());
  const [controllers] = useState(() => new Map<string, AbortController>());
  useEffect(() => () => { controllers.forEach((controller) => controller.abort()); }, [controllers]);
  const state = states[symbol] ?? createDcaWorkspace(DEFAULT_DCA_PARAMETERS);
  const updateState = (apply: (previous: DcaWorkspaceState) => DcaWorkspaceState) => setStates((previous) => ({ ...previous,
    [symbol]: restoreTemporaryHistoryExit(apply(previous[symbol] ?? createDcaWorkspace(DEFAULT_DCA_PARAMETERS))) }));
  const update = (patch: Partial<DcaWorkspaceState>) => updateState((previous) => ({ ...previous, ...patch }));
  const visibleContext = symbol && visibleRange ? { symbol, start_date: visibleRange.startDate.slice(0, 10), end_date: visibleRange.endDate.slice(0, 10) } : null;
  const context = state.range ?? visibleContext;
  const request = context ? { ...context, ...state.parameters } : null;
  const historyEnabled = (enabled && !state.panel) || (state.mode === "history" && (Boolean(state.panel) || state.showTrades));
  const historyDetailsEnabled = state.mode === "history" && (state.showTrades || Boolean(state.panel));
  const comparison = useDcaComparison(request, historyEnabled);
  const details = useDcaDetails(request && historyDetailsEnabled ? { ...request, strategy: state.strategy } : null);
  const selectedStrategy = state.mode === "rolling" ? state.rolling.strategy : state.mode === "scenario" ? state.scenario.strategy : state.strategy;
  const exitContext = state.mode === "rolling" ? visibleContext : context;
  const exitParameters = state.mode === "rolling" ? state.rolling.parameters : state.parameters;
  const exitVisible = state.mode !== "scenario" && state.exitOverlay[state.mode];
  const exitEnabled = chartEnabled && exitVisible;
  const reuseExitDetails = historyDetailsEnabled;
  const exitResource = useDcaDetails(exitEnabled && !reuseExitDetails && exitContext
    ? { ...exitContext, ...exitParameters, strategy: selectedStrategy } : null);
  const scenarioState = state.scenario;
  const selected = scenarioState.result?.scenarios.find((item) => item.key === scenarioState.scenario)
    ?.strategies.find((item) => item.strategy === scenarioState.strategy);
  const effectivePath = scenarioState.pathId ?? selected?.representatives?.p50 ?? null;
  const scenarioRequest = scenarioState.submitted && effectivePath != null && selected?.status === "ok" ? {
    ...scenarioState.submitted, scenario: scenarioState.scenario, strategy: scenarioState.strategy, path_id: effectivePath,
  } : null;
  const scenarioDetails = useDcaResource<ScenarioDetails>("/api/market-data/dca-scenario-details", scenarioRequest,
    state.mode === "scenario" && (chartEnabled || Boolean(state.panel)));
  const scenarioActive = state.mode === "scenario" && Boolean(scenarioState.result) && chartEnabled;
  const chartData = useMemo(() => scenarioChartDetails(scenarioDetails.data, scenarioState.returnBasis), [scenarioDetails.data, scenarioState.returnBasis]);
  const updateScenario = (patch: Partial<ScenarioState>) => updateState((previous) => ({ ...previous,
    focus: patch.strategy || patch.scenario || "pathId" in patch ? null : previous.focus, scenario: { ...previous.scenario, ...patch } }));
  const openPanel = (panel: DcaPanel, options: { mode?: DcaMode; strategy?: StrategyKey; tab?: DcaTab } = {}) =>
    updateState((previous) => openDcaPanel(previous, panel, options));
  const setMode = (mode: DcaMode) => updateState(previous => selectDcaMode(previous, mode));
  const rolling = useDcaRolling(symbol, state.rolling.parameters, state.rolling.activated, (completedSymbol) => {
    setStates(previous => ({ ...previous, [completedSymbol]: completeDcaRolling(previous[completedSymbol] ?? createDcaWorkspace(DEFAULT_DCA_PARAMETERS)) }));
  });
  const closePanel = () => update({ panel: null, expanded: false });
  // 参数、日期范围与路径都是结果身份的一部分，阅读状态不能串到另一份结果。
  const sourceKey = (mode: DcaMode = state.mode) => mode === "rolling"
    ? JSON.stringify([symbol, mode, state.rolling.parameters])
    : mode === "history"
    ? JSON.stringify([symbol, mode, request, state.strategy])
    : JSON.stringify([symbol, mode, scenarioState.submitted, scenarioState.scenario, effectivePath, scenarioState.strategy]);
  const recordView = (mode: DcaMode) => state.records[sourceKey(mode)] ?? initialDcaRecordView();
  const updateRecordView = (mode: DcaMode, patch: Partial<DcaRecordView>) => updateState((previous) => ({ ...previous,
    records: { ...previous.records, [sourceKey(mode)]: { ...(previous.records[sourceKey(mode)] ?? initialDcaRecordView()), ...patch } } }));
  const openTradeRecord = (row: DcaTransaction) => updateState((previous) => {
    const next = openDcaPanel(previous, "data", { tab: "transactions" });
    const data = state.mode === "scenario" ? scenarioDetails.data?.details : details.data;
    return { ...next, range: previous.mode === "history" ? previous.range ?? visibleContext : previous.range,
      records: { ...next.records, [sourceKey()]: revealDcaRecord(data?.transactions ?? [], row.sequence, recordView(state.mode)) } };
  });
  const locateTrade = (row: DcaTransaction) => updateState((previous) => ({ ...previous,
    showTrades: previous.mode === "history" ? true : previous.showTrades,
    range: previous.mode === "history" ? previous.range ?? visibleContext : previous.range,
    panel: window.matchMedia("(max-width: 1180px)").matches || previous.expanded || fullscreen ? null : previous.panel,
    expanded: false, focus: { source: sourceKey(), date: row.trade_date, sequence: row.sequence, token: (previous.focus?.token ?? 0) + 1 } }));
  return {
    symbol, state, update, updateState, scrollPositions, chartPositions, sourceKey, recordView, updateRecordView, openTradeRecord, locateTrade,
    assetPage: (mode: DcaMode) => state.assetPages[sourceKey(mode)] ?? 1,
    setAssetPage: (mode: DcaMode, page: number) => updateState((previous) => ({ ...previous, assetPages: { ...previous.assetPages, [sourceKey(mode)]: page } })),
    mode: state.mode, setMode, openPanel, closePanel,
    investmentMode: (state.mode === "history" ? state.parameters : state.mode === "rolling" ? state.rolling.parameters : state.scenario.draft.parameters).investment_mode,
    setInvestmentMode: (mode: DcaInvestmentMode) => updateState(previous => selectDcaInvestmentMode(previous, mode)),
    rollingWorkspace: { ...rolling, parameters: state.rolling.parameters, draft: state.rolling.draft,
      setDraft: (draft: DcaParameters | null) => updateState(previous => ({ ...previous, rolling: { ...previous.rolling, draft } })),
      setParameters: (parameters: DcaParameters) => updateState(previous => ({ ...previous, rolling: { ...previous.rolling, parameters, draft: null } })),
    },
    panelOpen: Boolean(state.panel), panelView: state.panel, scenarioActive,
    chartStrategy: state.mode === "history" && state.showTrades ? state.strategy : null,
    selectedStrategy,
    setSelectedStrategy: (strategy: StrategyKey) => updateState(previous => previous.mode === "scenario"
      ? { ...previous, focus: null, scenario: { ...previous.scenario, strategy, pathId: effectivePath } }
      : selectDcaStrategy(previous, strategy, previous.mode)),
    showTrades: state.showTrades,
    toggleTrades: () => update({ showTrades: !state.showTrades }),
    chartDetails: state.mode === "scenario" ? { ...scenarioDetails, data: chartData } : details,
    scenarioWorkspace: { state: scenarioState, detail: scenarioDetails, effectivePath,
      finishRequest: (result: ScenarioResponse, submitted: ScenarioRequest) => updateState((previous) => completeDcaScenario(previous, result, submitted)),
      beginRequest: () => { controllers.get(symbol)?.abort(); const controller = new AbortController(); controllers.set(symbol, controller); return controller; },
      cancelRequest: () => controllers.get(symbol)?.abort(), update: updateScenario },
    parameters: state.parameters, setParameters: (parameters: DcaParameters) => update({ parameters, focus: null }), strategy: state.strategy,
    setStrategy: (strategy: StrategyKey) => updateState(previous => ({ ...selectDcaStrategy(previous, strategy, "history"), mode: "history" })),
    selectHistoryChartStrategy: (strategy: StrategyKey) => updateState(previous => selectHistoryChartStrategy(previous, strategy)),
    exitOverlay: { visible: exitVisible, strategy: selectedStrategy, enabled: exitEnabled, parameters: exitParameters, context: exitContext,
      resource: reuseExitDetails ? details : exitResource,
      toggle: () => updateState(toggleDcaExitOverlay),
    },
    context, visibleContext, request, comparison, details, pinned: Boolean(state.range), chartEnabled,
    togglePinned: () => update({ range: state.range ? null : context }),
    adoptVisibleRange: () => update({ range: visibleContext }),
  };
}
export type DcaWorkspace = ReturnType<typeof useDcaWorkspace>;
