"use client";

import { Popover } from "antd";
import { ActionType, DomPosition, type Chart } from "klinecharts";
import { useEffect, useMemo, useState } from "react";
import type { RecentSignalSegment } from "@/lib/api-types/signals";
import { formatFractionAsPercent } from "@/lib/format-utils";
import { indexSignalSegments, layoutSegmentCards, type IndexedSignalSegment } from "@/lib/kline-segments";
import type { KlinePaneBounds } from "@/lib/kline-geometry";
import { MetricCalculationPopover } from "@/components/signals/metric-calculation-popover";

const pct = (value: number | null) => formatFractionAsPercent(value, { signed: "always" });
const tone = (value: number | null) => value == null ? "is-neutral" : value >= 0 ? "is-positive" : "is-negative";
const price = (value: number | null) => value == null ? "—" : value.toFixed(3);
const endDate = (item: RecentSignalSegment) => (item.signal_status === 1 ? item.latest_date : item.end_time)?.slice(0, 10) || "—";

function SegmentDetails({ item, partial }: { item: RecentSignalSegment; partial: boolean }) {
  return (
    <div className="kline-segment-details" data-testid="kline-segment-details">
      <strong>{item.signal_label} · {item.direction_label}</strong>
      <p>{item.start_time.slice(0, 10)} ~ {endDate(item)} · {item.signal_status === 1 ? "进行中" : "已闭环"} · {item.holding_days ?? "—"}天</p>
      <p>入场 {price(item.start_price)} → {item.signal_status === 1 ? "最新" : "离场"} {price(item.signal_status === 1 ? item.latest_close : item.end_price)}</p>
      <dl>
        {([
          ["interval_return", "区间收益", item.direction_return, endDate(item)],
          ["max_gain", "最大浮盈", item.max_gain, item.max_time?.slice(0, 10)],
          ["max_drawdown", "最大回撤", item.max_drawdown, item.max_drawdown_time?.slice(0, 10)],
        ] as const).map(([kind, label, value, date]) => (
          <div key={kind}>
            <dt>{label}</dt>
            <dd className={tone(value)}><MetricCalculationPopover item={item} kind={kind}>{pct(value)}</MetricCalculationPopover><small>{date || "—"}</small></dd>
          </div>
        ))}
      </dl>
      <p className="kline-segment-details-note">{partial ? "当前仅显示部分区间，指标仍为完整信号段数据。" : "指标与右侧信号段表格一致。"}{item.signal_status === 1 ? "进行中收益按最新价格盯市。" : ""}</p>
    </div>
  );
}

type ProjectedSegment = IndexedSignalSegment & {
  left: number;
  right: number;
  partial: boolean;
};

