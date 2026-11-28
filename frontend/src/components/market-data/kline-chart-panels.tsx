"use client";

import { PaneCloseButton } from "./kline-pane-controls";
import { memo } from "react";
import type { Coordinate } from "klinecharts";
import { formatPercent } from "@/lib/format-utils";
import { formatKlineMagnitude } from "@/lib/kline-axis";
import { type BackendIndicatorLayer, type TradeMarkerPopoverContent, buildSvgPath, formatTooltipDateTime, formatPriceValue } from "@/lib/kline-chart-model";

export function TradeMarkerPopover({ content }: { content: TradeMarkerPopoverContent }) {
  return (
    <div className="kline-trade-marker-popover" data-testid="kline-trade-marker-popover">
      <div className="kline-trade-marker-popover-head">
        <strong>{content.side === "buy" ? "买入" : "卖出"} · {content.trade_type || "回测成交"}</strong>
        <span>{formatTooltipDateTime(content.trade_time)}</span>
      </div>
      <dl>
        <div>
          <dt>成交价</dt>
          <dd>{formatPriceValue(content.price)}</dd>
        </div>
        <div>
          <dt>本笔盈亏</dt>
          <dd className={content.pnl != null && content.pnl > 0 ? "win-up" : content.pnl != null && content.pnl < 0 ? "win-down" : ""}>
            {content.pnl == null ? "—" : `${content.pnl > 0 ? "+" : ""}${content.pnl.toFixed(2)}`}
          </dd>
        </div>
        <div>
          <dt>持仓期最高浮盈</dt>
          <dd className="win-up">{formatPercent(content.peak_return_pct_in_position)}</dd>
        </div>
        <div>
          <dt>持仓期最深浮亏</dt>
          <dd className="win-down">{formatPercent(content.trough_return_pct_in_position)}</dd>
        </div>
      </dl>
    </div>
  );
}

export const BackendIndicatorPanel = memo(function BackendIndicatorPanel({ layer, onClose }: { layer: BackendIndicatorLayer; onClose: () => void }) {
  const width = 1000;
  const height = 112;
  const padding = { left: 44, right: 12, top: 12, bottom: 20 };
  const points = layer.lines.flatMap((line) => line.points);
  if (points.length === 0) return null;
  const timestamps = Array.from(new Set(points.map((point) => point.timestamp))).sort((left, right) => left - right);
  const xByTimestamp = new Map(
    timestamps.map((timestamp, index) => [
      timestamp,
      padding.left + (timestamps.length <= 1 ? 0 : (index / (timestamps.length - 1)) * (width - padding.left - padding.right)),
    ]),
  );
  const values = points.map((point) => point.value);
  const minValue = Math.min(...values, 0);
  const maxValue = Math.max(...values, 0);
  const valueSpan = maxValue === minValue ? 1 : maxValue - minValue;
  const yForValue = (value: number) => padding.top + ((maxValue - value) / valueSpan) * (height - padding.top - padding.bottom);
  const zeroY = yForValue(0);
  return (
    <div className="kline-backend-indicator-panel" role="region" aria-label={`${layer.label}副图`}>
      <div className="kline-backend-indicator-panel-head">
        <div className="kline-backend-indicator-title"><strong>{layer.label}</strong><PaneCloseButton label={layer.label} onClose={onClose} /></div>
        <span>{layer.lines.map((line) => line.label).join(" / ")}</span>
      </div>
      <svg viewBox={`0 0 ${width} ${height}`} preserveAspectRatio="none" className="kline-backend-indicator-svg">
        <line x1={padding.left} x2={width - padding.right} y1={zeroY} y2={zeroY} className="kline-backend-indicator-zero" />
        <text x={4} y={padding.top + 8} className="kline-backend-indicator-axis">{formatKlineMagnitude(maxValue)}</text>
        <text x={4} y={height - padding.bottom} className="kline-backend-indicator-axis">{formatKlineMagnitude(minValue)}</text>
        {layer.lines.map((line) => {
          if (line.renderKind === "bar") {
            const barWidth = Math.max(1, (width - padding.left - padding.right) / Math.max(80, timestamps.length));
            return (
              <g key={line.id}>
                {line.points.map((point) => {
                  const x = xByTimestamp.get(point.timestamp);
                  if (x == null) return null;
                  const y = yForValue(point.value);
                  return (
                    <rect
                      key={`${line.id}:${point.timestamp}`}
                      x={x - barWidth / 2}
                      y={Math.min(y, zeroY)}
                      width={barWidth}
                      height={Math.max(1, Math.abs(zeroY - y))}
                      fill={line.color}
                      opacity={0.42}
                    />
                  );
                })}
              </g>
            );
          }
          const path = buildSvgPath(
            line.points
              .map((point) => {
                const x = xByTimestamp.get(point.timestamp);
                return x == null ? null : { x, y: yForValue(point.value) };
              })
              .filter((point): point is Coordinate => point !== null),
          );
          return path ? <path key={line.id} d={path} stroke={line.color} className="kline-backend-indicator-line" /> : null;
        })}
      </svg>
    </div>
  );
});
