"use client";

import { useEffect, useEffectEvent, useRef, useState } from "react";
import type { KlineVisibleDateRange } from "@/lib/kline-chart-model";
import { DEFAULT_DCA_PARAMETERS, type DcaParameters } from "@/components/market-data/dca-settings-form";
import { useDcaRolling } from "./use-dca-rolling";
import { useDcaComparison, useDcaDetails } from "./use-dca-comparison";
import {
  createDcaWorkspace,
  openDcaPanel,
  restoreTemporaryHistoryExit,
  selectHistoryChartStrategy,
  selectDcaMode,
  selectDcaInvestmentMode,
  selectDcaStrategy,
  toggleDcaExitOverlay,
  completeDcaRolling,
  applyDcaParameters, applyDcaHandoff, dismissDcaHandoff, setDcaSharedParameters,
  type DcaMode,
  type DcaPanel,
  type DcaTab,
  type DcaWorkspaceState,
  type DcaRecordView,
} from "@/lib/dca-workspace";
import {
  loadSavedDcaParameters,
  loadSavedRollingStartStep,
  saveLastDcaParameters,
  saveRollingStartStep,
} from "@/lib/dca-presets";
import { consumeDcaKlineHandoff } from "@/lib/dca-handoff";
import type { RollingStartStep } from "@/lib/dca-rolling";
import type { DcaTransaction, StrategyKey } from "@/lib/api-types/dca";
import { initialDcaRecordView, revealDcaRecord } from "@/lib/dca-record-navigation";
import type { DcaInvestmentMode } from "@/lib/dca-investment-mode";

