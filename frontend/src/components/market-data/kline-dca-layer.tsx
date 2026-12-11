"use client";

import { resolveThemeValue } from "@/lib/theme";
import { getActiveTheme } from "@/lib/theme-store";
import { Popover } from "antd";
import { PaneCloseButton } from "./kline-pane-controls";
import { ActionType, DomPosition, registerIndicator, type Chart } from "klinecharts";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { DcaDetailsResponse, DcaEquityPoint, DcaTransaction } from "@/lib/api-types/dca";
import type { MarketDataPriceBar } from "@/lib/api-types/market-data";
import type { DcaWorkspace } from "@/hooks/use-dca-workspace";
import { buildDcaReturnPlot, indexDcaChartData } from "@/lib/dca-chart";
import { resolveSignalMarkerPosition, resolveTradePopoverLayout, type KlinePaneBounds } from "@/lib/kline-geometry";
import { formatQuantity, formatNumber, formatPercent, strategyLabel } from "./dca-format";
import { DcaQuantityDetails } from "./dca-allocation-details";

const PANE = "dca_profit_pane";
const INDICATOR = "STUDIO_DCA_PROFIT";
const EMPTY_TRANSACTIONS: DcaTransaction[] = [];
const EMPTY_EQUITY: DcaEquityPoint[] = [];

registerIndicator<{ profit?: number; zero?: number }>({
  name: INDICATOR, shortName: "定投收益金额", precision: 2, calcParams: [], shouldOhlc: false, shouldFormatBigNumber: true,
  figures: [
    { key: "zero", type: "line", styles: () => ({ color: resolveThemeValue("var(--chart-cross)", getActiveTheme()), size: 1, style: "dashed" }) },
    { key: "profit", type: "line", styles: () => ({ color: resolveThemeValue("var(--series-blue)", getActiveTheme()), size: 2 }) },
  ],
  createTooltipDataSource: () => ({ name: "", calcParamsText: "", icons: [], values: [] }),
  calc: (bars, indicator) => {
    const profits = indicator.extendData as Map<number, { profit: number }> | undefined;
    return bars.map((bar) => {
      const point = profits?.get(bar.timestamp);
      return point ? { profit: point.profit, zero: 0 } : {};
    });
  },
});

