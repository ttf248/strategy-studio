type Bounds = { left: number; top: number; right: number; bottom: number };

/** 坐标均相对图表；边界由图表与浏览器可视区的交集决定。 */
export function positionKlineTooltip(pointer: { x: number; y: number }, size: { width: number; height: number }, bounds: Bounds) {
  const gap = 16;
  const fit = (anchor: number, length: number, min: number, max: number) => {
    if (anchor + gap + length <= max) return anchor + gap;
    if (anchor - gap - length >= min) return anchor - gap - length;
    // 两侧都放不下时，选空间更大的一侧，再约束到可见边界。
    const proposed = max - anchor >= anchor - min ? anchor + gap : anchor - gap - length;
    return Math.max(min, Math.min(proposed, max - length));
  };
  return { left: fit(pointer.x, size.width, bounds.left, bounds.right),
    top: fit(pointer.y, size.height, bounds.top, bounds.bottom) };
}
