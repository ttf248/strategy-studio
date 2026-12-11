"use client";

import { ToolbarSegment } from "@/components/market-data/toolbar-segment";
import { recommendStrategyFromInterval, EMPTY_PRICE_BARS, EMPTY_KNOWN_INSTRUMENTS, type PriceChartMode, type ViewMode, type IndicatorPresetKey, type SignalPresetKey, VIEW_MODE_SEGMENT_OPTIONS, INDICATOR_PRESETS, INDICATOR_PRESET_OPTIONS, DAILY_SIGNAL_PRESETS, SYNTHETIC_SIGNAL_EDUCATION, normalizeSymbol, areSameStringList, resolveSelectedSignalKeys, resolveMacroKeys, buildMacroSelectionOptions, buildSignalEducation, buildMacroOnlyChartOption } from "@/components/market-data/kline-view-model";

import { IntentLink } from "@/components/intent-link";
import { AreaChartOutlined, BarsOutlined, ReloadOutlined, MoreOutlined, InfoCircleOutlined } from "@ant-design/icons";
import { Button, Empty, Select, Skeleton } from "antd";
import { useKlineRoute, useKlineRouteSync } from "./use-kline-route";
import { useKlineResources, useKlineMacroPoints } from "./use-kline-resources";
import { useCallback, useEffect, useEffectEvent, useMemo, useState } from "react";
import { DCA_MODE_LABELS, openHistoryPanelFromTab, type DcaMode } from "@/lib/dca-workspace";


import type { KlineVisibleDateRange } from "@/lib/kline-chart-model";
import SignalSegmentsPanel, { SignalSegmentsKpiPanel } from "@/components/market-data/signal-segments-panel";
import { PeriodComparisonPanel } from "@/components/market-data/period-comparison-panel";

import { ChartToolSegment, SignalEducationPopoverContent, KlinePopover, KlineDropdown, hasOpenKlinePopup } from "@/components/market-data/kline-toolbar-controls";

import { KlinePanelTabs, KLINE_PANELS } from "@/components/market-data/kline-panel-tabs";
import dynamic from "next/dynamic";
import { useRuntimeCapabilities } from "@/components/runtime-capabilities-context";

const DcaComparisonPanel = dynamic(() => import("@/components/market-data/dca-comparison-panel").then((mod) => mod.DcaComparisonPanel));
import { useKlineSignalSegments } from "@/hooks/use-kline-signal-segments";
import { useDcaWorkspace } from "@/hooks/use-dca-workspace";

import type { MarketDataIndicatorBatchResult, MarketDataIndicatorSeries, MarketDataInstrument, MarketDataSignalBatchResult, MarketDataSignalDefinition, MarketDataSignalSeries } from "@/lib/api-types/market-data";
import { useApiResource } from "@/lib/api-resource";
import { formatDateTime } from "@/lib/page-summary";
import { buildBacktestLaunchHref } from "@/lib/beginner-presets";

const EMPTY_SIGNAL_KEYS: string[] = [];

