"use client";

/**
 * 子任务 5：内嵌 K 线 + 回测买卖点 marker + 收益率侧栏。
 *
 * 设计：
 * - 复用 ``KlineTradingChart`` 现有 K 线交互（自由拖拽、缩放、
 *   平移、指标叠加），通过新增的 ``externalTrades`` /
 *   ``enableMarkerPopover`` 两个 **optional** prop 接入回测交易点位
 *   + 浮盈/浮亏 popover；``/market-data/kline`` 页面保持零变化。
 * - K 线数据用 ``useKlineData`` 按 (symbol, interval, dataset_start,
 *   dataset_end, limit=12000) 调 ``/api/market-data/bars`` 拉取；
 *   ``dataset_start/end`` 直接来自 ``ReportDetail.dataset_start/end``
 *   （数据集中所有 K 线，与 validation 窗口解耦）。
 * - 把 ``trades[]`` 通过 ``useTradeMarkers`` 转 ``MarketDataSignalEvent``
 *   喂入 ``KlineTradingChart``；marker 上悬停显示"该笔成交的
 *   浮盈 / 浮亏 / 收益率"详情。
 */

import { memo, useMemo } from "react";
import { Empty, Skeleton } from "antd";

import { KlineTradingChart } from "@/components/market-data/kline-trading-chart";
import { useKlineData } from "@/hooks/use-kline-data";
import { useTradeMarkers, type BacktestTradeMarker } from "@/hooks/use-trade-markers";
import { RunMetricsSidebar } from "./run-metrics-sidebar";
import type { CliReportWindow } from "@/lib/api-types/research";

type KlineWithTradesProps = {
  symbol: string;
  interval: string;
  datasetStart: string;
  datasetEnd: string;
  trades: BacktestTradeMarker[];
  window: CliReportWindow | null;
  /** 报告级窗口级峰值字段（来自 summary_metrics.extra）。 */
  peakReturnPctInWindow?: number | null;
  troughReturnPctInWindow?: number | null;
  peakBarTimeInWindow?: string | null;
  troughBarTimeInWindow?: string | null;
  peakEquityInWindow?: number | null;
  troughEquityInWindow?: number | null;
  /** 标的显示名（侧栏 / K 线标题用）。 */
  symbolName?: string;
};

export function KlineWithTradesImpl({
  symbol,
  interval,
  datasetStart,
  datasetEnd,
  trades,
  window,
  peakReturnPctInWindow,
  troughReturnPctInWindow,
  peakBarTimeInWindow,
  troughBarTimeInWindow,
  peakEquityInWindow,
  troughEquityInWindow,
  symbolName,
}: KlineWithTradesProps) {
  const kline = useKlineData({
    symbol,
    interval,
    start: datasetStart || null,
    end: datasetEnd || null,
    limit: 12000,
  });

  // 提前把 trades 转 events，让 KlineTradingChart 拿到的 props 引用稳定，
  // 避免 marker 每次重新计算位置。
  const tradeMarkers = useTradeMarkers(trades);
  const stableEvents = useMemo(() => tradeMarkers.events, [tradeMarkers.events]);

  return (
    <section id="report-kline-section" className="report-kline-section section-card" data-testid="report-kline-section">
      <header className="report-kline-header">
        <h3 className="report-kline-title">
          K 线与回测买卖点 {window ? `· ${window.window_label}` : ""}
        </h3>
        <span className="report-kline-sub">
          {symbolName ? `${symbolName}（${symbol}）` : symbol} · {interval} ·{" "}
          {datasetStart} → {datasetEnd}
        </span>
      </header>
      <div className="report-kline-body">
        <div className="report-kline-canvas">
          {kline.loading ? (
            <Skeleton.Node active className="report-kline-skeleton" />
          ) : kline.error ? (
            <Empty description={`K 线拉取失败：${kline.error}`} />
          ) : kline.bars.length === 0 ? (
            <Empty description="该报告没有 K 线数据。" />
          ) : (
            <KlineTradingChart
              bars={kline.bars}
              interval={interval}
              chartMode="candlestick"
              indicatorPreset="none"
              signalPreset="none"
              indicatorSeries={{}}
              signalSeries={{}}
              externalTrades={trades}
              enableMarkerPopover
            />
          )}
        </div>
        <RunMetricsSidebar
          window={window}
          trades={trades}
          peakReturnPctInWindow={peakReturnPctInWindow}
          troughReturnPctInWindow={troughReturnPctInWindow}
          peakBarTimeInWindow={peakBarTimeInWindow}
          troughBarTimeInWindow={troughBarTimeInWindow}
          peakEquityInWindow={peakEquityInWindow}
          troughEquityInWindow={troughEquityInWindow}
          stableSignalCount={stableEvents.length}
        />
      </div>
    </section>
  );
}

// React.memo：父容器 report-detail-view 持有大量 state 任何 setState
// 都会让这里重渲染 (useKlineData 重拉 + useTradeMarkers 重算 events +
// 子 KlineTradingChart / RunMetricsSidebar 都 re-render)。
// 14 个 props 全部稳定 (字符串 / 数字 / null / trades 数组引用稳定)；
// prop 没变就跳过整个函数体。
export const KlineWithTrades = memo(KlineWithTradesImpl);
