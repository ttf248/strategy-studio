"use client";

import { ActionType, DomPosition, type Chart, type Crosshair } from "klinecharts";
import { memo, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type RefObject } from "react";
import type { MarketDataPriceBar } from "@/lib/api-types/market-data";
import { toTimestamp, formatTooltipDateTime, formatPriceValue, formatVolumeValue,
  type BackendDisplayLine, type BackendIndicatorLayer, type ChartSignalEvent, type HoverTooltipState } from "@/lib/kline-chart-model";
import { indexKlineTooltip, lookupKlineTooltipMetrics, type KlineBarIndex } from "@/lib/kline-chart-index";
import type { DcaWorkspace } from "@/hooks/use-dca-workspace";
import { formatNumber, formatPercent, formatQuantity, strategyLabel } from "./dca-format";
import { positionKlineTooltip } from "@/lib/kline-tooltip-position";

/** 十字光标只更新自身；历史指标副图和交易图层不随鼠标移动重新渲染。 */
export const KlineHoverTooltip = memo(function KlineHoverTooltip({ chart, host, bars, index, lines, layers, events, pricePrecision, dcaWorkspace }: {
  chart: Chart | null; host: RefObject<HTMLDivElement | null>; bars: MarketDataPriceBar[];
  index: KlineBarIndex; lines: BackendDisplayLine[]; layers: BackendIndicatorLayer[]; events: ChartSignalEvent[];
  pricePrecision: number;
  dcaWorkspace?: DcaWorkspace;
}) {
  const [hoverTooltip, setHoverTooltip] = useState<(HoverTooltipState & { kind?: "dca-profit" | "dca-exit" }) | null>(null);
  const tooltipRef = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const root = host.current, tooltip = tooltipRef.current;
    if (!root || !tooltip || !hoverTooltip) return;
    const place = () => {
      const rect = root.getBoundingClientRect();
      const inset = 8;
      const bounds = { left: Math.max(0, -rect.left) + inset, top: Math.max(0, -rect.top) + inset,
        right: Math.min(root.clientWidth, window.innerWidth - rect.left) - inset,
        bottom: Math.min(root.clientHeight, window.innerHeight - rect.top) - inset };
      tooltip.style.maxWidth = `${Math.max(0, bounds.right - bounds.left)}px`;
      tooltip.style.maxHeight = `${Math.max(0, bounds.bottom - bounds.top)}px`;
      const position = positionKlineTooltip(hoverTooltip, { width: tooltip.offsetWidth, height: tooltip.offsetHeight }, bounds);
      tooltip.style.left = `${position.left}px`;
      tooltip.style.top = `${position.top}px`;
    };
    place();
    const observer = new ResizeObserver(place);
    observer.observe(root);
    observer.observe(tooltip);
    window.addEventListener("resize", place);
    window.addEventListener("scroll", place, true);
    return () => {
      observer.disconnect();
      window.removeEventListener("resize", place);
      window.removeEventListener("scroll", place, true);
    };
  }, [host, hoverTooltip]);
  const exitData = dcaWorkspace?.exitOverlay.resource.data;
  const profitData = dcaWorkspace?.chartDetails.data;
  const exitByDate = useMemo(() => new Map(exitData?.equity_curve.map(point => [point.date, point])), [exitData]);
  const profitByDate = useMemo(() => new Map(profitData?.equity_curve.map(point => [point.date, point])), [profitData]);
  const source = useMemo(() => ({ bars, index, pricePrecision, exitData, profitData, exitByDate, profitByDate,
    ...indexKlineTooltip(lines, layers, events) }), [bars, index, pricePrecision, lines, layers, events, exitData, profitData, exitByDate, profitByDate]);
  const sourceRef = useRef(source);
  useEffect(() => { sourceRef.current = source; }, [source]);
  const updateHoverTooltip = useCallback((payload?: unknown) => {
    const crosshair = payload as Crosshair | undefined;
    const root = host.current;
    if (!root || !crosshair?.paneId) {
      setHoverTooltip(null);
      return;
    }
    const source = sourceRef.current;
    const rawIndex = typeof crosshair.dataIndex === "number"
      ? crosshair.dataIndex
      : source.index.firstDataIndexByTimestamp.get(Number(crosshair.kLineData?.timestamp)) ?? -1;
    const bar = rawIndex >= 0 ? source.bars[rawIndex] : null;
    if (!bar) {
      setHoverTooltip(null);
      return;
    }
    const rect = root.getBoundingClientRect();
    const pane = chart?.getSize(crosshair.paneId, DomPosition.Main);
    const pointerX = Number(crosshair.x ?? crosshair.realX ?? rect.width / 2) + (pane?.left ?? 0);
    const pointerY = Number(crosshair.y ?? 36) + (pane?.top ?? 0);
    const x = pointerX;
    const y = pointerY;
    const exitRegion = root.querySelector('[data-kline-hover-source="dca-exit"]')?.getBoundingClientRect();
    const overExit = crosshair.paneId === "candle_pane" && exitRegion
      && pointerX + rect.left >= exitRegion.left && pointerX + rect.left <= exitRegion.right
      && pointerY + rect.top >= exitRegion.top && pointerY + rect.top <= exitRegion.bottom;
    const kind = crosshair.paneId === "dca_profit_pane" ? "dca-profit" : overExit ? "dca-exit" : null;
    if (kind) {
      const exit = kind === "dca-exit";
      const data = exit ? source.exitData : source.profitData;
      const point = (exit ? source.exitByDate : source.profitByDate).get(bar.bar_time.slice(0, 10));
      const quote = point?.exit_estimate;
      const value = exit ? quote?.net_profit : point?.profit;
      const rate = exit ? quote?.net_return_pct : point?.return_pct;
      const currency = data?.currency ?? "";
      const amount = (value: number | null | undefined) => `${formatNumber(value)}${currency ? ` ${currency}` : ""}`;
      setHoverTooltip({ x, y, kind, barTime: bar.bar_time,
        title: `${data ? strategyLabel(data.result.strategy, data.reference_symbol) : "定投"} · ${exit ? "退出估算" : "收益"} · ${bar.bar_time.slice(0, 10)}`,
        changeText: formatPercent(rate), changeTone: value == null || value === 0 ? "flat" : value > 0 ? "up" : "down",
        metrics: exit ? [
          { label: "净退出盈亏", value: amount(quote?.net_profit) },
          { label: "净收益率", value: formatPercent(quote?.net_return_pct) },
          { label: "累计注资", value: amount(quote?.invested_amount) },
          { label: "可取回总额", value: amount(quote?.estimated_exit_value) },
          { label: "卖出费用", value: amount(quote?.estimated_sell_fee) },
          { label: "滑点成本", value: amount(quote?.estimated_slippage_cost) },
        ] : [
          { label: "收益金额", value: amount(point?.profit) },
          { label: "收益率", value: formatPercent(point?.return_pct) },
          { label: "累计注资", value: amount(point?.invested_amount) },
          { label: "账户总资产", value: amount(point?.total_assets) },
          { label: "现金余额", value: amount(point?.cash_balance) },
          { label: "持有份额", value: formatQuantity(point?.units) },
        ], indicators: [], signals: (exit ? !quote : !point) ? ["该日暂无定投估值"] : [],
      });
      return;
    }
    const previousBar = rawIndex > 0 ? source.bars[rawIndex - 1] : null;
    const dayChange = previousBar ? bar.close - previousBar.close : bar.close - bar.open;
    const dayChangePct = previousBar && previousBar.close !== 0 ? (dayChange / previousBar.close) * 100 : null;
    const changeTone = dayChange > 0 ? "up" : dayChange < 0 ? "down" : "flat";
    const timestamp = toTimestamp(bar.bar_time);
    const indicatorMetrics = lookupKlineTooltipMetrics(source, timestamp);
    const eventLabels = source.signals.get(timestamp) ?? [];
    setHoverTooltip({
      x,
      y,
      barTime: bar.bar_time,
      title: `${bar.source === "dca-scenario" ? "情景模拟 · " : bar.source === "dca-valuation" ? "持仓估值 · " : ""}${formatTooltipDateTime(bar.bar_time)}`,
      changeText: `${dayChange >= 0 ? "+" : ""}${formatPriceValue(dayChange, source.pricePrecision)}${dayChangePct == null ? "" : ` (${dayChangePct >= 0 ? "+" : ""}${dayChangePct.toFixed(2)}%)`}`,
      changeTone,
      metrics: [
        { label: "开", value: formatPriceValue(bar.open, source.pricePrecision) },
        { label: "高", value: formatPriceValue(bar.high, source.pricePrecision) },
        { label: "低", value: formatPriceValue(bar.low, source.pricePrecision) },
        { label: "收", value: formatPriceValue(bar.close, source.pricePrecision) },
        { label: "量", value: formatVolumeValue(bar.volume) },
      ],
      indicators: indicatorMetrics.slice(0, 10),
      signals: eventLabels,
    });
  }, [host, chart]);
  useEffect(() => {
    if (!chart) return;
    const root = host.current;
    const leave = () => setHoverTooltip(null);
    chart.subscribeAction(ActionType.OnCrosshairChange, updateHoverTooltip);
    root?.addEventListener("pointerleave", leave);
    return () => {
      chart.unsubscribeAction(ActionType.OnCrosshairChange, updateHoverTooltip);
      root?.removeEventListener("pointerleave", leave);
    };
  }, [chart, host, updateHoverTooltip]);
  return hoverTooltip ? (
          <div
            ref={tooltipRef}
            className={`kline-hover-tooltip is-${hoverTooltip.changeTone}`}
            data-testid="kline-hover-tooltip"
            data-hover-source={hoverTooltip.kind ?? "kline"}
          >
            <header>
              <strong>{hoverTooltip.title}</strong>
              <span>{hoverTooltip.changeText}</span>
            </header>
            <div className="kline-hover-tooltip-grid">
              {hoverTooltip.metrics.map((item) => (
                <div key={item.label}>
                  <span>{item.label}</span>
                  <strong>{item.value}</strong>
                </div>
              ))}
            </div>
            {hoverTooltip.indicators.length > 0 ? (
              <div className="kline-hover-tooltip-section">
                {hoverTooltip.indicators.map((item) => (
                  <div key={`${item.label}:${item.value}`}>
                    <span>
                      {item.color ? <i style={{ backgroundColor: item.color }} /> : null}
                      {item.label}
                    </span>
                    <strong>{item.value}</strong>
                  </div>
                ))}
              </div>
            ) : null}
            {hoverTooltip.signals.length > 0 ? (
              <div className="kline-hover-tooltip-signals">
                {hoverTooltip.signals.map((label) => <span key={label}>{label}</span>)}
              </div>
            ) : null}
          </div>
        ) : null;
});
