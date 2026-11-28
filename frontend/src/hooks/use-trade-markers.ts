"use client";

import { useMemo } from "react";
import type { MarketDataSignalEvent } from "@/lib/api-types/market-data";

/**
 * `BacktestReport.trades[]` 在前端 K 线图上叠加买卖点 marker。
 *
 * 后端 ``fetch_report_detail`` 返回的 ``trades`` 字段是策略引擎产出的成交
 * 明细（每行 = 一笔平仓），与 ``MarketDataSignalEvent``（信号事件：仅金叉
 * / 死叉等）口径不同。前端想在 K 线图上同时显示"信号事件 + 实际成交
 * marker"，需要把 ``trades`` 转换为 ``MarketDataSignalEvent`` 形态，再
 * 走 klinecharts 现有的 marker 渲染通道。
 *
 * 子任务 0 阶段：仅做基础转换（buy/sell → golden_cross/death_cross）。
 * 子任务 1 完成后：trade 上新增的 ``peak_*_in_position`` 等持仓期峰值
 * 字段会通过 ``values`` 透传给 marker popover 使用。
 *
 * 复用规则：KlineTradingChart 现有 marker 渲染只识别 ``event_type`` 匹配
 * ``/buy|golden|rebound|breakout/i`` 视为 buy，匹配 ``/sell|death/i``
 * 视为 sell（kline-trading-chart.tsx:448-454）。这里产出 ``golden_cross`` /
 * ``death_cross`` 即可命中。
 */

export type BacktestTradeMarker = {
  trade_time: string;
  side: "buy" | "sell" | string;
  price: number;
  trade_type: string;
  note: string;
  pnl: number | null;
  /** 持仓期间浮盈峰值（百分比），子任务 1 落库后才有；null 表示未记录。 */
  peak_return_pct_in_position?: number | null;
  /** 持仓期间浮亏谷值（百分比），子任务 1 落库后才有；null 表示未记录。 */
  trough_return_pct_in_position?: number | null;
  /** 浮盈峰值时点（ISO 字符串），子任务 1 落库后才有。 */
  peak_bar_time_in_position?: string | null;
  /** 浮亏谷值时点（ISO 字符串），子任务 1 落库后才有。 */
  trough_bar_time_in_position?: string | null;
};

export type EnrichedTradeMarker = BacktestTradeMarker & {
  /** marker 对应的 event_type 字符串，喂给 KlineTradingChart。 */
  marker_event_type: "golden_cross" | "death_cross";
  /** popover 标题行。 */
  marker_label: string;
  /** 持仓天数（粗算：trade_time - entry 推断），子任务 1 落库后才有。 */
  holding_days: number | null;
};

export type UseTradeMarkersResult = {
  /** 给 KlineTradingChart 当作 events 喂入的列表。 */
  events: MarketDataSignalEvent[];
  /** 富化后的 trade 列表，给 marker popover 使用。 */
  enriched: EnrichedTradeMarker[];
};

/**
 * 把 ``BacktestTradeMarker[]`` 转成 K 线 marker。
 *
 * 行为约定：
 *
 * - ``side === "buy"`` 映射为 ``golden_cross``（红 / 买）；
 * - ``side === "sell"`` 映射为 ``death_cross``（绿 / 卖）；
 * - 其它 ``side`` 视作中性（不做颜色映射），保留原 event_type；
 * - ``values`` 字段携带 trade 元数据，前端 popover 可以读取。
 */
export function useTradeMarkers(trades: BacktestTradeMarker[] | undefined | null): UseTradeMarkersResult {
  return useMemo(() => buildTradeMarkers(trades ?? []), [trades]);
}

/**
 * 纯函数版本，方便 React 组件外复用（测试 / 未来 Web Worker）。
 */
export function buildTradeMarkers(trades: BacktestTradeMarker[]): UseTradeMarkersResult {
  if (trades.length === 0) {
    return { events: [], enriched: [] };
  }
  // 按时间升序：marker 渲染依赖 klinecharts 时间轴稳定顺序。
  const sorted = [...trades].sort((left, right) => left.trade_time.localeCompare(right.trade_time));
  const enriched: EnrichedTradeMarker[] = sorted.map((trade) => {
    const isBuy = trade.side === "buy";
    const marker_event_type: "golden_cross" | "death_cross" = isBuy ? "golden_cross" : "death_cross";
    const pnlText = trade.pnl == null ? "—" : trade.pnl.toFixed(2);
    const marker_label = `${isBuy ? "买" : "卖"} · ${trade.trade_type || trade.side} · pnl ${pnlText}`;
    return {
      ...trade,
      marker_event_type,
      marker_label,
      holding_days: null,
    };
  });
  // ``values`` 字段类型约束为 ``Record<string, number | null>``（api.ts:526），
  // 因此非数字字段（trade_type / 时间戳）放在 ``label`` 中，浮盈/浮亏保留为数字。
  const events: MarketDataSignalEvent[] = enriched.map((trade) => ({
    bar_time: trade.trade_time,
    event_type: trade.marker_event_type,
    label: trade.marker_label,
    price: trade.price,
    values: {
      pnl: trade.pnl,
      peak_return_pct_in_position: trade.peak_return_pct_in_position ?? null,
      trough_return_pct_in_position: trade.trough_return_pct_in_position ?? null,
    },
  }));
  return { events, enriched };
}
