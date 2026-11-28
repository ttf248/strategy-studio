"use client";

import { useEffect, useMemo, useState } from "react";
import { ActionType, DomPosition, type Chart } from "klinecharts";
import type { MarketDataPriceBar } from "@/lib/api-types/market-data";
import { scenarioPriceConnection } from "@/lib/dca-scenario-chart";

const priceFormat = new Intl.NumberFormat("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 4 });

export function KlineScenarioBoundary({ chart, bars, valuationDate }: { chart: Chart | null; bars: MarketDataPriceBar[]; valuationDate: string }) {
  const connection = useMemo(() => scenarioPriceConnection(bars, valuationDate), [bars, valuationDate]);
  const [position, setPosition] = useState<{ left: number; top: number; width: number; height: number; anchorY: number | null; anchorX: number } | null>(null);
  useEffect(() => {
    if (!chart) return;
    let frame = 0;
    const refresh = () => {
      const index = connection?.index ?? -1;
      const pane = chart.getSize("candle_pane", DomPosition.Main);
      const pixel = index < 0 ? null : chart.convertToPixel({ dataIndex: index }, { paneId: "candle_pane", absolute: true });
      if (!pane || !pixel || Array.isArray(pixel) || pixel.x == null || pixel.x >= pane.left + pane.width) { setPosition(null); return; }
      const left = Math.max(pane.left, pixel.x - chart.getBarSpace() / 2);
      const anchor = chart.convertToPixel({ dataIndex: index, value: connection!.open }, { paneId: "candle_pane", absolute: true });
      const y = !Array.isArray(anchor) ? anchor.y : null;
      const anchorY = pixel.x >= pane.left && y != null && y >= pane.top && y <= pane.top + pane.height ? y - pane.top : null;
      setPosition({ left, top: pane.top, width: Math.max(0, pane.left + pane.width - left), height: pane.height, anchorY, anchorX: pixel.x - left });
    };
    const schedule = () => { cancelAnimationFrame(frame); frame = requestAnimationFrame(refresh); };
    const actions = [ActionType.OnDataReady, ActionType.OnZoom, ActionType.OnScroll, ActionType.OnVisibleRangeChange, ActionType.OnPaneDrag];
    actions.forEach((action) => chart.subscribeAction(action, schedule));
    const observer = new ResizeObserver(schedule);
    const host = chart.getDom();
    if (host) observer.observe(host);
    schedule();
    return () => { cancelAnimationFrame(frame); observer.disconnect(); actions.forEach((action) => chart.unsubscribeAction(action, schedule)); };
  }, [chart, connection]);
  if (!position || !connection) return null;
  const { anchorY, anchorX, ...bounds } = position;
  return <div className={`kline-scenario-boundary${connection.connected ? "" : " is-disconnected"}`} style={bounds}
    data-testid="kline-scenario-boundary" data-history-close={connection.close} data-scenario-open={connection.open}
    data-connected={connection.connected} aria-label="历史与模拟行情衔接">
    <span><b>{connection.connected ? "情景模拟" : "价格衔接异常"} · {valuationDate} 之后</b>
      <small>历史收盘 {priceFormat.format(connection.close)} → 模拟开盘 {priceFormat.format(connection.open)}</small>
      <small>首日 {connection.nextDate} · 图上复权价</small></span>
    {anchorY != null && <i className="kline-scenario-price-anchor" style={{ top: anchorY, width: anchorX }} />}
  </div>;
}