export function KlineSegmentOverlay({ chart, bars, segments }: {
  chart: Chart | null;
  bars: readonly { bar_time: string }[];
  segments: RecentSignalSegment[];
}) {
  const indexed = useMemo(() => indexSignalSegments(segments, bars), [bars, segments]);
  const [view, setView] = useState<{ chart: Chart; source: IndexedSignalSegment[]; pane: KlinePaneBounds; segments: ProjectedSegment[] } | null>(null);
  useEffect(() => {
    if (!chart) return;
    let frame: number | null = null;
    const refresh = () => {
      frame = null;
      const pane = chart.getSize("candle_pane", DomPosition.Main);
      if (!pane || pane.width <= 0 || pane.height <= 0) return;
      const range = chart.getVisibleRange();
      const halfBar = chart.getBarSpace() / 2;
      const projected = indexed.flatMap((entry) => {
        if (entry.endIndex < range.realFrom || entry.startIndex >= range.realTo) return [];
        const points = chart.convertToPixel([{ dataIndex: entry.startIndex }, { dataIndex: entry.endIndex }], { paneId: "candle_pane" });
        if (!Array.isArray(points) || typeof points[0]?.x !== "number" || typeof points[1]?.x !== "number") return [];
        const start = points[0].x - halfBar;
        const end = points[1].x + halfBar;
        const left = Math.max(0, start);
        const right = Math.min(pane.width, end);
        if (right <= left) return [];
        return [{ ...entry, left, right, partial: entry.startsBeforeData || entry.endsAfterData || start < 0 || end > pane.width }];
      });
      setView({ chart, source: indexed, pane: { left: pane.left, top: pane.top, width: pane.width, height: pane.height }, segments: projected });
    };
    const schedule = () => {
      if (frame !== null) window.cancelAnimationFrame(frame);
      frame = window.requestAnimationFrame(refresh);
    };
    const actions = [ActionType.OnZoom, ActionType.OnScroll, ActionType.OnVisibleRangeChange, ActionType.OnDataReady, ActionType.OnPaneDrag];
    actions.forEach((action) => chart.subscribeAction(action, schedule));
    const observer = new ResizeObserver(schedule);
    const host = chart.getDom();
    if (host) observer.observe(host);
    schedule();
    return () => {
      if (frame !== null) window.cancelAnimationFrame(frame);
      observer.disconnect();
      actions.forEach((action) => chart.unsubscribeAction(action, schedule));
    };
  }, [chart, indexed]);

  if (!view || view.chart !== chart || view.source !== indexed || !view.segments.length) return null;
  const cards = layoutSegmentCards(view.segments, view.pane.width);
  const lanes = Math.max(...cards.map((card) => card.lane)) + 1;
  const rowHeight = Math.min(88, Math.max(24, view.pane.height * 0.4 / lanes));
  return (
    <div className="kline-segment-overlay" style={{ left: view.pane.left, top: view.pane.top, width: view.pane.width, height: view.pane.height }} data-testid="kline-segment-overlay">
      {cards.map((card) => {
        const segment = view.segments[card.index];
        const item = segment.item;
        const compact = card.width < 180 || rowHeight < 80;
        const top = 36 + card.lane * rowHeight;
        return (
          <div key={item.segment_id}>
            <div className={`kline-segment-band ${tone(item.direction_return)}`} style={{ left: segment.left, width: segment.right - segment.left, top: top + (compact ? 24 : 78), bottom: 12 }} />
            <Popover trigger={["hover", "focus", "click"]} placement="bottom" content={<SegmentDetails item={item} partial={segment.partial} />}>
              <button
                type="button"
                className={`kline-segment-card ${tone(item.direction_return)}${compact ? " is-compact" : ""}`}
                style={{ left: card.left, top, width: card.width }}
                data-segment-id={item.segment_id}
                aria-label={`${item.signal_label} ${item.start_time.slice(0, 10)} 至 ${endDate(item)}：区间收益 ${pct(item.direction_return)}，最大浮盈 ${pct(item.max_gain)}，最大回撤 ${pct(item.max_drawdown)}`}
                onPointerDown={(event) => event.stopPropagation()}
                onClick={(event) => event.stopPropagation()}
              >
                {compact ? <span>{item.signal_status === 1 ? "持仓 " : ""}{pct(item.direction_return)}</span> : <>
                  <span className="kline-segment-card-heading"><b>{item.direction_label} · {item.signal_label}</b><small>{item.holding_days ?? "—"}天</small></span>
                  <span className="kline-segment-card-dates">{item.start_time.slice(0, 10)} ~ {endDate(item)}{item.signal_status === 1 ? " · 进行中" : ""}{segment.partial ? " · 部分可见" : ""}</span>
                  <span className="kline-segment-card-metrics">
                    <span><small>区间收益</small><strong className={tone(item.direction_return)}>{pct(item.direction_return)}</strong></span>
                    <span><small>最大浮盈</small><strong className={tone(item.max_gain)}>{pct(item.max_gain)}</strong></span>
                    <span><small>最大回撤</small><strong className={tone(item.max_drawdown)}>{pct(item.max_drawdown)}</strong></span>
                  </span>
                </>}
              </button>
            </Popover>
          </div>
        );
      })}
    </div>
  );
}
