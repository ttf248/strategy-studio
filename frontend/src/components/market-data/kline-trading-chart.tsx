"use client";

import {
  type KlineTradingIndicatorPreset, type KlineTradingChartMode, type KlineVisibleDateRange, type KlineTradingSignalPreset,
  type PriceOverlayPath, type ChartSignalEvent, type SignalDisplayMarker, type TradeMarkerPopoverContent,
  SIGNAL_META, toTimestamp, clamp, buildSvgPath, formatTooltipDateTime, formatPriceValue, focusDateKey,
  resolveFocusDataIndex, buildIndicatorLayers, buildSignalLines, buildSignalEvents, isBuySignalEvent,
  signalDirection, markerWidth, resolveSignalMarkerColor, buildSignalLegendItems,
} from "@/lib/kline-chart-model";
import { useStudioTheme } from "@/hooks/use-studio-theme";
import { getActiveTheme } from "@/lib/theme-store";
import { resolveThemeValue } from "@/lib/theme";
import { KlinePaneManager, PaneCloseButton, useKlinePaneVisibility } from "./kline-pane-controls";
import { setKlinePanesVisible, type KlinePaneKey, type KlinePaneOption } from "@/lib/kline-pane-visibility";
import { buildChartStyles } from "@/lib/kline-chart-styles";
import { createKlinePriceTicks, formatKlineMagnitude, resolveKlinePricePrecision } from "@/lib/kline-axis";
import { KlineHoverTooltip } from "./kline-hover-tooltip";
import { BackendIndicatorPanel, TradeMarkerPopover } from "./kline-chart-panels";

import { indexKlineBars, indexKlineLines, visibleKlinePoints, type IndexedKlineLine } from "@/lib/kline-chart-index";

import {
  AimOutlined,
  BarChartOutlined,
  BorderOutlined,
  ClearOutlined,
  ColumnHeightOutlined,
  ColumnWidthOutlined,
  LineOutlined,
  ZoomInOutlined,
  ZoomOutOutlined,
} from "@ant-design/icons";
import { Popover } from "antd";
import { KlineDropdown } from "./kline-toolbar-controls";
import { createPortal } from "react-dom";
import { ActionType, DomPosition } from "klinecharts";
import React, { useCallback, useEffect, useMemo, useRef, useState, type PointerEvent, type ReactNode } from "react";
import type { Chart, KLineData, IndicatorCreate } from "klinecharts";
import type { MarketDataIndicatorSeries, MarketDataPriceBar, MarketDataSignalSeries } from "@/lib/api-types/market-data";
import type { RecentSignalSegment } from "@/lib/api-types/signals";
import { KlineSegmentOverlay } from "@/components/market-data/kline-segment-overlay";
import { KlineDcaLayer } from "@/components/market-data/kline-dca-layer";
import { KlineDcaExitLayer } from "@/components/market-data/kline-dca-exit-layer";
import { KlineScenarioBoundary } from "@/components/market-data/kline-scenario-boundary";
import { joinScenarioBars } from "@/lib/dca-scenario-chart";
import type { DcaWorkspace } from "@/hooks/use-dca-workspace";
import { useTradeMarkers, type BacktestTradeMarker } from "@/hooks/use-trade-markers";
import { resolveKlinePriceBounds, resolveSignalMarkerPosition, type KlinePaneBounds } from "@/lib/kline-geometry";
import { configureKlineBarSpace, KLINE_TIME_RANGE_OPTIONS, resolveKlineTimeRange } from "@/lib/kline-time-range";

export type KlineDrawingTool = "cursor" | "boxZoom" | "segment" | "horizontalStraightLine" | "verticalStraightLine";

type ExternalTradeMarker = BacktestTradeMarker;

type KlineTradingChartProps = {
  bars: MarketDataPriceBar[];
  interval: string;
  chartMode: KlineTradingChartMode;
  indicatorPreset: KlineTradingIndicatorPreset;
  signalPreset: KlineTradingSignalPreset;
  activeSignalKeys?: string[];
  indicatorSeries: Record<string, MarketDataIndicatorSeries>;
  signalSeries: Record<string, MarketDataSignalSeries>;
  signalSegments?: RecentSignalSegment[];
  signalSegmentsLoading?: boolean;
  signalSegmentsError?: string | null;
  initialFocusBarTime?: string | null;
  onVisibleRangeChange?: (range: KlineVisibleDateRange | null) => void;
  /**
   * 回测报告的买入 / 卖出点位，经 useTradeMarkers 转成事件后与研究信号共同定位。
   */
  externalTrades?: ExternalTradeMarker[];
  /**
   * 为回测交易点启用包含浮盈、浮亏和收益率的详情浮层。
   */
  enableMarkerPopover?: boolean;
  dcaWorkspace?: DcaWorkspace;
  toolbarTarget?: HTMLElement | null;
  timeRangeTarget?: HTMLElement | null;
  statusTarget?: HTMLElement | null;
};

type KlinechartsModule = typeof import("klinecharts");

const CANDLE_PANE_ID = "candle_pane";
const VOLUME_PANE_ID = "volume_pane";
const PRICE_SCALE_INDICATOR = "STUDIO_PRICE_SCALE";
const PRICE_AXIS = "STUDIO_PRICE_AXIS";
const VOLUME_INDICATOR: IndicatorCreate = {
  name: "VOL",
  createTooltipDataSource: ({ crosshair, kLineDataList, indicator }) => {
    const index = crosshair.dataIndex ?? kLineDataList.length - 1;
    const result = indicator.result[index] as Record<string, number> | undefined;
    const colors = ["var(--series-amber)", "var(--series-blue)", "var(--series-purple)"].map(color => resolveThemeValue(color, getActiveTheme()));
    return { name: "成交量", calcParamsText: "", icons: [], values: [
      { title: "量", value: formatKlineMagnitude(kLineDataList[index]?.volume ?? NaN) },
      ...indicator.calcParams.map((period, index) => ({
        title: { text: `MA${period}`, color: colors[index % colors.length] },
        value: { text: formatKlineMagnitude(result?.[indicator.figures[index].key] ?? NaN), color: colors[index % colors.length] },
      })),
    ] };
  },
};