/** 每个合约只有一个当前模式；设置、数据和主图共同消费同一份选择。 */
export function useDcaWorkspace({ symbol, visibleRange, enabled, available = true, chartEnabled, fullscreen, initialMode, initialPanel, routeDcaHandoff }: {
  symbol: string; visibleRange: KlineVisibleDateRange | null; enabled: boolean; available?: boolean; chartEnabled: boolean; fullscreen: boolean;
  initialMode?: DcaMode; initialPanel?: DcaPanel | null;
  routeDcaHandoff?: { symbol: string; mode: DcaMode; token: string | null; strategy: StrategyKey | null; startDate: string | null; endDate: string | null } | null;
}) {
  const [states, setStates] = useState<Record<string, DcaWorkspaceState>>({});
  const [scrollPositions] = useState(() => new Map<string, number>());
  const [chartPositions] = useState(() => new Map<string, { timestamp: number; barSpace: number; rightBars: number }>());
  const [defaults, setDefaults] = useState<{ parameters: DcaParameters; startStep: RollingStartStep }>();
  useEffect(() => {
    const frame = requestAnimationFrame(() => setDefaults({ parameters: loadSavedDcaParameters(DEFAULT_DCA_PARAMETERS), startStep: loadSavedRollingStartStep() }));
    return () => cancelAnimationFrame(frame);
  }, []);
  const defaultParams = defaults?.parameters ?? DEFAULT_DCA_PARAMETERS;
  const defaultStartStep = defaults?.startStep ?? "daily";
  const appliedRoute = useRef<string | null>(null);
  const initialOptions = { initialMode, initialPanel: available ? initialPanel : null, initialRollingStartStep: defaultStartStep };
  const state = (available ? states[symbol] : undefined) ?? createDcaWorkspace(defaultParams, initialOptions);
  const updateState = (apply: (previous: DcaWorkspaceState) => DcaWorkspaceState) => setStates((previous) => ({
    ...previous,
    [symbol]: restoreTemporaryHistoryExit(apply(previous[symbol] ?? createDcaWorkspace(defaultParams, initialOptions))),
  }));
  const applyRoute = useEffectEvent((route: NonNullable<typeof routeDcaHandoff>) => {
    const payload = consumeDcaKlineHandoff(route.token, route.symbol);
    updateState(previous => {
      if (payload) return applyDcaHandoff(previous, payload);
      const next = openDcaPanel(previous, "data", { mode: route.mode, strategy: route.strategy ?? undefined });
      return route.mode === "history" && route.startDate && route.endDate && route.startDate <= route.endDate
        ? { ...next, range: { symbol, start_date: route.startDate, end_date: route.endDate } } : next;
    });
    if (route.token) {
      const url = new URL(location.href);
      url.searchParams.delete("dca_handoff");
      window.history.replaceState(null, "", url);
    }
  });
  useEffect(() => {
    if (!available || !defaults || !routeDcaHandoff || routeDcaHandoff.symbol !== symbol) return;
    const { token, ...route } = routeDcaHandoff;
    const key = JSON.stringify(route);
    if (key === appliedRoute.current) return;
    appliedRoute.current = key;
    applyRoute({ ...route, token });
  }, [available, defaults, routeDcaHandoff, symbol]);
  const update = (patch: Partial<DcaWorkspaceState>) => updateState((previous) => ({ ...previous, ...patch }));
  const visibleContext = symbol && visibleRange
    ? { symbol, start_date: visibleRange.startDate.slice(0, 10), end_date: visibleRange.endDate.slice(0, 10) }
    : null;
  const context = state.range ?? visibleContext;
  const awaitingHandoff = Boolean(routeDcaHandoff?.token && routeDcaHandoff.symbol === symbol && !state.handoffNotice);
  const request = context && !awaitingHandoff ? { ...context, ...state.parameters } : null;
  const historyEnabled = available && ((enabled && !state.panel) || (state.mode === "history" && (Boolean(state.panel) || state.showTrades)));
  const historyDetailsEnabled = available && state.mode === "history" && (state.showTrades || Boolean(state.panel));
  const comparison = useDcaComparison(request, historyEnabled);
  const details = useDcaDetails(request && historyDetailsEnabled ? { ...request, strategy: state.strategy } : null);
  const selectedStrategy = state.mode === "rolling" ? state.rolling.strategy : state.strategy;
  const exitContext = state.mode === "rolling" ? visibleContext : context;
  const exitParameters = state.mode === "rolling" ? state.rolling.parameters : state.parameters;
  const exitVisible = state.exitOverlay[state.mode];
  const exitEnabled = available && chartEnabled && exitVisible;
  const reuseExitDetails = historyDetailsEnabled;
  const exitResource = useDcaDetails(exitEnabled && !reuseExitDetails && exitContext
    ? { ...exitContext, ...exitParameters, strategy: selectedStrategy } : null);
  const openPanel = (panel: DcaPanel, options: { mode?: DcaMode; strategy?: StrategyKey; tab?: DcaTab } = {}) =>
    updateState((previous) => openDcaPanel(previous, panel, options));
  const setMode = (mode: DcaMode) => updateState((previous) => selectDcaMode(previous, mode));
  const rolling = useDcaRolling(symbol, state.rolling.parameters, state.rolling.startStep, available && state.rolling.activated && !awaitingHandoff, (completedSymbol) => {
    setStates((previous) => ({
      ...previous,
      [completedSymbol]: completeDcaRolling(previous[completedSymbol] ?? createDcaWorkspace(defaultParams, initialOptions)),
    }));
  });
  const closePanel = () => update({ panel: null, expanded: false });
  // 参数与日期范围都是结果身份的一部分，阅读状态不能串到另一份结果。
  const sourceKey = (mode: DcaMode = state.mode) => mode === "rolling"
    ? JSON.stringify([symbol, mode, state.rolling.parameters, state.rolling.startStep])
    : JSON.stringify([symbol, mode, request, state.strategy]);
  const recordView = (mode: DcaMode) => state.records[sourceKey(mode)] ?? initialDcaRecordView();
  const updateRecordView = (mode: DcaMode, patch: Partial<DcaRecordView>) => updateState((previous) => ({
    ...previous,
    records: { ...previous.records, [sourceKey(mode)]: { ...(previous.records[sourceKey(mode)] ?? initialDcaRecordView()), ...patch } },
  }));
  const openTradeRecord = (row: DcaTransaction) => updateState((previous) => {
    const next = openDcaPanel(previous, "data", { tab: "transactions" });
    return {
      ...next,
      range: previous.mode === "history" ? previous.range ?? visibleContext : previous.range,
      records: { ...next.records, [sourceKey()]: revealDcaRecord(details.data?.transactions ?? [], row.sequence, recordView(state.mode)) },
    };
  });
  const locateTrade = (row: DcaTransaction) => updateState((previous) => ({
    ...previous,
    showTrades: previous.mode === "history" ? true : previous.showTrades,
    range: previous.mode === "history" ? previous.range ?? visibleContext : previous.range,
    panel: window.matchMedia("(max-width: 1180px)").matches || previous.expanded || fullscreen ? null : previous.panel,
    expanded: false,
    focus: { source: sourceKey(), date: row.trade_date, sequence: row.sequence, token: (previous.focus?.token ?? 0) + 1 },
  }));
  return {
    symbol, state, update, updateState, scrollPositions, chartPositions, sourceKey, recordView, updateRecordView, openTradeRecord, locateTrade,
    assetPage: (mode: DcaMode) => state.assetPages[sourceKey(mode)] ?? 1,
    setAssetPage: (mode: DcaMode, page: number) => updateState((previous) => ({
      ...previous,
      assetPages: { ...previous.assetPages, [sourceKey(mode)]: page },
    })),
    mode: state.mode, setMode, openPanel, closePanel,
    investmentMode: (state.mode === "history" ? state.parameters : state.rolling.parameters).investment_mode,
    setInvestmentMode: (mode: DcaInvestmentMode) => updateState((previous) => selectDcaInvestmentMode(previous, mode)),
    rollingWorkspace: {
      ...rolling,
      parameters: state.rolling.parameters,
      monthsOverride: state.rolling.monthsOverride,
      startStep: state.rolling.startStep,
      setStartStep: (startStep: RollingStartStep) => {
        saveRollingStartStep(startStep);
        updateState((previous) => ({ ...previous, rolling: { ...previous.rolling, startStep } }));
      },
      draft: state.rolling.draft,
      setDraft: (draft: DcaParameters | null) => updateState((previous) => ({ ...previous, rolling: { ...previous.rolling, draft } })),
      setParameters: (parameters: DcaParameters) => {
        saveLastDcaParameters(parameters);
        updateState((previous) => applyDcaParameters(previous, parameters, "rolling"));
      },
    },
    panelOpen: Boolean(state.panel), panelView: state.panel,
    chartStrategy: state.mode === "history" && state.showTrades ? state.strategy : null,
    selectedStrategy,
    setSelectedStrategy: (strategy: StrategyKey) => updateState((previous) => selectDcaStrategy(previous, strategy, previous.mode)),
    showTrades: state.showTrades,
    toggleTrades: () => update({ showTrades: !state.showTrades }),
    chartDetails: details,
    parameters: state.parameters,
    setParameters: (parameters: DcaParameters) => {
      saveLastDcaParameters(parameters);
      updateState(previous => applyDcaParameters(previous, parameters, "history"));
    },
    setSharedParameters: (shared: boolean) => updateState(previous => setDcaSharedParameters(previous, shared)),
    dismissHandoff: (restore: boolean) => updateState(previous => dismissDcaHandoff(previous, restore)),
    setRollingMonths: (monthsOverride: number) => updateState(previous => ({ ...previous, rolling: { ...previous.rolling, monthsOverride } })),
    strategy: state.strategy,
    setStrategy: (strategy: StrategyKey) => updateState((previous) => ({ ...selectDcaStrategy(previous, strategy, "history"), mode: "history" })),
    selectHistoryChartStrategy: (strategy: StrategyKey) => updateState((previous) => selectHistoryChartStrategy(previous, strategy)),
    exitOverlay: {
      visible: exitVisible, strategy: selectedStrategy, enabled: exitEnabled, parameters: exitParameters, context: exitContext,
      resource: reuseExitDetails ? details : exitResource,
      toggle: () => updateState(toggleDcaExitOverlay),
    },
    context, visibleContext, request, comparison, details, pinned: Boolean(state.range), chartEnabled,
    togglePinned: () => update({ range: state.range ? null : context }),
    adoptVisibleRange: () => update({ range: visibleContext }),
    jumpToHistoryRange: (start_date: string, end_date: string, strategy?: StrategyKey, parameters?: DcaParameters) => updateState((previous) => ({
      ...openDcaPanel(parameters ? applyDcaParameters(previous, parameters, "history") : previous, "data", { mode: "history", strategy: strategy ?? previous.strategy, tab: "overview" }),
      range: { symbol, start_date, end_date },
      historyDraft: null,
      showTrades: true,
      focus: null,
    })),
  };
}
export type DcaWorkspace = ReturnType<typeof useDcaWorkspace>;
