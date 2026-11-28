"use client";

import { useEffect, useMemo } from "react";
import { useSearchParams } from "next/navigation";
import { normalizeSymbol, normalizeViewMode, parseRouteSignalKeys, normalizeFocusDate, parseMacroRoute, type ViewMode } from "./kline-view-model";

/** URL 输入只在对应参数变化时重新解析，避免其他参数回写重置用户选择。 */
export function useKlineRoute() {
  const parameters = useSearchParams();
  const signal = parameters.get("signal_key") || "";
  const macro = parameters.get("macro") || "";
  const routeSignalKeys = useMemo(() => parseRouteSignalKeys(signal), [signal]);
  const routeMacroSelection = useMemo(() => parseMacroRoute(macro), [macro]);
  return {
    routeQuery: parameters.toString(),
    routeSymbol: normalizeSymbol(parameters.get("symbol") || ""),
    benchmarkSymbol: normalizeSymbol(parameters.get("benchmark_symbol") || "510300.SS"),
    routeInterval: (parameters.get("interval") || "").trim(),
    routeViewMode: normalizeViewMode(parameters.get("view")),
    routeFocusDate: normalizeFocusDate(parameters.get("event_date") || parameters.get("segment_start")),
    routeSignalKeys, routeMacroSelection,
  };
}

type KlineRouteSelection = {
  activeSymbol: string; benchmarkSymbol: string; selectedInterval: string; viewMode: ViewMode; focusEventDate: string;
  signalSelectionHydrated: boolean; routeSignalKeys: string[]; resolvedSelectedSignalKeys: string[];
  macroSelectionHydrated: boolean; routeMacroSelection: string[]; selectedMacroCodes: string[];
};

export function buildKlineRouteQuery(selection: KlineRouteSelection): string {
  const { activeSymbol, benchmarkSymbol, selectedInterval, viewMode, focusEventDate, signalSelectionHydrated,
    routeSignalKeys, resolvedSelectedSignalKeys, macroSelectionHydrated, routeMacroSelection, selectedMacroCodes } = selection;
  const signal = !signalSelectionHydrated && selectedInterval === "1d" ? routeSignalKeys.join(",") : resolvedSelectedSignalKeys.join(",");
  const query = new URLSearchParams();
  query.set("benchmark_symbol", benchmarkSymbol);
  if (activeSymbol) query.set("symbol", activeSymbol);
  if (selectedInterval) query.set("interval", selectedInterval);
  if (viewMode !== "price") query.set("view", viewMode);
  if (signal) {
    query.set("signal_key", signal);
    if (focusEventDate) query.set("event_date", focusEventDate);
  }
  if (selectedMacroCodes.length > 0) query.set("macro", selectedMacroCodes.join(","));
  else if (!macroSelectionHydrated && routeMacroSelection.length > 0) query.set("macro", routeMacroSelection.join(","));
  return query.toString();
}

export function useKlineRouteSync(routeQuery: string, selection: KlineRouteSelection) {
  const nextQuery = buildKlineRouteQuery(selection);
  useEffect(() => {
    if (nextQuery !== routeQuery) window.history.replaceState(null, "", `/market-data/kline${nextQuery ? `?${nextQuery}` : ""}`);
  }, [nextQuery, routeQuery]);
}
