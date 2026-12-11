type PriceBar = { low: number; high: number };
type VisibleRange = { from: number; to: number };
export type KlinePaneBounds = { left: number; top: number; width: number; height: number };

/** 长交易详情只占用标记一侧的空间，给箭头间隙、浮框内边距和屏幕边缘各留余量。 */
export function resolveTradePopoverLayout(anchor: { top: number; bottom: number }, viewportHeight: number): {
  placement: "top" | "bottom"; maxHeight: number;
} {
  const above = Math.max(0, anchor.top);
  const below = Math.max(0, viewportHeight - anchor.bottom);
  return {
    placement: above >= below ? "top" : "bottom",
    // 12px 箭头间隙 + 24px 容器上下内边距 + 12px 屏幕留白。
    maxHeight: Math.max(0, Math.min(640, Math.floor(Math.max(above, below)) - 48)),
  };
}

/** 实体约占柱间距的 72%，使用奇数像素使 1px 影线居中；密集视图保留 1px。 */
export function resolveKlineCandleBodyWidth(space: number): number {
  const width = Math.max(1, Math.floor(space * .72));
  return width % 2 === 0 ? width - 1 : width;
}

/** 日 K 的最小价幅按区间中价计算；扩大坐标范围，不修改行情价格。 */
export function resolveKlinePriceBounds(
  bars: readonly PriceBar[],
  range: VisibleRange,
  minimumSpanRatio: number,
): { min: number; max: number } | null {
  let min = Infinity;
  let max = -Infinity;
  const from = Math.max(0, Math.floor(range.from));
  const to = Math.min(bars.length, Math.ceil(range.to));
  for (let index = from; index < to; index += 1) {
    const bar = bars[index];
    if (!Number.isFinite(bar.low) || !Number.isFinite(bar.high)) continue;
    min = Math.min(min, bar.low);
    max = Math.max(max, bar.high);
  }
  if (!Number.isFinite(min) || !Number.isFinite(max)) return null;
  const center = (min + max) / 2;
  const minimumSpan = center === 0 ? .01 : Math.max(Math.abs(center) * 1e-6, Number.EPSILON);
  const halfSpan = Math.max(max - min, Math.abs(center) * minimumSpanRatio, minimumSpan) / 2;
  return { min: center - halfSpan, max: center + halfSpan };
}

/** 右侧留白时 KLineCharts 的 range.from 会停留在旧边界，必须以 realFrom/realTo 计算真实可视起止日期。 */
export function resolveVisibleKlineDateRange(
  bars: readonly { bar_time: string }[],
  range: { from: number; to: number; realFrom?: number; realTo?: number },
): { startDate: string; endDate: string } | null {
  if (bars.length === 0) return null;
  const rawFrom = Number.isFinite(range.realFrom) ? (range.realFrom as number) : range.from;
  const rawTo = Number.isFinite(range.realTo) ? (range.realTo as number) : range.to;
  const from = Math.max(0, Math.min(bars.length - 1, Math.floor(rawFrom)));
  const to = Math.max(from + 1, Math.min(bars.length, Math.ceil(rawTo)));
  const first = bars[from];
  const last = bars[to - 1];
  return first && last
    ? { startDate: first.bar_time.slice(0, 10), endDate: last.bar_time.slice(0, 10) }
    : null;
}

/** 锚点保持真实坐标，只移动文字；不可见的价格点不吸附到边缘。 */
export function resolveSignalMarkerPosition(
  point: { x: number; y: number },
  pane: KlinePaneBounds,
  label: { width: number; height: number; offset: number },
): { x: number; y: number; anchorX: number; anchorY: number } | null {
  const { x, y } = point;
  if (!Number.isFinite(x) || !Number.isFinite(y)
    || pane.width <= 0 || pane.height <= 0
    || x < pane.left || x > pane.left + pane.width
    || y < pane.top || y > pane.top + pane.height) return null;
  const halfWidth = Math.min(label.width / 2, pane.width / 2);
  const halfHeight = Math.min(label.height / 2, pane.height / 2);
  return {
    anchorX: x,
    anchorY: y,
    x: Math.max(pane.left + halfWidth, Math.min(pane.left + pane.width - halfWidth, x)),
    y: Math.max(pane.top + halfHeight, Math.min(pane.top + pane.height - halfHeight, y + label.offset)),
  };
}