export function useKlineWorkspace() {
  const { defaultRoute, isModuleEnabled, isModuleExplicit, capabilities } = useRuntimeCapabilities();
  const macroEnabled = isModuleEnabled("macro_data");
  const indicatorsEnabled = isModuleEnabled("indicators");
  const signalsEnabled = isModuleEnabled("signals");
  const dcaEnabled = isModuleEnabled("dca");
  const backtestsEnabled = isModuleEnabled("backtests");
  const { routeQuery, routeSymbol, benchmarkSymbol, routeInterval, routeViewMode: requestedViewMode, routeSignalKeys: requestedSignalKeys, routeFocusDate, routeMacroSelection, routeDcaMode, routeDcaHandoff } = useKlineRoute();

  const routeViewMode = macroEnabled ? requestedViewMode : "price";
  const routeSignalKeys = signalsEnabled ? requestedSignalKeys : EMPTY_SIGNAL_KEYS;
  const blockedMacro = !macroEnabled && requestedViewMode !== "price";
  const blockedSignals = !signalsEnabled && requestedSignalKeys.length > 0;
  const [capabilityNotice] = useState(() => {
    const disabled = [blockedSignals && "信号", blockedMacro && "宏观"].filter(Boolean);
    return disabled.length ? `${disabled.join("与")}模块未启用，已展示价格 K 线${dcaEnabled ? "与定投分析" : ""}。` : "";
  });
  const [symbolInput, setSymbolInput] = useState(routeSymbol);
  const [activeSymbol, setActiveSymbol] = useState(routeSymbol);
  const [selectedInterval, setSelectedInterval] = useState(routeInterval);
  const [priceChartMode, setPriceChartMode] = useState<PriceChartMode>("candlestick");
  const [chosenViewMode, setViewMode] = useState<ViewMode>(routeViewMode);
  const viewMode = macroEnabled ? chosenViewMode : "price";
  const [indicatorPreset, setIndicatorPreset] = useState<IndicatorPresetKey>("none");
  const [selectedSignalKeys, setSelectedSignalKeys] = useState<string[]>(routeSignalKeys);
  const [selectedMacroKeys, setSelectedMacroKeys] = useState<string[]>([]);
  const [macroCatalogRequested, setMacroCatalogRequested] = useState(false);
  const { macroPointSeries, macroLoading, macroError } = useKlineMacroPoints(selectedMacroKeys, viewMode);
  const [focusEventDate, setFocusEventDate] = useState(routeFocusDate);
  const [visibleKlineRange, setVisibleKlineRange] = useState<KlineVisibleDateRange | null>(null);
  const [signalSelectionHydrated, setSignalSelectionHydrated] = useState(routeSignalKeys.length === 0);
  const [macroSelectionHydrated, setMacroSelectionHydrated] = useState(routeMacroSelection.length === 0);
  const [isChartFullscreen, setIsChartFullscreen] = useState(false);
  const [toolbarTarget, setToolbarTarget] = useState<HTMLDivElement | null>(null);
  const [timeRangeTarget, setTimeRangeTarget] = useState<HTMLSpanElement | null>(null);
  const [statusTarget, setStatusTarget] = useState<HTMLDivElement | null>(null);
  const [compactSettings, setCompactSettings] = useState(false);
  const [compactPanel, setCompactPanel] = useState(false);
  const [dataOverlayOpen, setDataOverlayOpen] = useState(false);
  const [dataExpanded, setDataExpanded] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [isDataPanelCollapsed, setIsDataPanelCollapsed] = useState(false);
  const syncPanelLayout = useEffectEvent((compact: boolean) => {
    setCompactPanel(compact);
    if (compact) setDataExpanded(false);
    if (!isChartFullscreen) {
      // 抽屉回到桌面后转为侧栏，不能留下一个让“收起”失效的抽屉标志。
      if (!compact && dataOverlayOpen) setIsDataPanelCollapsed(false);
      setDataOverlayOpen(false);
    }
  });
  useEffect(() => {
    const mobile = window.matchMedia("(max-width: 767px)");
    const tablet = window.matchMedia("(max-width: 1180px)");
    const syncSettings = () => { setCompactSettings(mobile.matches); setSettingsOpen(false); };
    const syncPanel = () => syncPanelLayout(tablet.matches);
    syncSettings(); syncPanel();
    mobile.addEventListener("change", syncSettings); tablet.addEventListener("change", syncPanel);
    return () => { mobile.removeEventListener("change", syncSettings); tablet.removeEventListener("change", syncPanel); };
  }, []);

  const dcaWorkspace = useDcaWorkspace({ symbol: activeSymbol, visibleRange: visibleKlineRange,
    available: dcaEnabled,
    fullscreen: isChartFullscreen,
    enabled: viewMode !== "macro" && (dataOverlayOpen || (!compactPanel && !isDataPanelCollapsed && !isChartFullscreen)),
    chartEnabled: viewMode !== "macro" && selectedInterval === "1d",
    routeDcaHandoff,
    initialMode: routeDcaMode ?? "history",
    initialPanel: routeDcaMode ? (routeDcaMode === "history" ? "data" : "settings") : null });

  const closePricePanel = useEffectEvent(() => dcaWorkspace.closePanel());
  useEffect(() => {
    if (viewMode === "macro") closePricePanel();
  }, [viewMode]);

  useEffect(() => {
    queueMicrotask(() => {
      setSymbolInput(routeSymbol);
      setActiveSymbol(routeSymbol);
      setVisibleKlineRange(null);
    });
  }, [routeSymbol]);

  useEffect(() => {
    queueMicrotask(() => {
      setVisibleKlineRange(null);
    });
  }, [selectedInterval]);

  useEffect(() => {
    queueMicrotask(() => {
      setViewMode(routeViewMode);
    });
  }, [routeViewMode]);

  useEffect(() => {
    queueMicrotask(() => {
      setFocusEventDate(routeFocusDate);
    });
  }, [routeFocusDate]);

  useEffect(() => {
    queueMicrotask(() => {
      setSignalSelectionHydrated(routeSignalKeys.length === 0);
    });
  }, [routeSignalKeys]);

  // 页内全屏占满浏览器视口，退出后恢复页面滚动和原有侧栏状态。
  useEffect(() => {
    if (!isChartFullscreen) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !event.defaultPrevented && !dcaWorkspace.panelOpen && !dataOverlayOpen && !settingsOpen
        && !(event.target instanceof HTMLSelectElement)
        && !hasOpenKlinePopup()) {
        setIsChartFullscreen(false);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [isChartFullscreen, dcaWorkspace.panelOpen, dataOverlayOpen, settingsOpen]);
  useEffect(() => {
    if (!isChartFullscreen) return;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => { document.body.style.overflow = previousOverflow; };
  }, [isChartFullscreen]);


  const { klineContextResource, macroWorkspaceResource, researchCatalogResource, barsResource, barLimit } = useKlineResources({
    activeSymbol, selectedInterval, viewMode,
    loadMacroCatalog: macroEnabled && Boolean(macroCatalogRequested || viewMode !== "price" || routeMacroSelection.length > 0 || selectedMacroKeys.length > 0),
    loadResearchCatalog: signalsEnabled && Boolean(activeSymbol && viewMode !== "macro"),
  });
  const knownInstruments = useMemo<MarketDataInstrument[]>(() => {
    const summary = klineContextResource.data?.chart_summary;
    return summary ? [{ symbol: summary.symbol, name: summary.instrument_name, exchange: summary.exchange,
      intervals: summary.intervals.map((item) => item.interval), last_end_time: summary.latest_bar_time ?? "" }] : EMPTY_KNOWN_INSTRUMENTS;
  }, [klineContextResource.data]);
  const macroCatalog = useMemo(() => macroWorkspaceResource.data?.series ?? [], [macroWorkspaceResource.data]);
  const macroSelectionOptions = useMemo(() => buildMacroSelectionOptions(macroCatalog), [macroCatalog]);
  // 把 macroCatalog 系列键 -> code 的查表从 N×.find() 换成 Map 预收：
  // 原来 selectedMacroKeys.length × macroCatalog.length 次严格相等比较，
  // 现在 selectedMacroKeys.length 次 Map.get。macroCatalog 重算时也只 build 一次 Map。
  const macroCodeByKey = useMemo(() => {
    const byKey = new Map<string, string>();
    for (const series of macroCatalog) byKey.set(series.series_key, series.series_code);
    return byKey;
  }, [macroCatalog]);
  const selectedMacroCodes = useMemo(
    () =>
      selectedMacroKeys
        .map((item) => macroCodeByKey.get(item) ?? "")
        .filter(Boolean),
    [macroCodeByKey, selectedMacroKeys],
  );

  useEffect(() => {
    if (macroCatalog.length === 0) return;
    const resolvedKeys = resolveMacroKeys(routeMacroSelection, macroCatalog);
    queueMicrotask(() => {
      setSelectedMacroKeys((current) => (areSameStringList(current, resolvedKeys) ? current : resolvedKeys));
      setMacroSelectionHydrated((current) => (current ? current : true));
    });
  }, [macroCatalog, routeMacroSelection]);

  const summary = klineContextResource.data?.chart_summary ?? null;
  const summaryError = klineContextResource.error;

  // 把 availableIntervals (Set) + intervalToolbarOptions ({key,label}[]) 合并到一次 for-of：
  // 原写法 2 个 useMemo 各跑一遍 .map() / Set 构造 + 2 次 React 调度对比；
  // 现在 1 遍循环 + 1 次 useMemo 调度。summary.intervals 引用稳定时两个引用都不变。
  const { availableIntervals, intervalToolbarOptions } = useMemo(() => {
    const intervals = summary?.intervals ?? [];
    const intervalSet = new Set<string>();
    const options: Array<{ key: string; label: string }> = [];
    for (const item of intervals) {
      intervalSet.add(item.interval);
      options.push({ key: item.interval, label: item.interval });
    }
    return { availableIntervals: intervalSet, intervalToolbarOptions: options };
  }, [summary?.intervals]);
  const resolvedInterval = !summary
    ? selectedInterval
    : selectedInterval && availableIntervals.has(selectedInterval)
      ? selectedInterval
      : routeInterval && availableIntervals.has(routeInterval)
        ? routeInterval
        : summary.default_interval;

  useEffect(() => {
    if (resolvedInterval && resolvedInterval !== selectedInterval) {
      queueMicrotask(() => {
        setSelectedInterval(resolvedInterval);
      });
    }
  }, [resolvedInterval, selectedInterval]);

  const bars = barsResource.data ?? EMPTY_PRICE_BARS;

  const signalCatalogData = useMemo(
    () => researchCatalogResource.data?.signals ?? [],
    [researchCatalogResource.data?.signals],
  );
  // 共享信号定义索引，供唯一的选择入口和说明浮层使用。
  const { signalCatalogByKey, signalCatalogKeyList, signalCatalogKeys } = useMemo(() => {
    const byKey = new Map<string, MarketDataSignalDefinition>();
    const keyList: string[] = [];
    for (const item of signalCatalogData) {
      byKey.set(item.key, item);
      keyList.push(item.key);
    }
    return {
      signalCatalogByKey: byKey,
      signalCatalogKeyList: keyList,
      signalCatalogKeys: new Set(keyList),
    };
  }, [signalCatalogData]);
  const availableSignalPresets = useMemo(
    () =>
      DAILY_SIGNAL_PRESETS.filter((preset) => {
        if (preset.key === "none" || preset.key === "all_signals" || preset.key === "custom_multi") return true;
        return preset.signals.every((signalKey) => signalCatalogKeys.has(signalKey));
      }),
    [signalCatalogKeys],
  );
  const resolvedSelectedSignalKeys = useMemo(
    () => resolveSelectedSignalKeys(selectedSignalKeys, signalCatalogData),
    [selectedSignalKeys, signalCatalogData],
  );
  const resolvedSignalPreset = useMemo<SignalPresetKey>(() => {
    if (resolvedSelectedSignalKeys.length === 0) return "none";
    if (
      signalCatalogKeyList.length > 0
      && resolvedSelectedSignalKeys.length === signalCatalogKeyList.length
      && areSameStringList(resolvedSelectedSignalKeys, signalCatalogKeyList)
    ) {
      return "all_signals";
    }
    const matchedSinglePreset = availableSignalPresets.find(
      (preset) => preset.signals.length === 1
        && resolvedSelectedSignalKeys.length === 1
        && preset.signals[0] === resolvedSelectedSignalKeys[0],
    );
    return matchedSinglePreset?.key ?? "custom_multi";
  }, [availableSignalPresets, resolvedSelectedSignalKeys, signalCatalogKeyList]);
  const signalToolbarOptions = useMemo(
    () =>
      availableSignalPresets.map((item) => ({
        key: item.key,
        label: item.label,
        disabled: Boolean(item.dailyOnly && selectedInterval !== "1d"),
        education: SYNTHETIC_SIGNAL_EDUCATION[item.key] ?? buildSignalEducation(signalCatalogByKey.get(item.signals[0] ?? "")),
      })),
    [availableSignalPresets, selectedInterval, signalCatalogByKey],
  );
  const signalSelectionOptions = useMemo(
    () =>
      signalCatalogData.map((item) => ({
        label: item.display_name,
        value: item.key,
      })),
    [signalCatalogData],
  );

  useEffect(() => {
    if (selectedInterval !== "1d" || viewMode === "macro") {
      if (!signalSelectionHydrated) {
        queueMicrotask(() => {
          setSignalSelectionHydrated(true);
        });
      }
      return;
    }
    if (signalCatalogData.length === 0) return;
    const resolvedRouteKeys = resolveSelectedSignalKeys(routeSignalKeys, signalCatalogData);
    queueMicrotask(() => {
      setSelectedSignalKeys((current) => (areSameStringList(current, resolvedRouteKeys) ? current : resolvedRouteKeys));
      setSignalSelectionHydrated(true);
    });
  }, [routeSignalKeys, selectedInterval, signalCatalogData, signalSelectionHydrated, viewMode]);
  const activeIndicatorKeys = useMemo(
    () => !indicatorsEnabled || viewMode === "macro"
      ? []
      : INDICATOR_PRESETS.find((item) => item.key === indicatorPreset)?.indicators ?? [],
    [indicatorPreset, indicatorsEnabled, viewMode],
  );
  const activeSignalKeys = useMemo(
    () => {
      if (!signalsEnabled || viewMode === "macro" || selectedInterval !== "1d") return [];
      return resolvedSelectedSignalKeys;
    },
    [resolvedSelectedSignalKeys, selectedInterval, signalsEnabled, viewMode],
  );
  const segmentSignalKeys = useMemo(
    () => {
      if (viewMode === "macro" || selectedInterval !== "1d" || activeSignalKeys.length === 0) return [];
      return [...activeSignalKeys];
    },
    [activeSignalKeys, selectedInterval, viewMode],
  );
  const signalSegmentsResource = useKlineSignalSegments(activeSymbol, segmentSignalKeys, benchmarkSymbol);
  const indicatorBody = JSON.stringify({
    symbol: activeSymbol, interval: selectedInterval,
    indicators: activeIndicatorKeys.map((indicator_key) => ({ indicator_key })), limit: barLimit,
  });
  const signalBody = JSON.stringify({
    symbol: activeSymbol, interval: selectedInterval,
    signals: activeSignalKeys.map((signal_key) => ({ signal_key })), limit: barLimit,
  });
  const indicatorRequest = useMemo(() => ({ method: "POST", body: indicatorBody }), [indicatorBody]);
  const signalRequest = useMemo(() => ({ method: "POST", body: signalBody }), [signalBody]);
  const indicatorResource = useApiResource<MarketDataIndicatorBatchResult>(
    `kline-indicators:${indicatorBody}`, "/api/market-data/indicators/batch",
    { enabled: Boolean(activeSymbol && selectedInterval && activeIndicatorKeys.length), requestInit: indicatorRequest },
  );
  const signalResource = useApiResource<MarketDataSignalBatchResult>(
    `kline-signals:${signalBody}`, "/api/market-data/signals/batch",
    { enabled: Boolean(activeSymbol && selectedInterval && activeSignalKeys.length), requestInit: signalRequest },
  );
  const indicatorSeries = useMemo<Record<string, MarketDataIndicatorSeries>>(
    () => Object.fromEntries((indicatorResource.data?.series ?? []).map((series) => [series.indicator_key, series])),
    [indicatorResource.data],
  );
  const signalSeries = useMemo<Record<string, MarketDataSignalSeries>>(
    () => Object.fromEntries((signalResource.data?.series ?? []).map((series) => [series.signal_key, series])),
    [signalResource.data],
  );
  const indicatorError = indicatorResource.error;
  const indicatorLoading = indicatorResource.loading;
  const signalError = signalResource.error;
  const signalLoading = signalResource.loading;


  useKlineRouteSync(routeQuery, { activeSymbol, benchmarkSymbol, selectedInterval, viewMode, focusEventDate,
    signalSelectionHydrated, routeSignalKeys,
    resolvedSelectedSignalKeys: signalsEnabled ? resolvedSelectedSignalKeys : EMPTY_SIGNAL_KEYS,
    macroSelectionHydrated: !macroEnabled || macroSelectionHydrated,
    routeMacroSelection: macroEnabled ? routeMacroSelection : [],
    selectedMacroCodes: macroEnabled ? selectedMacroCodes : [],
  });

  const displayedBars = bars;
  const displayedBarTimes = useMemo(() => new Set(displayedBars.map((item) => item.bar_time)), [displayedBars]);
  // 把 displayedIndicators (Record<key, MarketDataIndicatorSeries>) +
  // displayedSignals (Record<key, MarketDataSignalSeries>) 合并到 1 个 useMemo：
  // 两个 Record 都从 indicatorSeries / signalSeries 派生并按 displayedBarTimes 过滤 points。
  // 合并后 deps 是 [displayedBarTimes, indicatorSeries, signalSeries]，
  // 任一上游变就重算两路。原来的 2 个 useMemo + 2 次 React 调度对比现在变成 1 次。
  const { displayedIndicators, displayedSignals } = useMemo(() => {
    const indicators: Record<string, MarketDataIndicatorSeries> = {};
    for (const [key, series] of Object.entries(indicatorSeries)) {
      indicators[key] = {
        ...series,
        points: series.points.filter((item) => displayedBarTimes.has(item.bar_time)),
      };
    }
    const signals: Record<string, MarketDataSignalSeries> = {};
    for (const [key, series] of Object.entries(signalSeries)) {
      signals[key] = {
        ...series,
        series: series.series.map((line) => ({
          ...line,
          points: line.points.filter((item) => displayedBarTimes.has(item.bar_time)),
        })),
        events: series.events.filter((item) => displayedBarTimes.has(item.bar_time)),
      };
    }
    return { displayedIndicators: indicators, displayedSignals: signals };
  }, [displayedBarTimes, indicatorSeries, signalSeries]);
  const displayedMacroSeries = macroPointSeries;
  const latestMacroDate = displayedMacroSeries.flatMap((series) => series.points.map((item) => item.data_date)).sort().at(-1) ?? "";
  const latestBar = displayedBars.at(-1) ?? null;

  const commitSymbol = (symbol: string, interval?: string) => {
    const normalizedSymbol = normalizeSymbol(symbol);
    if (!normalizedSymbol) return;
    setSymbolInput(normalizedSymbol);
    setActiveSymbol(normalizedSymbol);
    setFocusEventDate("");
    if (interval) {
      setSelectedInterval(interval);
    } else if (!selectedInterval) {
      setSelectedInterval("");
    }
  };

  // 周期按钮同步切换：图表组件 K 线实例的 key 只跟 activeSymbol 走，
  // 周期变化通过 KlineTradingChart 内部的 useEffect + applyNewData 增量更新，
  // 不再重挂载 KLineCharts 实例，因此 click 事件不会被按钮卸载打断。
  // 信号 keys 在非 1d 时清空（信号仅日 K 有效）。
  const commitIntervalChange = useCallback((next: string) => {
    setSelectedInterval(next);
    setFocusEventDate("");
    if (next !== "1d") setSelectedSignalKeys([]);
  }, []);
  const refreshAll = async () => {
    await Promise.all([
      klineContextResource.refresh(),
      barsResource.refresh(),
      researchCatalogResource.refresh(),
      macroWorkspaceResource.refresh(),
      indicatorResource.refresh(),
      signalResource.refresh(),
      signalSegmentsResource.refresh(),
    ]);
  };

  const macroChartOption = useMemo(
    () => (viewMode === "macro" ? buildMacroOnlyChartOption(displayedMacroSeries) : null),
    [displayedMacroSeries, viewMode],
  );

  const contentError = [
    summaryError,
    barsResource.error,
    researchCatalogResource.error,
    indicatorError,
    signalError,
    macroWorkspaceResource.error,
    macroError,
  ].filter(Boolean).join("；") || null;

  const focusStamp = viewMode === "macro"
    ? latestMacroDate
      ? `最新数据日 ${latestMacroDate.slice(0, 10)}`
      : "等待宏观点位"
    : latestBar
      ? `最近价格 ${formatDateTime(latestBar.bar_time)}`
      : activeSymbol
        ? "等待价格序列"
        : "先选研究对象";

  // 稳定 handleViewModeChange 引用：让 ToolbarSegment (React.memo) 在父级
  // 其它 state 变化 (zoom / pan / 切换周期 / API 刷新) 时跳过整个函数体。
  // 接受 string 入参 (而非 ViewMode) 是为了让 ToolbarSegment 的 onChange
  // 签名能直接复用，避免在 JSX 里再包一层 inline (next) => handleViewModeChange(next as ViewMode)
  // 每次 render 都新建的箭头函数。
  const handleViewModeChange = useCallback((next: string) => {
    setViewMode(next as ViewMode);
  }, []);

  function handleMacroSelectionChange(values: string[]) {
    const nextValues = values.slice(0, 3);
    setSelectedMacroKeys((current) => (areSameStringList(current, nextValues) ? current : nextValues));
    setMacroSelectionHydrated(true);
    if (nextValues.length === 0) {
      if (viewMode === "overlay" && activeSymbol) {
        setViewMode("price");
      }
      return;
    }
    if (viewMode === "price") {
      setViewMode(activeSymbol ? "overlay" : "macro");
    }
  }

  function handleSignalSelectionChange(values: string[]) {
    const resolvedKeys = resolveSelectedSignalKeys(values, signalCatalogData);
    setSelectedSignalKeys((current) => (areSameStringList(current, resolvedKeys) ? current : resolvedKeys));
    setSignalSelectionHydrated(true);
    setFocusEventDate("");
    if (resolvedKeys.length > 0) {
      if (viewMode === "macro" && activeSymbol) {
        setViewMode("price");
      }
    }
  }

  const signalEducation = signalToolbarOptions.find((item) => item.key === resolvedSignalPreset)?.education;
  const dataPanelVisible = !dcaWorkspace.panelOpen && (dataOverlayOpen || (!compactPanel && !isDataPanelCollapsed && !isChartFullscreen));
  const [lastPanel, setLastPanel] = useState<"data" | DcaMode>("data");
  useEffect(() => {
    const visiblePanel = dcaWorkspace.panelOpen ? dcaWorkspace.mode : dataPanelVisible ? "data" : null;
    let active = true;
    if (visiblePanel) queueMicrotask(() => { if (active) setLastPanel(visiblePanel); });
    return () => { active = false; };
  }, [dcaWorkspace.panelOpen, dcaWorkspace.mode, dataPanelVisible]);
  const showDataPanel = () => {
    dcaWorkspace.closePanel();
    setSettingsOpen(false);
    if (compactPanel || isChartFullscreen) setDataOverlayOpen(true);
    else { setDataOverlayOpen(false); setIsDataPanelCollapsed(false); }
  };
  const showResearchPanel = (mode: DcaMode) => {
    setSettingsOpen(false);
    setDataOverlayOpen(false);
    setDataExpanded(false);
    if (mode === "history") dcaWorkspace.updateState(openHistoryPanelFromTab);
    else dcaWorkspace.openPanel(dcaWorkspace.state.panels[mode], { mode });
    if (mode === "rolling" && selectedInterval !== "1d") commitIntervalChange("1d");
  };
  const closeResearchPanel = () => {
    dcaWorkspace.closePanel();
    setDataOverlayOpen(false);
    setIsDataPanelCollapsed(true);
  };
  const panelTitle = dcaWorkspace.panelOpen ? DCA_MODE_LABELS[dcaWorkspace.mode] : dataPanelVisible || !dcaEnabled || lastPanel === "data" || viewMode === "macro" ? "研究数据" : DCA_MODE_LABELS[lastPanel];
  const panelNavigation = <KlinePanelTabs showDca={dcaEnabled} selected={dcaWorkspace.panelOpen ? dcaWorkspace.mode : "data"}
    expanded={dcaWorkspace.panelOpen ? dcaWorkspace.state.expanded : dataExpanded}
    onToggleExpand={!compactPanel && !isChartFullscreen ? () => {
      if (dcaWorkspace.panelOpen) dcaWorkspace.update({ expanded: !dcaWorkspace.state.expanded });
      else { setDataExpanded(value => !value); setDataOverlayOpen(false); }
    } : undefined}
    disabled={KLINE_PANELS.filter(panel => panel.key !== "data" && (viewMode === "macro" || !activeSymbol || (panel.key === "history" && !dcaWorkspace.context))).map(panel => panel.key)}
    onSelect={key => {
      // 标题切换只更换内容，沿用当前面板的大屏阅读状态。
      const expanded = dcaWorkspace.panelOpen ? dcaWorkspace.state.expanded : dataExpanded;
      if (key === "data") {
        showDataPanel();
        setDataExpanded(expanded);
      } else {
        showResearchPanel(key);
        dcaWorkspace.update({ expanded });
      }
    }} />;
  const refreshButton = <Button size="small" icon={<ReloadOutlined />} aria-label="刷新" title="刷新行情数据"
    loading={klineContextResource.validating || barsResource.validating || indicatorLoading || signalLoading || macroLoading} onClick={() => void refreshAll()} />;
  const returnRoute = isModuleExplicit("market_data") || defaultRoute === "/market-data/kline" ? "/market-data" : defaultRoute;
  const returnLabel = returnRoute === "/market-data" ? "返回数据页" :
    `返回${capabilities.navigation.find((item) => item.key === returnRoute)?.label ?? "工作台"}`;
  const contextActions = <div className="kline-context-actions">
              {backtestsEnabled && activeSymbol && <IntentLink href={buildBacktestLaunchHref({ symbol: activeSymbol, interval: selectedInterval || undefined, strategyKind: recommendStrategyFromInterval(selectedInterval) })}><Button size="small" type="primary" icon={<BarsOutlined />} title="用当前合约回测">回测</Button></IntentLink>}
              <span className="kline-wide-action">{refreshButton}</span>
              <IntentLink className="kline-wide-action" href={returnRoute}><Button size="small" icon={<AreaChartOutlined />}>{returnLabel}</Button></IntentLink>
              <KlineDropdown trigger={["click"]} menu={{ items: [{ key: "refresh", label: "刷新行情", onClick: () => void refreshAll() }, { key: "back", label: <IntentLink href={returnRoute}>{returnLabel}</IntentLink> }] }}>
                <Button className="kline-overflow-action" size="small" icon={<MoreOutlined />} aria-label="更多操作" />
              </KlineDropdown>
            </div>;
  const advancedSettings = <div className="kline-context-settings">
    {macroEnabled && <ToolbarSegment label="" hideLabel options={VIEW_MODE_SEGMENT_OPTIONS} value={viewMode} onChange={handleViewModeChange} />}
    {viewMode !== "price" && <Select className="kline-macro-select" aria-label="宏观图层" size="small" mode="multiple" allowClear maxTagCount={1}
      value={selectedMacroKeys} options={macroSelectionOptions} onChange={handleMacroSelectionChange}
      onOpenChange={(open) => { if (open) setMacroCatalogRequested(true); }} placeholder="宏观图层（汇率/国债）" />}
    {viewMode !== "macro" && <>
      <ChartToolSegment label="图形" options={[{ key: "candlestick", label: "K线" }, { key: "line", label: "收盘线" }]} value={priceChartMode} onChange={setPriceChartMode} />
      {indicatorsEnabled && <ChartToolSegment label="指标" options={INDICATOR_PRESET_OPTIONS} value={indicatorPreset} onChange={setIndicatorPreset} />}
      {signalsEnabled && <div className="kline-signal-selector" data-testid="kline-chart-信号-select">
        <Select aria-label="信号选择" size="small" mode="multiple" allowClear maxTagCount={1}
          value={resolvedSelectedSignalKeys} options={signalSelectionOptions} onChange={handleSignalSelectionChange}
          placeholder={selectedInterval === "1d" ? "研究信号" : "信号仅支持日 K"}
          disabled={selectedInterval !== "1d" || signalSelectionOptions.length === 0}
          popupRender={(menu) => <>{menu}<div className="kline-select-footer"><Button size="small" type="text" onClick={() => handleSignalSelectionChange(signalCatalogKeyList)}>选择全部</Button><Button size="small" type="text" onClick={() => handleSignalSelectionChange([])}>清空信号</Button></div></>} />
        <KlinePopover trigger={["click"]} placement="bottomRight" content={<div><div ref={setStatusTarget} />{signalEducation && <SignalEducationPopoverContent education={signalEducation} />}</div>}>
          <Button size="small" type="text" icon={<InfoCircleOutlined />} aria-label="查看信号说明与数量" title="信号说明与买卖点数量" />
        </KlinePopover>
      </div>}
    </>}
    {compactSettings && contextActions}
  </div>;
  const chartPlaceholder = klineContextResource.loading && !summary && viewMode !== "macro"
    ? <section className="section-card kline-state-card"><div className="kline-state-skeleton"><Skeleton active paragraph={{ rows: 6 }} /></div></section>
    : viewMode !== "macro" && !activeSymbol
    ? <section className="section-card kline-state-card"><Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="先输入一个已入库合约，或从搜索结果直接跳转过来。" className="kline-state-empty" /></section>
    : viewMode !== "macro" && !summary
    ? <section className="section-card kline-state-card"><Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={`${activeSymbol} 暂无可展示的价格数据。`} className="kline-state-empty" /></section>
    : viewMode !== "price" && selectedMacroKeys.length === 0
    ? <section className="section-card kline-state-card"><Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="先选择至少一条宏观序列，再切换到宏观或叠加视图。" className="kline-state-empty" /></section>
    : null;
  const signalsActive = segmentSignalKeys.length > 0;
  const sidebarContent = <>
    <section className="kline-side-panel kline-side-panel-signal-overview">
      {viewMode !== "macro" && <PeriodComparisonPanel symbol={activeSymbol} benchmarkSymbol={benchmarkSymbol} range={visibleKlineRange} enabled={dataPanelVisible}
        onBenchmarkChange={(symbol) => { const next = new URL(window.location.href); next.searchParams.set("benchmark_symbol", symbol); window.history.replaceState(null, "", `${next.pathname}${next.search}`); }} />}
      {signalsEnabled && <div className={`kline-signal-statistics${signalsActive ? "" : " is-idle"}`}>
        <header className="kline-side-head">
          <span>信号统计</span>
          <strong>{signalsActive ? "全历史与可视范围" : "未启用"}</strong>
        </header>
        {signalsActive
          ? <SignalSegmentsKpiPanel symbol={activeSymbol} resource={signalSegmentsResource} enabled={dataPanelVisible} signalKeys={segmentSignalKeys} visibleRange={visibleKlineRange} />
          : <p className="kline-signal-idle-hint">在上方「研究信号」选择信号后，展示区间胜率与全历史信号段（基准 {benchmarkSymbol}）。</p>}
      </div>}
    </section>
    {dcaEnabled && viewMode !== "macro" && <DcaComparisonPanel workspace={dcaWorkspace} presentation={dataExpanded ? "expanded" : "sidebar"} />}
    {signalsActive && (
      <section className="section-card kline-bottom-drawer kline-side-bottom-drawer">
        <header className="kline-side-head"><span>全历史信号段</span><small>基准：{benchmarkSymbol}</small></header>
        <SignalSegmentsPanel symbol={activeSymbol} resource={signalSegmentsResource} />
      </section>
    )}
  </>;
  return {
    dcaEnabled,
    capabilityNotice,
    isChartFullscreen,
    contentError,
    refreshAll,
    summary,
    activeSymbol,
    focusStamp,
    symbolInput,
    setSymbolInput,
    commitSymbol,
    knownInstruments,
    viewMode,
    intervalToolbarOptions,
    selectedInterval,
    commitIntervalChange,
    compactSettings,
    settingsOpen,
    setSettingsOpen,
    advancedSettings,
    contextActions,
    setToolbarTarget,
    setTimeRangeTarget,
    dcaWorkspace,
    dataPanelVisible,
    panelTitle,
    closeResearchPanel,
    setDataOverlayOpen,
    setDataExpanded,
    setIsDataPanelCollapsed,
    lastPanel,
    showResearchPanel,
    showDataPanel,
    setIsChartFullscreen,
    klineContextResource,
    compactPanel,
    chartPlaceholder,
    macroChartOption,
    displayedBars,
    toolbarTarget,
    timeRangeTarget,
    statusTarget,
    displayedIndicators,
    priceChartMode,
    indicatorPreset: indicatorsEnabled ? indicatorPreset : "none" as const,
    resolvedSignalPreset: signalsEnabled ? resolvedSignalPreset : "none" as const,
    activeSignalKeys,
    displayedSignals,
    signalSegmentsResource,
    focusEventDate,
    setVisibleKlineRange,
    dataExpanded,
    panelNavigation,
    dataOverlayOpen,
    sidebarContent,
  };
}