function TradeDetails({ row, label, data, automaticBase, maxHeight, onClose, onRecords }: { row: DcaTransaction; label: string; data: DcaDetailsResponse; automaticBase: boolean; maxHeight?: number; onClose: () => void; onRecords: () => void }) {
  const currency = data.currency || "币种待确认";
  const skipped = row.status === "skipped";
  const fields = skipped ? [
    [data.parameters.investment_mode !== "quantity" ? "本期计划金额" : "本期计划股数", data.parameters.investment_mode !== "quantity" ? formatNumber(row.planned_amount) : formatQuantity(row.planned_units)], [data.parameters.investment_mode === "ideal_amount" ? "计划买入份额" : "取整委托股数", formatQuantity(row.requested_units)],
    [data.parameters.investment_mode !== "quantity" ? "待买预算" : "零散结转股数", data.parameters.investment_mode !== "quantity" ? formatNumber(row.budget_cash) : formatQuantity(row.pending_units)], ["现金余额", formatNumber(row.cash_balance)],
  ] : [
    ["买入价格", `${row.execution_price?.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 6 }) ?? "—"} ${currency}`], ["买入数量", `${formatQuantity(row.units)} 股（份）`],
    ["买入金额", formatNumber(row.amount)], ["交易费用", formatNumber(row.fee)],
    ["合计花费", formatNumber(row.amount + row.fee)], ["现金余额", formatNumber(row.cash_balance)],
  ];
  return <div className="kline-dca-trade-popover" data-testid="kline-dca-trade-popover" tabIndex={0} style={{ maxHeight }}>
    <header><strong>{label} · {skipped ? "跳过买入" : "模拟买入"}</strong><button type="button" onClick={onClose} aria-label="关闭交易详情">关闭</button></header>
    <p>{row.trade_date} · 第 {row.sequence} 期{!skipped && row.partial_fill ? " · 部分买入" : ""}</p>
    {skipped && <p className="kline-dca-skip-reason">{row.reason || "本次计划未买入。"}</p>}
    <dl>{fields.map(([name, value]) => <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}</dl>
    {!skipped && row.reason && <p>{row.reason}</p>}
    <DcaQuantityDetails row={row} data={data} automaticBase={automaticBase} />
    <button type="button" className="dca-record-locate" onClick={onRecords}>查看完整记录 ↗</button>
    <small>金额单位：{currency}。{skipped ? "本次没有成交。标记位于计划日收盘价，账户现金包含以后计划要用的钱。" : "点位按复权价格定位，详情为当时模拟交易价格。"}</small>
  </div>;
}

type Marker = { row: DcaTransaction; x: number; y: number; anchorX: number; anchorY: number; compact: boolean };
type OverlayAnnotation = { x: number; y: number; label: string; kind: "recovery" | "take_profit"; title: string };
type CostOverlay = {
  costPath: string;
  openingLineY: number | null;
  openingPriceLabel: string | null;
  annotations: OverlayAnnotation[];
};

function TradeMarker({ marker, candle, label, data, automaticBase, pinned, onPin, selected, onRecords }: {
  marker: Marker; candle: KlinePaneBounds; label: string; data: DcaDetailsResponse; automaticBase: boolean;
  pinned: boolean; onPin: (value: boolean) => void;
  selected: boolean; onRecords: () => void;
}) {
  const [hovered, setHovered] = useState(false);
  const [dismissed, setDismissed] = useState(false);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const [layout, setLayout] = useState<ReturnType<typeof resolveTradePopoverLayout> | null>(null);
  const open = (!dismissed && hovered) || pinned;
  const close = () => { setDismissed(true); setHovered(false); onPin(false); };
  const measureLayout = useCallback(() => {
    const anchor = triggerRef.current?.getBoundingClientRect();
    if (!anchor) return;
    const next = resolveTradePopoverLayout(anchor, document.documentElement.clientHeight);
    setLayout(previous => previous?.placement === next.placement && previous.maxHeight === next.maxHeight ? previous : next);
  }, []);
  useEffect(() => {
    if (!open) return;
    let frame = 0;
    const schedule = () => {
      window.cancelAnimationFrame(frame);
      frame = window.requestAnimationFrame(measureLayout);
    };
    schedule();
    window.addEventListener("resize", schedule);
    window.addEventListener("scroll", schedule, true);
    return () => {
      window.cancelAnimationFrame(frame);
      window.removeEventListener("resize", schedule);
      window.removeEventListener("scroll", schedule, true);
    };
  }, [open, measureLayout, marker.x, marker.y, candle.left, candle.top]);
  useEffect(() => {
    if (!open) return;
    const dismiss = (event: KeyboardEvent) => {
      if (event.key === "Escape") { event.stopPropagation(); setDismissed(true); setHovered(false); onPin(false); }
    };
    document.addEventListener("keydown", dismiss, true);
    return () => document.removeEventListener("keydown", dismiss, true);
  }, [open, onPin]);
  const skipped = marker.row.status === "skipped";
  // 禁止纵向挤移盖住标记；移入浮框的关闭延迟交由 Popover 统一管理。
  return <Popover open={open} onOpenChange={(value) => { if (value) measureLayout(); setHovered(value); }} trigger={["hover", "focus"]}
    placement={layout?.placement ?? "top"} align={{ overflow: { shiftX: true, shiftY: false, adjustY: true } }} mouseEnterDelay={.08} mouseLeaveDelay={.18} classNames={{ root: "kline-dca-trade-overlay" }}
    content={<TradeDetails row={marker.row} label={label} data={data} automaticBase={automaticBase} maxHeight={layout?.maxHeight} onClose={close} onRecords={() => { close(); onRecords(); }} />}>
    <button ref={triggerRef} type="button" className={`kline-dca-trade-marker ${skipped ? "kline-dca-skip-marker" : "kline-dca-buy-marker"}${marker.compact ? " is-compact" : ""}${selected ? " is-located" : ""}`} data-trade-date={marker.row.trade_date}
      aria-label={`${label} ${marker.row.trade_date} ${skipped ? "跳过买入" : `模拟买入 ${marker.row.units} 股`}`} aria-expanded={open} data-pinned={pinned}
      style={{ left: marker.x - candle.left, top: marker.y - candle.top }}
      onPointerLeave={(e) => { if (e.target === e.currentTarget) setDismissed(false); }}
      onFocus={(e) => { if (e.target === e.currentTarget) setDismissed(false); }}
      onPointerDown={(e) => { if (e.target !== e.currentTarget) return; e.preventDefault(); e.stopPropagation(); measureLayout(); setDismissed(false); setHovered(false); onPin(!pinned); }}
      onClick={(e) => { if (e.target !== e.currentTarget) return; e.stopPropagation(); if (e.detail === 0) { measureLayout(); setDismissed(false); setHovered(false); onPin(!pinned); } }}>{skipped ? "跳过" : "定买"}</button>
  </Popover>;
}

/** 在同一个 KLineCharts 实例中添加收益副图，共享缩放、拖动和十字光标。 */
export function KlineDcaLayer({ chart, bars, workspace, showProfitPane = true, onCloseProfit }: {
  chart: Chart | null; bars: MarketDataPriceBar[]; workspace: DcaWorkspace; showProfitPane?: boolean; onCloseProfit?: () => void;
}) {
  const details = workspace.chartDetails;
  const strategy = workspace.strategy;
  const parameters = workspace.parameters;
  const context = workspace.context;
  const profitLabel = "累计收益";
  const data = details.data;
  const label = strategy ? strategyLabel(strategy, parameters.reference_symbol) : "定投";
  const currency = data?.currency || "币种待确认";
  const indexed = useMemo(() => indexDcaChartData(bars, data?.transactions ?? EMPTY_TRANSACTIONS, data?.equity_curve ?? EMPTY_EQUITY), [bars, data]);
  const [view, setView] = useState<{ chart: Chart; source: typeof indexed; candle: KlinePaneBounds; profit: KlinePaneBounds | null; markers: Marker[]; costOverlay: CostOverlay | null; returns: ReturnType<typeof buildDcaReturnPlot> } | null>(null);
  const [hoverDate, setHoverDate] = useState<string | null>(null);
  // 补载行情会短暂重建标记；固定阅读状态保留到本次交易数据变化，避免滚动时丢失浮框。
  const [pinnedTrade, setPinnedTrade] = useState<{ data: DcaDetailsResponse; sequence: number } | null>(null);
  const focus = workspace.state.focus;
  const sourceKey = workspace.sourceKey();
  useEffect(() => {
    if (!chart || !focus || focus.source !== sourceKey) return;
    const index = bars.findIndex((bar) => bar.bar_time.slice(0, 10) === focus.date);
    if (index < 0) return;
    // 周期切换时父图会重新应用行情并恢复视窗；等数据就绪后再次应用明确的交易定位。
    let frame: number | null = null;
    const scheduleFocus = () => {
      if (frame != null) window.cancelAnimationFrame(frame);
      frame = window.requestAnimationFrame(() => {
        frame = null;
        chart.setBarSpace(Math.max(8, chart.getBarSpace()));
        const width = chart.getSize("candle_pane", DomPosition.Main)?.width ?? 600;
        chart.scrollToDataIndex(Math.min(bars.length - 1, index + Math.floor(width / chart.getBarSpace() * .35)), 0);
        chart.getDom()?.scrollIntoView({ block: "nearest" });
      });
    };
    chart.subscribeAction(ActionType.OnDataReady, scheduleFocus);
    scheduleFocus();
    return () => {
      if (frame != null) window.cancelAnimationFrame(frame);
      chart.unsubscribeAction(ActionType.OnDataReady, scheduleFocus);
    };
  }, [chart, bars, focus, sourceKey]);

  useEffect(() => {
    if (!chart) return;
    // 收益由空值变为金额时，自动轴宽会改变可视日期，再次触发请求并清空收益。
    // 启用副图期间固定共享纵轴宽度，避免跟随区间陷入反复重算。
    const previousAxisSize = chart.getStyles().yAxis.size;
    chart.setStyles({ yAxis: { size: 96 } });
    return () => { chart.setStyles({ yAxis: { size: previousAxisSize } }); };
  }, [chart]);

  useEffect(() => {
    if (!chart || !showProfitPane) return;
    const previousVolumeHeight = chart.getSize("volume_pane")?.height;
    chart.createIndicator({ name: INDICATOR }, false, { id: PANE, height: 176, minHeight: 144, gap: { top: .42, bottom: .1 }, dragEnabled: true });
    let lastHeight = 0;
    const fitHeight = () => {
      const height = chart.getSize()?.height ?? 0;
      if (!height || height === lastHeight) return;
      lastHeight = height;
      chart.setPaneOptions({ id: PANE, height: Math.min(176, Math.max(144, Math.round(height * .26))) });
      chart.setPaneOptions({ id: "volume_pane", height: Math.min(108, Math.max(64, Math.round(height * .16))) });
    };
    const observer = new ResizeObserver(fitHeight);
    const host = chart.getDom();
    if (host) observer.observe(host);
    fitHeight();
    return () => {
      observer.disconnect();
      chart.removeIndicator(PANE, INDICATOR);
      if (previousVolumeHeight != null) chart.setPaneOptions({ id: "volume_pane", height: previousVolumeHeight });
    };
  }, [chart, showProfitPane]);

  useEffect(() => {
    if (!chart) return;
    let frame: number | null = null;
    const refresh = () => {
      frame = null;
      const candle = chart.getSize("candle_pane", DomPosition.Main);
      const profit = showProfitPane ? chart.getSize(PANE, DomPosition.Main) : null;
      if (!candle) return;
      const range = chart.getVisibleRange();
      const compact = false;
      const markers = indexed.trades.flatMap(({ row, dataIndex, anchorPrice }) => {
        if (dataIndex < Math.floor(range.realFrom) || dataIndex >= Math.ceil(range.realTo)) return [];
        const point = chart.convertToPixel({ dataIndex, value: anchorPrice }, { paneId: "candle_pane", absolute: true });
        if (Array.isArray(point) || point.x == null || point.y == null) return [];
        const offset = compact ? 18 : 38;
        const position = resolveSignalMarkerPosition({ x: point.x, y: point.y }, candle,
          { width: compact ? 10 : 32, height: compact ? 10 : 20, offset: row.status === "skipped" ? -offset : offset });
        return position ? [{ row, compact, ...position }] : [];
      });
      const samples = [];
      for (let index = Math.max(0, Math.floor(range.realFrom) - 1); profit && index < Math.min(bars.length, Math.ceil(range.realTo) + 1); index += 1) {
        const pixel = chart.convertToPixel({ dataIndex: index }, { paneId: PANE });
        if (Array.isArray(pixel) || pixel.x == null) continue;
        const timestamp = Date.parse(bars[index].bar_time.replace(" ", "T"));
        samples.push({ x: pixel.x, value: indexed.profits.get(timestamp)?.returnPct ?? null });
      }
      // 主图叠加：动态持仓成本摊薄曲线、期初持仓均价虚线、回本点与止盈点标记。
      let costOverlay: CostOverlay | null = null;
      if (data?.equity_curve?.length) {
        const barIndexByDate = new Map<string, number>();
        bars.forEach((bar, i) => barIndexByDate.set(bar.bar_time.slice(0, 10), i));
        const segments: string[] = [];
        let openingLineY: number | null = null;
        let openingPriceLabel: string | null = null;
        if (data.opening_position && data.opening_position.units > 0) {
          const openAvg = data.opening_position.cost / data.opening_position.units;
          const anchorPoint = data.equity_curve[0];
          const anchorIdx = barIndexByDate.get(anchorPoint.date);
          const anchorBar = anchorIdx != null ? bars[anchorIdx] : undefined;
          const ratio = anchorBar && anchorPoint.price > 0 ? anchorBar.close / anchorPoint.price : 1;
          const px = chart.convertToPixel({ value: openAvg * ratio }, { paneId: "candle_pane", absolute: true });
          if (!Array.isArray(px) && px.y != null && px.y >= candle.top && px.y <= candle.top + candle.height) {
            openingLineY = px.y - candle.top;
            openingPriceLabel = `期初均价 ${formatNumber(openAvg)}`;
          }
        }
        let openSegment = false;
        for (const eq of data.equity_curve) {
          const idx = barIndexByDate.get(eq.date);
          if (idx == null || idx < Math.floor(range.realFrom) - 1 || idx > Math.ceil(range.realTo) + 1) continue;
          if (eq.average_cost == null || eq.price <= 0) {
            openSegment = false;
            continue;
          }
          const bar = bars[idx];
          const adjustedCost = eq.average_cost * (bar.close / eq.price);
          const px = chart.convertToPixel({ dataIndex: idx, value: adjustedCost }, { paneId: "candle_pane", absolute: true });
          if (Array.isArray(px) || px.x == null || px.y == null) {
            openSegment = false;
            continue;
          }
          const rx = (px.x - candle.left).toFixed(1);
          const ry = (px.y - candle.top).toFixed(1);
          segments.push(`${openSegment ? "L" : "M"}${rx},${ry}`);
          openSegment = true;
        }
        const annotations: OverlayAnnotation[] = [];
        const recDate = data.result.recovery_summary?.recovery_date ?? data.result.account_metrics?.first_recovery_date ?? null;
        if (recDate) {
          const idx = barIndexByDate.get(recDate);
          if (idx != null && idx >= Math.floor(range.realFrom) && idx <= Math.ceil(range.realTo)) {
            const px = chart.convertToPixel({ dataIndex: idx, value: bars[idx].high }, { paneId: "candle_pane", absolute: true });
            if (!Array.isArray(px) && px.x != null && px.y != null) {
              annotations.push({
                x: px.x - candle.left,
                y: Math.max(14, px.y - candle.top - 18),
                label: "回本",
                kind: "recovery",
                title: `历史回本日：${recDate}`,
              });
            }
          }
        }
        for (const tp of data.take_profit_events ?? []) {
          const idx = barIndexByDate.get(tp.date);
          if (idx == null || idx < Math.floor(range.realFrom) || idx > Math.ceil(range.realTo)) continue;
          const px = chart.convertToPixel({ dataIndex: idx, value: bars[idx].high }, { paneId: "candle_pane", absolute: true });
          if (!Array.isArray(px) && px.x != null && px.y != null) {
            annotations.push({
              x: px.x - candle.left,
              y: Math.max(14, px.y - candle.top - 22),
              label: "止盈",
              kind: "take_profit",
              title: `${tp.date} 止盈卖出 · 落袋 ${formatNumber(tp.proceeds)} ${currency}（+${tp.cycle_return_pct.toFixed(1)}%）`,
            });
          }
        }
        if (segments.length > 0 || openingLineY != null || annotations.length > 0) {
          costOverlay = { costPath: segments.join(" "), openingLineY, openingPriceLabel, annotations };
        }
      }
      setView({ chart, source: indexed, candle, profit, markers, costOverlay, returns: profit ? buildDcaReturnPlot(samples, profit.height) : null });
    };
    const schedule = () => {
      if (frame != null) window.cancelAnimationFrame(frame);
      frame = window.requestAnimationFrame(refresh);
    };
    if (showProfitPane) chart.overrideIndicator({ name: INDICATOR, extendData: indexed.profits }, PANE, schedule);
    const actions = [ActionType.OnZoom, ActionType.OnScroll, ActionType.OnVisibleRangeChange, ActionType.OnDataReady, ActionType.OnPaneDrag];
    actions.forEach((action) => chart.subscribeAction(action, schedule));
    const crosshair = (payload?: { dataIndex?: number }) => setHoverDate(payload?.dataIndex == null ? null : bars[payload.dataIndex]?.bar_time.slice(0, 10) ?? null);
    chart.subscribeAction(ActionType.OnCrosshairChange, crosshair);
    const observer = new ResizeObserver(schedule);
    const host = chart.getDom();
    if (host) observer.observe(host);
    const candleHost = chart.getDom("candle_pane");
    if (candleHost) observer.observe(candleHost);
    schedule();
    return () => {
      if (frame != null) window.cancelAnimationFrame(frame);
      observer.disconnect();
      actions.forEach((action) => chart.unsubscribeAction(action, schedule));
      chart.unsubscribeAction(ActionType.OnCrosshairChange, crosshair);
    };
  }, [chart, indexed, bars, showProfitPane, data, currency]);

  const currentView = view?.chart === chart && view?.source === indexed ? view : null;
  const point = hoverDate ? data?.equity_curve.find((p) => p.date === hoverDate) : data?.equity_curve.at(-1);
  const message = details.error ? `定投加载失败：${details.error}` : details.loading ? "正在计算定投交易与收益…"
    : data?.result.status === "unavailable" ? data.result.reason : !data?.equity_curve.length ? "当前区间暂无收益数据" : null;
  return <>
    {currentView && <>
      <div className="kline-dca-trades" data-testid="kline-dca-trades" aria-label={`${label}买入与跳过计划`}
        style={{ left: currentView.candle.left, top: currentView.candle.top, width: currentView.candle.width, height: currentView.candle.height }}>
        <svg aria-hidden="true" width="100%" height="100%">
          {currentView.costOverlay?.openingLineY != null && (
            <g className="kline-dca-opening-cost">
              <line x1={0} y1={currentView.costOverlay.openingLineY} x2={currentView.candle.width} y2={currentView.costOverlay.openingLineY} />
              {currentView.costOverlay.openingPriceLabel && (
                <text x={Math.max(8, currentView.candle.width - 8)} y={Math.max(12, currentView.costOverlay.openingLineY - 4)} textAnchor="end">
                  {currentView.costOverlay.openingPriceLabel}
                </text>
              )}
            </g>
          )}
          {currentView.costOverlay?.costPath && (
            <path className="kline-dca-cost-line" d={currentView.costOverlay.costPath} fill="none" />
          )}
          {currentView.markers.map((marker) => <g key={marker.row.sequence} className={marker.row.status === "skipped" ? "is-skipped" : undefined}>
            <line x1={marker.anchorX - currentView.candle.left} y1={marker.anchorY - currentView.candle.top} x2={marker.x - currentView.candle.left} y2={marker.y - currentView.candle.top} />
            <circle cx={marker.anchorX - currentView.candle.left} cy={marker.anchorY - currentView.candle.top} r={marker.compact ? 1.5 : 3} />
          </g>)}
        </svg>
        {currentView.costOverlay?.annotations.map((ann, idx) => (
          <span
            key={`${ann.kind}-${idx}`}
            className={`kline-dca-chart-badge is-${ann.kind}`}
            title={ann.title}
            style={{ left: ann.x, top: ann.y }}
          >
            {ann.label}
          </span>
        ))}
        {data && currentView.markers.map((marker) => <TradeMarker key={`${strategy}:${marker.row.sequence}`} marker={marker} candle={currentView.candle}
          label={label} data={data} automaticBase={parameters.base_quantity == null}
          pinned={pinnedTrade?.data === data && pinnedTrade.sequence === marker.row.sequence}
          selected={workspace.state.focus?.source === workspace.sourceKey() && workspace.state.focus.sequence === marker.row.sequence}
          onRecords={() => workspace.openTradeRecord(marker.row)}
          onPin={(value) => setPinnedTrade(value ? { data, sequence: marker.row.sequence } : null)} />)}
      </div>
      {showProfitPane && currentView.profit && currentView.returns && <svg className="kline-dca-return-plot" data-testid="kline-dca-return-plot" role="img" aria-label="定投累计收益率曲线，左侧百分比刻度"
        data-point-count={currentView.returns.points.length}
        width={currentView.profit.width} height={currentView.profit.height}
        style={{ left: currentView.profit.left, top: currentView.profit.top }}>
        <path className="kline-dca-return-line" d={currentView.returns.path} />
        {currentView.returns.points.map((p, i) => <circle key={i} cx={p.x} cy={p.y} r={1.3} />)}
        {currentView.returns.ticks.map((tick) => <text key={tick.value} x={5} y={tick.y} dominantBaseline="middle">{formatPercent(tick.value)}</text>)}
      </svg>}
      {showProfitPane && currentView.profit && <section className="kline-dca-profit-heading" aria-label="定投收益金额与收益率副图" data-testid="kline-dca-profit-pane"
        data-point-count={indexed.profits.size} data-strategy={strategy} data-source="history"
        style={{ left: currentView.profit.left + 8, top: currentView.profit.top + 4, width: Math.max(0, currentView.profit.width - 16) }}>
        <div><strong>{label} · {profitLabel}</strong><span>{point?.date ?? hoverDate ?? ""}{onCloseProfit && <PaneCloseButton label="定投收益" onClose={onCloseProfit} />}</span></div>
        <div className="kline-dca-profit-legend">
          <span className="kline-dca-profit-value" title={`${context?.start_date} ～ ${context?.end_date}；持仓市值＋现金－累计注资`}><i />金额（右轴 {currency}）<b>{point ? formatNumber(point.profit) : "—"}</b></span>
          <span className="kline-dca-return-value" title="累计收益金额 ÷ 累计注资 × 100%，与定投明细一致"><i />收益率（左轴）<b>{formatPercent(point?.return_pct)}</b></span>
        </div>
        {message && <p role={details.error ? "alert" : "status"}>{message}{details.error && <button type="button" onClick={details.refresh}>重试</button>}</p>}
      </section>}
    </>}
  </>;
}
