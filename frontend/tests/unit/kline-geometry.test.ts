import assert from "node:assert/strict";
import test from "node:test";
// @ts-expect-error Node 原生类型擦除需要显式扩展名。
import { resolveKlineCandleBodyWidth, resolveKlinePriceBounds, resolveSignalMarkerPosition, resolveTradePopoverLayout, resolveVisibleKlineDateRange } from "../../src/lib/kline-geometry.ts";

test("长交易浮框在不同屏幕高度与标记位置始终留在触点一侧和视口内", () => {
  for (const viewportHeight of [320, 600, 800, 1000, 2160]) {
    for (const ratio of [0, .1, .4, .5, .7, 1]) {
      const top = (viewportHeight - 20) * ratio;
      const bottom = top + 20;
      const layout = resolveTradePopoverLayout({ top, bottom }, viewportHeight);
      const outerHeight = layout.maxHeight + 24;
      if (layout.placement === "top") {
        assert.ok(top - 12 - outerHeight >= 12);
      } else {
        assert.ok(bottom + 12 + outerHeight <= viewportHeight - 12);
      }
      assert.ok(layout.maxHeight > 0 && layout.maxHeight <= 640);
    }
  }
});

test("蜡烛实体在缩放时保持奇数像素、细影线居中与柱间留白，密集视图保留单像素", () => {
  for (const space of [.2, .9, 1, 2, 3, 5, 9, 12, 32, 50]) {
    const width = resolveKlineCandleBodyWidth(space);
    assert.ok(width >= 1);
    assert.equal(width % 2, 1);
    if (space > 3) assert.ok(width < space);
  }
  assert.equal(resolveKlineCandleBodyWidth(9), 5);
  assert.equal(resolveKlineCandleBodyWidth(32), 23);
});

test("窄幅日 K 至少覆盖中价的 20%，历史极值不影响当前可视范围", () => {
  const bounds = resolveKlinePriceBounds([
    { low: 1, high: 100 },
    { low: 3.99, high: 4.01 },
    { low: 4, high: 4.03 },
  ], { from: 1, to: 3 }, 0.2);
  assert.ok(bounds);
  assert.ok(Math.abs((bounds.max - bounds.min) / 4.01 - 0.2) < 1e-10);
  assert.ok(bounds.min < 3.99 && bounds.max > 4.03);
});

test("大幅波动完整展示，非日 K 可以保留自动价幅", () => {
  const bars = [{ low: 3, high: 5 }];
  assert.deepEqual(resolveKlinePriceBounds(bars, { from: 0, to: 1 }, 0.2), { min: 3, max: 5 });
  assert.deepEqual(resolveKlinePriceBounds([{ low: 3.99, high: 4.01 }], { from: 0, to: 1 }, 0), { min: 3.99, max: 4.01 });
});

test("空窗口和非法价格不生成范围，横盘仍有足够价幅", () => {
  assert.equal(resolveKlinePriceBounds([], { from: 0, to: 1 }, 0.2), null);
  assert.equal(resolveKlinePriceBounds([{ low: NaN, high: Infinity }], { from: 0, to: 1 }, 0.2), null);
  assert.deepEqual(resolveKlinePriceBounds([{ low: 4, high: 4 }], { from: 0, to: 1 }, 0.2), { min: 3.6, max: 4.4 });
});

test("低价标的按相对价格保留可视波动，不受固定一分钱价幅挤压", () => {
  const bounds = resolveKlinePriceBounds([{ low: .00004, high: .00005 }], { from: 0, to: 1 }, .2);
  assert.ok(bounds);
  assert.ok(bounds.min > 0);
  assert.ok(Math.abs(bounds.min - .00004) < 1e-12);
  assert.ok(Math.abs(bounds.max - .00005) < 1e-12);
  const flat = resolveKlinePriceBounds([{ low: .001, high: .001 }], { from: 0, to: 1 }, 0);
  assert.ok(flat && flat.max > flat.min && flat.min > 0);
});

const pane = { left: 0, top: 10, width: 600, height: 400 };
const label = { width: 38, height: 18, offset: 18 };

test("可视区外的历史点不会吸附到左边缘、价格轴或成交量区域", () => {
  for (const point of [{ x: -1, y: 100 }, { x: 601, y: 100 }, { x: 100, y: 411 }, { x: 100, y: 9 }, { x: NaN, y: 100 }]) {
    assert.equal(resolveSignalMarkerPosition(point, pane, label), null);
  }
});

test("买卖价格相同则锚点同高，标签偏移不改变实际价格位置", () => {
  const buy = resolveSignalMarkerPosition({ x: 100, y: 200 }, pane, label);
  const sell = resolveSignalMarkerPosition({ x: 109, y: 200 }, pane, { ...label, offset: -18 });
  assert.ok(buy && sell);
  assert.equal(buy.anchorY, sell.anchorY);
  assert.equal(sell.anchorX - buy.anchorX, 9);
  assert.equal(buy.y - sell.y, 36);
});

test("边缘只调整标签，价格锚点仍在原始 K 线坐标", () => {
  assert.deepEqual(resolveSignalMarkerPosition({ x: 2, y: 405 }, pane, label), {
    anchorX: 2, anchorY: 405, x: 19, y: 401,
  });
});

test("右侧留白时可视日期范围按 realFrom 与 realTo 动态推进，不滞留在旧起点", () => {
  const bars = [
    { bar_time: "2026-01-05 00:00:00" },
    { bar_time: "2026-01-06 00:00:00" },
    { bar_time: "2026-01-07 00:00:00" },
    { bar_time: "2026-01-08 00:00:00" },
    { bar_time: "2026-01-09 00:00:00" },
  ];
  assert.deepEqual(resolveVisibleKlineDateRange(bars, { from: 0, to: 5, realFrom: 2, realTo: 7 }), {
    startDate: "2026-01-07",
    endDate: "2026-01-09",
  });
  assert.deepEqual(resolveVisibleKlineDateRange(bars, { from: 0, to: 4, realFrom: -2, realTo: 4 }), {
    startDate: "2026-01-05",
    endDate: "2026-01-08",
  });
  assert.deepEqual(resolveVisibleKlineDateRange(bars, { from: 1, to: 4 }), {
    startDate: "2026-01-06",
    endDate: "2026-01-08",
  });
  assert.equal(resolveVisibleKlineDateRange([], { from: 0, to: 1 }), null);
});