const DRAWING_TOOLS: Array<{ key: KlineDrawingTool; label: string; title: string; icon: ReactNode }> = [
  { key: "cursor", label: "指针", title: "退出画图模式", icon: <AimOutlined /> },
  { key: "boxZoom", label: "框选", title: "拖拽框选横向放大", icon: <BorderOutlined /> },
  { key: "segment", label: "趋势线", title: "绘制趋势线", icon: <LineOutlined /> },
  { key: "horizontalStraightLine", label: "水平线", title: "绘制水平线", icon: <ColumnWidthOutlined /> },
  { key: "verticalStraightLine", label: "垂直线", title: "绘制垂直线", icon: <ColumnHeightOutlined /> },
];

export const KlineTradingChart = React.memo(function KlineTradingChart({
  bars: historicalBars,
  interval,
  chartMode,
  indicatorPreset,
  signalPreset,
  activeSignalKeys = [],
  indicatorSeries,
  signalSeries,
  signalSegments,
  signalSegmentsLoading = false,
  signalSegmentsError = null,
  initialFocusBarTime = null,
  onVisibleRangeChange,
  externalTrades,
  enableMarkerPopover = false,
  dcaWorkspace,
  toolbarTarget,
  timeRangeTarget,
  statusTarget,
}: KlineTradingChartProps) {
  const theme = useStudioTheme();
  const hiddenPanes = useKlinePaneVisibility();
  const paneManagerRef = useRef<HTMLButtonElement | null>(null);
  const volumeVisible = !hiddenPanes.includes("volume");
  const profitPaneVisible = !hiddenPanes.includes("dca-profit");
  const closePane = useCallback((key: KlinePaneKey) => {
    setKlinePanesVisible([key], false);
    window.requestAnimationFrame(() => paneManagerRef.current?.focus({ preventScroll: true }));
  }, []);
  const scenario = dcaWorkspace?.scenarioWorkspace;
  const scenarioActive = dcaWorkspace?.scenarioActive ?? false;
  const scenarioData = scenarioActive ? scenario?.detail.data ?? null : null;
  const bars = useMemo(() => joinScenarioBars(historicalBars, scenarioData), [historicalBars, scenarioData]);
  const pricePrecision = useMemo(() => resolveKlinePricePrecision(historicalBars), [historicalBars]);
  const pricePrecisionRef = useRef(pricePrecision);
  const barIndex = useMemo(() => indexKlineBars(bars), [bars]);
  const barIndexRef = useRef(barIndex);
  useEffect(() => { barIndexRef.current = barIndex; }, [barIndex]);
  const scenarioDataRef = useRef(scenarioData);
  const viewportKey = dcaWorkspace && (!scenarioActive || scenarioData) ? JSON.stringify([dcaWorkspace.symbol, interval,
    scenarioActive ? [scenario?.state.submitted, scenario?.state.scenario, scenario?.effectivePath] : "history"]) : null;
  const viewportRef = useRef({ target: viewportKey, active: null as string | null, positions: dcaWorkspace?.chartPositions, applying: false });
  useEffect(() => { viewportRef.current.target = viewportKey; viewportRef.current.positions = dcaWorkspace?.chartPositions; }, [viewportKey, dcaWorkspace?.chartPositions]);
  const rootRef = useRef<HTMLDivElement | null>(null);
  const chartHostRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<Chart | null>(null);
  const moduleRef = useRef<KlinechartsModule | null>(null);
  const overlayFrameRef = useRef<number | null>(null);
  const priceDisplayLinesRef = useRef<IndexedKlineLine[]>([]);
  const signalEventsForMarkersRef = useRef<ChartSignalEvent[]>([]);
  const chartModeRef = useRef(chartMode);
  const intervalRef = useRef(interval);
  const priceScaleKeyRef = useRef<string | null>(null);
  const dataListRef = useRef<KLineData[]>([]);
  const barsRef = useRef<MarketDataPriceBar[]>(bars);
  const onVisibleRangeChangeRef = useRef(onVisibleRangeChange);
  const visibleRangeKeyRef = useRef<string>("");
  const initialFocusBarTimeRef = useRef<string | null>(initialFocusBarTime);
  const appliedFocusKeyRef = useRef<string>("");
  const signalPresetRef = useRef(signalPreset);
  const [activeTool, setActiveTool] = useState<KlineDrawingTool>("cursor");
  const [error, setError] = useState<string | null>(null);
  const [selection, setSelection] = useState<{ startX: number; currentX: number; top: number; height: number } | null>(null);
  const [priceOverlayPaths, setPriceOverlayPaths] = useState<PriceOverlayPath[]>([]);
  const [signalMarkers, setSignalMarkers] = useState<SignalDisplayMarker[]>([]);
  const [candlePaneBounds, setCandlePaneBounds] = useState<KlinePaneBounds | null>(null);
  const [volumePaneBounds, setVolumePaneBounds] = useState<KlinePaneBounds | null>(null);
  const [chartInstance, setChartInstance] = useState<Chart | null>(null);
  const [showSegmentCards, setShowSegmentCards] = useState(false);
  const timeRangeContext = JSON.stringify([historicalBars[0]?.symbol, interval, viewportKey, initialFocusBarTime]);
  const [timeRangeSelection, setTimeRangeSelection] = useState<{ key: string; context: string } | null>(null);
  const applyingTimeRangeRef = useRef(false);
  const selectedTimeRange = timeRangeSelection?.context === timeRangeContext ? timeRangeSelection.key : null;
  useEffect(() => {
    onVisibleRangeChangeRef.current = scenarioActive ? undefined : onVisibleRangeChange;
    scenarioDataRef.current = scenarioData;
  }, [onVisibleRangeChange, scenarioActive, scenarioData]);
  const dataList = barIndex.dataList;
  const indicatorLayers = useMemo(() => buildIndicatorLayers(indicatorPreset, indicatorSeries), [indicatorPreset, indicatorSeries]);
  const priceIndicatorLines = useMemo(
    () => indicatorLayers.filter((layer) => layer.layerKind === "price").flatMap((layer) => layer.lines),
    [indicatorLayers],
  );
  const availableSubLayers = useMemo(() => indicatorLayers.filter(layer => layer.layerKind === "sub"), [indicatorLayers]);
  const subIndicatorLayers = useMemo(() => availableSubLayers.filter(layer => !hiddenPanes.includes(layer.key as KlinePaneKey)), [availableSubLayers, hiddenPanes]);
  const dcaPaneAvailable = Boolean(dcaWorkspace && (dcaWorkspace.chartStrategy || scenarioActive) && interval === "1d");
  const paneOptions: KlinePaneOption[] = [
    { key: "volume", label: "成交量" },
    ...availableSubLayers.map(layer => ({ key: layer.key as KlinePaneKey, label: layer.label })),
    ...(dcaPaneAvailable ? [{ key: "dca-profit" as const, label: scenarioActive ? "情景收益" : "定投收益" }] : []),
  ];
  const signalLines = useMemo(
    () => buildSignalLines(signalPreset, signalSeries, activeSignalKeys),
    [activeSignalKeys, signalPreset, signalSeries],
  );
  const priceDisplayLines = useMemo(() => [...priceIndicatorLines, ...signalLines], [priceIndicatorLines, signalLines]);
  const indexedPriceLines = useMemo(() => indexKlineLines(priceDisplayLines, barIndex), [priceDisplayLines, barIndex]);
  const signalEvents = useMemo(
    () => buildSignalEvents(signalPreset, signalSeries, activeSignalKeys),
    [activeSignalKeys, signalPreset, signalSeries],
  );
  // 回测交易和研究信号独立叠加，关闭研究信号后仍保留回测交易点。
  const tradeMarkerResult = useTradeMarkers(externalTrades);
  const enrichedTradesRef = useRef(tradeMarkerResult.enriched);
  useEffect(() => { enrichedTradesRef.current = tradeMarkerResult.enriched; }, [tradeMarkerResult.enriched]);
  // 回测 trade 的 event_type 是 "golden_cross" / "death_cross"，
  // 喂入 klinecharts marker 流水线需给 ``signal_key`` / ``signal_name``
  // 占位（popover 层用 trade 元数据做内容，marker 颜色仍由
  // ``resolveSignalMarkerColor`` 决定方向色）。返回 ``ChartSignalEvent[]``
  // 才能跟 buildSignalEvents 输出合并，refreshSignalMarkers 才能
  // 访问 ``event.signal_key``。
  const tradeMarkerEvents = useMemo<ChartSignalEvent[]>(
    () => tradeMarkerResult.events.map((event) => ({
      ...event,
      signal_key: event.event_type === "death_cross" ? "__backtest_trade_sell__" : "__backtest_trade_buy__",
      signal_name: event.event_type === "death_cross" ? "回测卖出" : "回测买入",
    })),
    [tradeMarkerResult.events],
  );
  const mergedSignalEvents = useMemo<ChartSignalEvent[]>(
    () => [...signalEvents, ...tradeMarkerEvents],
    [signalEvents, tradeMarkerEvents],
  );
  const signalLegendItems = useMemo(() => buildSignalLegendItems(signalEvents), [signalEvents]);
  const signalCountText = useMemo(() => {
    if (signalPreset === "none") return "信号未启用";
    const buyCount = signalEvents.filter((event) => isBuySignalEvent(event.event_type)).length;
    const sellCount = signalEvents.length - buyCount;
    const signalKindCount = new Set(signalEvents.map((event) => event.signal_key)).size;
    const label = signalPreset === "all_signals" ? "全部信号" : signalPreset === "custom_multi" ? "多信号" : "当前信号";
    return `${label}：${signalKindCount} 类 / 买 ${buyCount} / 卖 ${sellCount}`;
  }, [signalEvents, signalPreset]);

  const refreshPriceOverlayPaths = useCallback(() => {
    const chart = chartRef.current;
    const lines = priceDisplayLinesRef.current;
    if (!chart || lines.length === 0) {
      setPriceOverlayPaths([]);
      return;
    }
    const range = chart.getVisibleRange();
    const nextPaths = lines
      .map((line) => {
        const coordinates = chart.convertToPixel(
          visibleKlinePoints(line.coordinates, range.realFrom, range.realTo),
          { paneId: CANDLE_PANE_ID, absolute: true },
        );
        const path = buildSvgPath(Array.isArray(coordinates) ? coordinates : [coordinates]);
        return path ? { id: line.id, label: line.label, color: line.color, path } : null;
      })
      .filter((path): path is PriceOverlayPath => path !== null);
    setPriceOverlayPaths(nextPaths);
  }, []);

  const refreshSignalMarkers = useCallback(() => {
    const chart = chartRef.current;
    const rawEvents = signalEventsForMarkersRef.current;
    const preset = signalPresetRef.current;
    const pane = chart?.getSize(CANDLE_PANE_ID, DomPosition.Main);
    if (!chart || !pane || rawEvents.length === 0) {
      setSignalMarkers([]);
      return;
    }
    const MAX_MARKERS = 300;
    const range = chart.getVisibleRange();
    const { dataIndexByTimestamp } = barIndexRef.current;
    // 按交易时间和方向定位回测详情。
    const popoverByKey = new Map<string, TradeMarkerPopoverContent>();
    for (const trade of enrichedTradesRef.current) {
      const key = `__trade__:${trade.trade_time}:${trade.side}`;
      popoverByKey.set(key, {
        trade_time: trade.trade_time,
        side: trade.side,
        price: trade.price,
        trade_type: trade.trade_type,
        pnl: trade.pnl ?? null,
        peak_return_pct_in_position: trade.peak_return_pct_in_position ?? null,
        trough_return_pct_in_position: trade.trough_return_pct_in_position ?? null,
      });
    }
    const nextMarkers = rawEvents
      .map<SignalDisplayMarker | null>((event, index) => {
        const timestamp = toTimestamp(event.bar_time);
        const dataIndex = dataIndexByTimestamp.get(timestamp);
        if (dataIndex == null || dataIndex < range.from || dataIndex >= range.to || event.price == null) return null;
        const direction = signalDirection(event.event_type);
        // 回测事件使用独立标识；未知信号使用通用灰色。
        const eventKey = event.signal_key ?? "";
        const eventName = event.signal_name ?? "信号";
        const meta = SIGNAL_META[eventKey] ?? { color: "var(--series-slate)", shortLabel: "信", label: eventName, lane: 0 };
        const coordinates = chart.convertToPixel(
          [{ dataIndex, timestamp, value: event.price }],
          { paneId: CANDLE_PANE_ID, absolute: true },
        );
        const point = Array.isArray(coordinates) ? coordinates[0] : coordinates;
        if (typeof point?.x !== "number" || typeof point?.y !== "number") return null;
        const laneOffset = meta.composite || (preset !== "all_signals" && preset !== "custom_multi") ? 18 : 24 + meta.lane * 16;
        const label = `${meta.shortLabel}${direction === "buy" ? "买" : "卖"}`;
        const position = resolveSignalMarkerPosition({ x: point.x, y: point.y }, pane, {
          width: markerWidth(label, Boolean(meta.composite)),
          height: meta.composite ? 22 : 18,
          offset: direction === "buy" ? laneOffset : -laneOffset,
        });
        if (!position) return null;
        // 仅为匹配的回测买卖事件挂载交易详情。
        const isTradeMarker = event.event_type === "golden_cross" && Boolean(
          popoverByKey.get(`__trade__:${event.bar_time}:buy`)
        ) || event.event_type === "death_cross" && Boolean(
          popoverByKey.get(`__trade__:${event.bar_time}:sell`)
        );
        const popoverContent = isTradeMarker
          ? popoverByKey.get(`__trade__:${event.bar_time}:${direction}`) ?? undefined
          : undefined;
        return {
          id: `${eventKey}:${event.bar_time}:${event.event_type}:${index}`,
          ...position,
          color: resolveSignalMarkerColor(preset, direction, meta.color),
          label,
          title: `${eventName} · ${event.label} · ${formatTooltipDateTime(event.bar_time)} · ${formatPriceValue(event.price)}`,
          direction,
          composite: Boolean(meta.composite),
          popoverContent,
        };
      })
      .filter((marker): marker is SignalDisplayMarker => marker !== null)
      .slice(-MAX_MARKERS)
      .sort((left, right) => Number(left.composite) - Number(right.composite));
    setSignalMarkers(nextMarkers);
  }, []);

  const schedulePriceOverlayRefresh = useCallback(() => {
    if (overlayFrameRef.current != null) {
      window.cancelAnimationFrame(overlayFrameRef.current);
    }
    overlayFrameRef.current = window.requestAnimationFrame(() => {
      overlayFrameRef.current = null;
      const chart = chartRef.current;
      if (chart) {
        // v9 通过无绘图的指标设置坐标范围，行情和信号仍使用同一价格轴。
        const range = chart.getVisibleRange();
        // 右侧留白时 from 可能早于实际窗口，必须用 realFrom 才能让范围值留在主图内。
        const visibleRange = { from: range.realFrom, to: range.realTo };
        const bounds = intervalRef.current === "1d" ? resolveKlinePriceBounds(barsRef.current, visibleRange, 0.2) : null;
        const calcParams = bounds ? [Math.max(0, Math.floor(visibleRange.from)), bounds.min, bounds.max] : [];
        const scaleKey = calcParams.join(":");
        if (priceScaleKeyRef.current !== scaleKey) {
          priceScaleKeyRef.current = scaleKey;
          chart.overrideIndicator(
            { name: PRICE_SCALE_INDICATOR, calcParams },
            CANDLE_PANE_ID,
            () => {
              if (chartRef.current !== chart) return;
              refreshPriceOverlayPaths();
              refreshSignalMarkers();
            },
          );
        }
        const volume = chart.getSize(VOLUME_PANE_ID, DomPosition.Main);
        setVolumePaneBounds(current => volume
          ? current?.left === volume.left && current?.top === volume.top && current?.width === volume.width && current?.height === volume.height
            ? current : { left: volume.left, top: volume.top, width: volume.width, height: volume.height }
          : null);
        const pane = chart.getSize(CANDLE_PANE_ID, DomPosition.Main);
        if (pane) setCandlePaneBounds((current) => (
          current?.left === pane.left && current?.top === pane.top && current?.width === pane.width && current?.height === pane.height
            ? current : { left: pane.left, top: pane.top, width: pane.width, height: pane.height }
        ));
      }
      refreshPriceOverlayPaths();
      refreshSignalMarkers();
    });
  }, [refreshPriceOverlayPaths, refreshSignalMarkers]);

  const publishVisibleDateRange = useCallback(() => {
    const callback = onVisibleRangeChangeRef.current;
    const chart = chartRef.current;
    const currentBars = barsRef.current;
    if (!callback || !chart || currentBars.length === 0) return;
    const range = chart.getVisibleRange();
    const from = Math.max(0, Math.floor(range.from));
    const to = Math.min(currentBars.length, Math.ceil(range.to));
    const first = currentBars[from];
    const last = currentBars[Math.max(from, to - 1)];
    const next = first && last
      ? { startDate: first.bar_time.slice(0, 10), endDate: last.bar_time.slice(0, 10) }
      : null;
    const key = next ? `${next.startDate}:${next.endDate}` : "";
    if (key === visibleRangeKeyRef.current) return;
    visibleRangeKeyRef.current = key;
    callback(next);
  }, []);

  const applyPreferredViewport = useCallback((chart: Chart) => {
    const currentBars = barsRef.current;
    if (currentBars.length === 0) return;
    const saved = viewportRef.current.target ? viewportRef.current.positions?.get(viewportRef.current.target) : null;
    if (saved) {
      const index = currentBars.findIndex((bar) => Date.parse(bar.bar_time.replace(" ", "T")) === saved.timestamp);
      if (index >= 0) {
        chart.setBarSpace(saved.barSpace);
        chart.scrollToDataIndex(index, 0);
        const point = chart.convertToPixel({ dataIndex: index }, { paneId: CANDLE_PANE_ID });
        const width = chart.getSize(CANDLE_PANE_ID, DomPosition.Main)?.width;
        if (!Array.isArray(point) && point.x != null && width != null) {
          chart.scrollByDistance(width - saved.rightBars * saved.barSpace - point.x, 0);
        }
        return;
      }
    }
    const projection = scenarioDataRef.current;
    if (projection) {
      const width = chart.getSize("candle_pane", DomPosition.Main)?.width ?? 1000;
      const available = width - Math.max(0, chart.getOffsetRightDistance());
      chart.setBarSpace(Math.max(1, Math.min(12, available / (projection.price_bars.length + 20))));
      chart.scrollToRealTime(0);
      return;
    }
    const focusBarTime = initialFocusBarTimeRef.current;
    const focusIndex = resolveFocusDataIndex(currentBars, focusBarTime);
    if (focusIndex < 0) {
      appliedFocusKeyRef.current = "";
      chart.scrollToDataIndex(currentBars.length - 1, 0);
      return;
    }
    const focusKey = `${focusDateKey(focusBarTime)}:${currentBars.length}:${currentBars.at(-1)?.bar_time ?? ""}`;
    if (focusKey === appliedFocusKeyRef.current) return;
    const rootWidth = rootRef.current?.getBoundingClientRect().width ?? 1280;
    const preferredVisibleCount = currentBars.length >= 480 ? 100 : currentBars.length >= 240 ? 80 : 60;
    const visibleCount = Math.min(currentBars.length, preferredVisibleCount);
    const trailingBuffer = Math.max(8, Math.round(visibleCount * 0.24));
    chart.setBarSpace(clamp((rootWidth - 80) / visibleCount, 5, 32));
    chart.scrollToDataIndex(clamp(focusIndex + trailingBuffer, 0, Math.max(0, currentBars.length - 1)), 0);
    appliedFocusKeyRef.current = focusKey;
  }, []);

  useEffect(() => {
    let cancelled = false;
    let resizeObserver: ResizeObserver | null = null;
    async function setupChart() {
      const host = chartHostRef.current;
      if (!host) return;
      try {
        const mod = await import("klinecharts");
        if (cancelled || !chartHostRef.current) return;
        moduleRef.current = mod;
        mod.registerYAxis({
          name: PRICE_AXIS,
          createTicks: (params) => createKlinePriceTicks(params, pricePrecisionRef.current, dataListRef.current.at(-1)?.close),
        });
        mod.registerIndicator<{ min: number; max: number }>({
          name: PRICE_SCALE_INDICATOR,
          visible: false,
          figures: [{ key: "min" }, { key: "max" }],
          createTooltipDataSource: () => ({ name: "", calcParamsText: "", icons: [], values: [] }),
          // 仅在可视区首根 K 线提供范围值，不绘图、不改变行情。
          // v9.8 的 maxValue 覆写会误写 minValue，使用正式指标结果参与坐标计算。
          calc: (_, indicator) => {
            const [index, min, max] = indicator.calcParams;
            const result: Array<{ min: number; max: number }> = [];
            if (Number.isInteger(index) && index >= 0 && Number.isFinite(min) && Number.isFinite(max)) {
              result[index] = { min, max };
            }
            return result;
          },
        });
        const chart = mod.init(chartHostRef.current, {
          layout: [
            { type: "candle" as never, options: { id: CANDLE_PANE_ID, minHeight: 360, axisOptions: { name: PRICE_AXIS } } },
          ],
          timezone: "Asia/Shanghai",
          styles: buildChartStyles(chartModeRef.current, getActiveTheme()),
          thousandsSeparator: ",",
          decimalFoldThreshold: 20,
          customApi: { formatBigNumber: formatKlineMagnitude },
        });
        if (!chart) {
          setError("KLineChart 初始化失败");
          return;
        }
        chartRef.current = chart;
        configureKlineBarSpace(chart);
        setChartInstance(chart);
        priceScaleKeyRef.current = null;
        chart.createIndicator(PRICE_SCALE_INDICATOR, true, { id: CANDLE_PANE_ID });
        chart.setPriceVolumePrecision(pricePrecisionRef.current, 0);
        chart.setZoomEnabled(true);
        chart.setScrollEnabled(true);
        chart.setBarSpace(9);
        chart.applyNewData(dataListRef.current, false);
        if (dataListRef.current.length > 0) {
          window.requestAnimationFrame(() => { viewportRef.current.applying = true; applyPreferredViewport(chart); viewportRef.current.active = viewportRef.current.target; viewportRef.current.applying = false; });
        }
        const handleChartViewChange = () => {
          const viewport = viewportRef.current;
          if (viewport.active && !viewport.applying) {
            const range = chart.getVisibleRange();
            const items = chart.getDataList();
            const index = Math.max(0, Math.min(items.length - 1, Math.ceil(range.realTo) - 1));
            const point = chart.convertToPixel({ dataIndex: index }, { paneId: CANDLE_PANE_ID });
            const width = chart.getSize(CANDLE_PANE_ID, DomPosition.Main)?.width;
            // 可视区间索引会取整；保存像素锚点，避免每次切换算法偏移一根 K 线。
            if (items[index] && !Array.isArray(point) && point.x != null && width != null) viewport.positions?.set(viewport.active,
              { timestamp: items[index].timestamp, barSpace: chart.getBarSpace(), rightBars: (width - point.x) / chart.getBarSpace() });
          }
          schedulePriceOverlayRefresh();
          publishVisibleDateRange();
        };
        const handleTimeRangeInteraction = () => {
          if (!applyingTimeRangeRef.current && !viewportRef.current.applying) setTimeRangeSelection(null);
          handleChartViewChange();
        };
        chart.subscribeAction(ActionType.OnZoom, handleTimeRangeInteraction);
        chart.subscribeAction(ActionType.OnScroll, handleTimeRangeInteraction);
        chart.subscribeAction(ActionType.OnVisibleRangeChange, handleChartViewChange);
        chart.subscribeAction(ActionType.OnDataReady, handleChartViewChange);
        chart.subscribeAction(ActionType.OnPaneDrag, handleChartViewChange);
        resizeObserver = new ResizeObserver((entries) => {
          if (entries.some(entry => entry.target === host)) chart.resize();
          schedulePriceOverlayRefresh();
        });
        resizeObserver.observe(host);
        // 增删副图时外层尺寸不变，原生主图高度会变化；同步刷新按钮和覆盖层坐标。
        const candleHost = chart.getDom(CANDLE_PANE_ID);
        if (candleHost) resizeObserver.observe(candleHost);
        schedulePriceOverlayRefresh();
        setError(null);
      } catch (failure) {
        setError(failure instanceof Error ? failure.message : "KLineChart 加载失败");
      }
    }
    void setupChart();
    return () => {
      cancelled = true;
      resizeObserver?.disconnect();
      const chart = chartRef.current;
      chartRef.current = null;
      if (chart && moduleRef.current) {
        chart.unsubscribeAction(ActionType.OnZoom);
        chart.unsubscribeAction(ActionType.OnScroll);
        chart.unsubscribeAction(ActionType.OnVisibleRangeChange);
        chart.unsubscribeAction(ActionType.OnDataReady);
        chart.unsubscribeAction(ActionType.OnPaneDrag);
        moduleRef.current.dispose(chart);
      }
      if (overlayFrameRef.current != null) {
        window.cancelAnimationFrame(overlayFrameRef.current);
        overlayFrameRef.current = null;
      }
    };
  }, [applyPreferredViewport, publishVisibleDateRange, schedulePriceOverlayRefresh]);

  useEffect(() => {
    dataListRef.current = dataList;
    barsRef.current = bars;
    intervalRef.current = interval;
    initialFocusBarTimeRef.current = initialFocusBarTime;
    pricePrecisionRef.current = pricePrecision;
    const chart = chartRef.current;
    if (!chart) return;
    const frameId = window.requestAnimationFrame(() => {
      viewportRef.current.applying = true;
      chart.setPriceVolumePrecision(pricePrecision, 0);
      chart.applyNewData(dataList, false);
      applyPreferredViewport(chart);
      viewportRef.current.active = viewportRef.current.target;
      viewportRef.current.applying = false;
      schedulePriceOverlayRefresh();
      publishVisibleDateRange();
    });
    return () => window.cancelAnimationFrame(frameId);
  }, [applyPreferredViewport, bars, dataList, initialFocusBarTime, interval, pricePrecision, viewportKey, publishVisibleDateRange, schedulePriceOverlayRefresh]);

  useEffect(() => {
    if (!chartInstance) return;
    if (volumeVisible) {
      chartInstance.createIndicator(VOLUME_INDICATOR, false, { id: VOLUME_PANE_ID, minHeight: 88, height: 108 }, schedulePriceOverlayRefresh);
    } else {
      chartInstance.removeIndicator(VOLUME_PANE_ID, "VOL");
    }
    schedulePriceOverlayRefresh();
  }, [chartInstance, volumeVisible, schedulePriceOverlayRefresh]);

  useEffect(() => {
    chartModeRef.current = chartMode;
    chartRef.current?.setStyles(buildChartStyles(chartMode, theme));
    schedulePriceOverlayRefresh();
  }, [chartMode, theme, schedulePriceOverlayRefresh]);

  const exitCurveVisible = Boolean(dcaWorkspace?.exitOverlay.enabled);
  useEffect(() => {
    if (!chartInstance) return;
    const height = candlePaneBounds?.height ?? 600;
    const reserved = Math.min(.45, (Math.min(124, Math.max(76, height * .16)) + 78) / height);
    // 为净收益率曲线和说明留出底部空间，价格及信号仍共用原坐标轴。
    chartInstance.setPaneOptions({ id: CANDLE_PANE_ID, gap: { bottom: exitCurveVisible ? reserved * 1.2 / (1 - reserved) : .1 } });
    priceScaleKeyRef.current = null;
    schedulePriceOverlayRefresh();
  }, [chartInstance, exitCurveVisible, candlePaneBounds?.height, schedulePriceOverlayRefresh]);

  useEffect(() => {
    priceDisplayLinesRef.current = indexedPriceLines;
    signalEventsForMarkersRef.current = mergedSignalEvents;
    schedulePriceOverlayRefresh();
  }, [indexedPriceLines, schedulePriceOverlayRefresh, mergedSignalEvents]);

  useEffect(() => {
    signalPresetRef.current = signalPreset;
    signalEventsForMarkersRef.current = mergedSignalEvents;
    schedulePriceOverlayRefresh();
  }, [schedulePriceOverlayRefresh, mergedSignalEvents, signalPreset]);

  const createOverlay = useCallback((tool: KlineDrawingTool) => {
    const chart = chartRef.current;
    if (!chart) return;
    setActiveTool(tool);
    setSelection(null);
    if (tool === "cursor" || tool === "boxZoom") return;
    chart.createOverlay(tool);
  }, []);

  const clearOverlays = useCallback(() => {
    const chart = chartRef.current;
    if (!chart) return;
    chart.removeOverlay();
    schedulePriceOverlayRefresh();
    setActiveTool("cursor");
    setSelection(null);
  }, [schedulePriceOverlayRefresh]);

  const zoomBy = useCallback((scale: number) => {
    setTimeRangeSelection(null);
    chartRef.current?.zoomAtCoordinate(scale, undefined, 80);
  }, []);

  const selectTimeRange = useCallback((months: number) => {
    const chart = chartRef.current;
    const range = resolveKlineTimeRange(barsRef.current, months);
    const width = chart?.getSize(CANDLE_PANE_ID, DomPosition.Main)?.width;
    if (!chart || !range || !width) return;
    applyingTimeRangeRef.current = true;
    try {
      chart.setOffsetRightDistance(0);
      chart.setBarSpace(Math.min(50, width / (range.to - range.from)));
      chart.scrollToRealTime(0);
      setTimeRangeSelection({ key: String(months), context: timeRangeContext });
    } finally {
      applyingTimeRangeRef.current = false;
    }
    schedulePriceOverlayRefresh();
    publishVisibleDateRange();
  }, [publishVisibleDateRange, schedulePriceOverlayRefresh, timeRangeContext]);

  const finishBoxZoom = useCallback((startX: number, endX: number) => {
    // 框选只收缩横向可见 bar 数，纵轴仍交给 KLineCharts 按可见数据自动缩放。
    const chart = chartRef.current;
    const root = rootRef.current;
    if (!chart || !root) return;
    const width = root.getBoundingClientRect().width;
    const left = clamp(Math.min(startX, endX), 0, width);
    const right = clamp(Math.max(startX, endX), 0, width);
    if (right - left < 24) return;
    setTimeRangeSelection(null);
    const range = chart.getVisibleRange();
    const visibleCount = Math.max(1, range.to - range.from);
    const selectedCount = Math.max(5, Math.round(((right - left) / width) * visibleCount));
    const selectedEndIndex = Math.round(range.from + (right / width) * visibleCount);
    chart.setBarSpace(clamp((width - 80) / selectedCount, 5, 32));
    chart.scrollToDataIndex(clamp(selectedEndIndex, 0, Math.max(0, dataList.length - 1)), 80);
  }, [dataList.length]);

  const handlePointerDown = useCallback((event: PointerEvent<HTMLDivElement>) => {
    if (activeTool !== "boxZoom") return;
    const root = rootRef.current;
    if (!root) return;
    const rect = root.getBoundingClientRect();
    const x = clamp(event.clientX - rect.left, 0, rect.width);
    setSelection({ startX: x, currentX: x, top: 0, height: rect.height });
    event.currentTarget.setPointerCapture(event.pointerId);
    event.preventDefault();
  }, [activeTool]);

  const handlePointerMove = useCallback((event: PointerEvent<HTMLDivElement>) => {
    if (activeTool !== "boxZoom" || !selection) return;
    const root = rootRef.current;
    if (!root) return;
    const rect = root.getBoundingClientRect();
    setSelection((current) => current ? { ...current, currentX: clamp(event.clientX - rect.left, 0, rect.width), height: rect.height } : current);
    event.preventDefault();
  }, [activeTool, selection]);

  const handlePointerUp = useCallback((event: PointerEvent<HTMLDivElement>) => {
    if (activeTool !== "boxZoom" || !selection) return;
    finishBoxZoom(selection.startX, selection.currentX);
    setSelection(null);
    event.preventDefault();
  }, [activeTool, finishBoxZoom, selection]);

  const selectionStyle = selection
    ? {
        left: Math.min(selection.startX, selection.currentX),
        width: Math.abs(selection.currentX - selection.startX),
        top: selection.top,
        height: selection.height,
      }
    : null;

  const paneOverlayProps = candlePaneBounds ? {
    style: { left: candlePaneBounds.left, top: candlePaneBounds.top, width: candlePaneBounds.width, height: candlePaneBounds.height },
    viewBox: `${candlePaneBounds.left} ${candlePaneBounds.top} ${candlePaneBounds.width} ${candlePaneBounds.height}`,
  } : {};

  const timeRangeLabel = KLINE_TIME_RANGE_OPTIONS.find(option => option.key === selectedTimeRange)?.label;
  const timeRangeMenu = <KlineDropdown trigger={["click"]} menu={{ items: KLINE_TIME_RANGE_OPTIONS,
    selectable: true, selectedKeys: selectedTimeRange ? [selectedTimeRange] : [],
    onClick: ({ key }) => selectTimeRange(Number(key)) }}>
    <button type="button" className="kline-drawing-button kline-time-range-button" data-testid="kline-time-range-button"
      aria-label={timeRangeLabel ? `时间范围：${timeRangeLabel}` : "时间范围"}
      title={timeRangeLabel ? `当前选择：${timeRangeLabel}，按最新行情日期回溯` : "按最新行情日期选择时间范围"}>{timeRangeLabel ?? "时间范围"} ▾</button>
  </KlineDropdown>;

  const drawingToolbar = <div className="kline-drawing-toolbar" role="toolbar" aria-label="K线图工具栏">
    <KlinePaneManager panes={paneOptions} hidden={hiddenPanes} triggerRef={paneManagerRef} />
    {DRAWING_TOOLS.slice(0, 2).map((tool) => <button key={tool.key} type="button" title={tool.title} aria-label={tool.label}
      aria-pressed={activeTool === tool.key} className={`kline-drawing-button${activeTool === tool.key ? " is-active" : ""}`}
      onClick={() => createOverlay(tool.key)}>{tool.icon}<span className="kline-drawing-button-label">{tool.label}</span></button>)}
    <KlineDropdown trigger={["click"]} menu={{ selectedKeys: [activeTool], items: [
      ...DRAWING_TOOLS.slice(2).map((tool) => ({ key: tool.key, label: tool.label, icon: tool.icon })),
      { type: "divider" }, { key: "clear", label: "清除画线", icon: <ClearOutlined /> },
    ], onClick: ({ key }) => key === "clear" ? clearOverlays() : createOverlay(key as KlineDrawingTool) }}>
      <button type="button" className={`kline-drawing-button${!["cursor", "boxZoom"].includes(activeTool) ? " is-active" : ""}`} aria-label="绘图工具" title="趋势线、水平线、垂直线及清除画线"><LineOutlined /><span>{DRAWING_TOOLS.slice(2).find((tool) => tool.key === activeTool)?.label ?? "绘图"} ▾</span></button>
    </KlineDropdown>
    <button type="button" className="kline-drawing-button" aria-label="放大" title="放大" onClick={() => zoomBy(1.2)}><ZoomInOutlined /></button>
    <button type="button" className="kline-drawing-button" aria-label="缩小" title="缩小" onClick={() => zoomBy(0.8)}><ZoomOutOutlined /></button>
    {signalSegments !== undefined && <button type="button" className={`kline-drawing-button${showSegmentCards ? " is-active" : ""}`} aria-label="区间收益" aria-pressed={showSegmentCards} title="显示或隐藏信号区间收益卡片" onClick={() => setShowSegmentCards((value) => !value)} disabled={interval !== "1d" || signalPreset === "none"}><BarChartOutlined /><span>区间收益</span></button>}
    {!timeRangeTarget && timeRangeMenu}
  </div>;
  const signalStatus = <span className="kline-signal-count" title={signalCountText} data-testid="kline-signal-layer-status">{signalCountText}</span>;
  return (
    <div className="kline-trading-chart">
      {toolbarTarget ? createPortal(drawingToolbar, toolbarTarget) : drawingToolbar}
      {timeRangeTarget ? createPortal(timeRangeMenu, timeRangeTarget) : null}
      {statusTarget ? createPortal(signalStatus, statusTarget) : null}
      <div
        ref={rootRef}
        className={`kline-trading-chart-host${activeTool === "boxZoom" ? " is-box-zoom" : ""}`}
        onPointerDown={handlePointerDown}
        onPointerMove={handlePointerMove}
        onPointerUp={handlePointerUp}
      >
        <div ref={chartHostRef} className="kline-trading-chart-canvas" data-testid="kline-primary-chart"
          data-source={scenarioActive ? "scenario" : "history"} data-bar-count={bars.length}
          data-future-count={scenarioData?.price_bars.length ?? 0} data-last-date={bars.at(-1)?.bar_time.slice(0, 10)} />
        {volumeVisible && volumePaneBounds && <div className="kline-native-pane-actions" data-testid="kline-volume-pane-controls"
          style={{ left: volumePaneBounds.left + volumePaneBounds.width - 32, top: volumePaneBounds.top + 2 }}>
          <PaneCloseButton label="成交量" onClose={() => closePane("volume")} />
        </div>}
        {scenarioData && <KlineScenarioBoundary chart={chartInstance} bars={bars} valuationDate={scenarioData.context.valuation_date} />}
        {dcaWorkspace && (dcaWorkspace.chartStrategy || scenarioActive) && interval === "1d" && <KlineDcaLayer chart={chartInstance} bars={bars} workspace={dcaWorkspace} showProfitPane={profitPaneVisible} onCloseProfit={() => closePane("dca-profit")} />}
        {dcaWorkspace?.exitOverlay.enabled && <KlineDcaExitLayer chart={chartInstance} bars={bars} workspace={dcaWorkspace} />}
        {!scenarioActive && showSegmentCards && interval === "1d" && signalPreset !== "none" && signalSegments !== undefined ? (
          signalSegmentsLoading || signalSegmentsError ? (
            <div className="kline-segment-overlay-status" role={signalSegmentsError ? "alert" : "status"}>{signalSegmentsError ? `区间收益加载失败：${signalSegmentsError}` : "正在加载区间收益…"}</div>
          ) : <KlineSegmentOverlay chart={chartInstance} bars={bars} segments={signalSegments} />
        ) : null}
        {priceOverlayPaths.length > 0 ? (
          <svg className="kline-backend-price-overlay" aria-hidden="true" {...paneOverlayProps}>
            {priceOverlayPaths.map((path) => (
              <path key={path.id} d={path.path} stroke={path.color} className="kline-backend-price-overlay-line" />
            ))}
          </svg>
        ) : null}
        {signalMarkers.length > 0 ? (
          <svg className="kline-signal-event-overlay" aria-hidden="true" data-testid="kline-signal-event-overlay" {...paneOverlayProps}>
            {signalMarkers.map((marker) => {
              const width = markerWidth(marker.label, marker.composite);
              const height = marker.composite ? 22 : 18;
              // 按需为回测交易点启用详情浮层。
              const markerNode = (
                <g
                  key={marker.id}
                  className={`kline-signal-marker ${marker.composite ? "is-composite" : "is-single"} is-${marker.direction}`}
                  data-marker-id={marker.id}
                >
                  <title>{marker.title}</title>
                  <line x1={marker.anchorX} y1={marker.anchorY} x2={marker.x} y2={marker.y} stroke={marker.color} strokeWidth={1} />
                  <circle className="kline-signal-price-anchor" cx={marker.anchorX} cy={marker.anchorY} r={3} fill={marker.color} stroke="var(--chart-canvas)" strokeWidth={1} />
                  <g transform={`translate(${(marker.x - width / 2).toFixed(2)}, ${(marker.y - height / 2).toFixed(2)})`}>
                    <rect width={width} height={height} rx={height / 2} fill={marker.color} />
                    <text x={width / 2} y={height / 2 + 4} textAnchor="middle">{marker.label}</text>
                  </g>
                </g>
              );
              if (enableMarkerPopover && marker.popoverContent) {
                return (
                  <Popover
                    key={`${marker.id}:popover`}
                    trigger="hover"
                    mouseEnterDelay={0.08}
                    placement="top"
                    content={<TradeMarkerPopover content={marker.popoverContent} />}
                  >
                    {markerNode}
                  </Popover>
                );
              }
              return markerNode;
            })}
          </svg>
        ) : null}
        {priceOverlayPaths.length > 0 ? (
          <div className="kline-backend-price-legend">
            {priceOverlayPaths.map((path) => (
              <span key={path.id}>
                <i style={{ backgroundColor: path.color }} />
                {path.label}
              </span>
            ))}
          </div>
        ) : null}
        {signalLegendItems.length > 0 ? (
          <div className="kline-signal-event-legend" data-testid="kline-signal-event-legend">
            <span title="圆点对应信号价格，买卖文字通过引线连接；比较价差请看圆点和纵轴。">圆点：信号价</span>
            {signalLegendItems.map((item) => (
              <span key={item.key} className={item.composite ? "is-composite" : ""}>
                <i style={{ backgroundColor: item.color }}>{item.shortLabel}</i>
                {item.label}
              </span>
            ))}
          </div>
        ) : null}
        {selectionStyle ? <div className="kline-box-zoom-selection" style={selectionStyle} /> : null}
        <KlineHoverTooltip chart={chartInstance} host={rootRef} bars={bars} index={barIndex} lines={priceDisplayLines} layers={subIndicatorLayers} events={mergedSignalEvents} pricePrecision={pricePrecision} dcaWorkspace={dcaWorkspace} />
        {error ? <div className="kline-chart-error">{error}</div> : null}
      </div>
      {subIndicatorLayers.length > 0 ? (
        <div className="kline-backend-indicator-panels">
          {subIndicatorLayers.map((layer) => <BackendIndicatorPanel key={layer.key} layer={layer} onClose={() => closePane(layer.key as KlinePaneKey)} />)}
        </div>
      ) : null}
    </div>
  );
});
