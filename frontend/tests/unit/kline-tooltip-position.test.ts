import assert from "node:assert/strict";
import test from "node:test";
import { positionKlineTooltip } from "../../src/lib/kline-tooltip-position";

const bounds = { left: 8, top: 8, right: 472, bottom: 1192 };
const size = { width: 260, height: 240 };

test("底部退出曲线浮窗向上展开，保持鼠标间距", () => {
  assert.deepEqual(positionKlineTooltip({ x: 92, y: 1090 }, size, bounds), { left: 108, top: 834 });
});

test("右下角自动切换到左上方，左上角使用右下方", () => {
  assert.deepEqual(positionKlineTooltip({ x: 450, y: 1170 }, size, bounds), { left: 174, top: 914 });
  assert.deepEqual(positionKlineTooltip({ x: 10, y: 10 }, size, bounds), { left: 26, top: 26 });
});

test("使用实际内容高度，适应滚动后可见边界和狭窄图表", () => {
  const visible = { left: 8, top: 500, right: 292, bottom: 920 };
  for (const height of [160, 300, 404]) {
    const point = positionKlineTooltip({ x: 150, y: 850 }, { width: 260, height }, visible);
    assert.ok(point.left >= visible.left && point.left + 260 <= visible.right);
    assert.ok(point.top >= visible.top && point.top + height <= visible.bottom);
  }
});
