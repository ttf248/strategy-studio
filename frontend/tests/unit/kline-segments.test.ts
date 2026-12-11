import assert from "node:assert/strict";
import test from "node:test";
import type { RecentSignalSegment } from "../../src/lib/api-types/signals";
// @ts-expect-error Node 原生类型擦除需要显式扩展名。
import { indexSignalSegments, layoutSegmentCards } from "../../src/lib/kline-segments.ts";

function segment(values: Partial<RecentSignalSegment>): RecentSignalSegment {
  return { segment_id: 1, signal_status: 0, start_time: "2026-04-01", end_time: "2026-04-08", ...values } as RecentSignalSegment;
}
const bars = ["2026-04-02", "2026-04-03", "2026-04-07", "2026-04-08"].map((date) => ({ bar_time: `${date} 00:00:00` }));

test("跨越已加载 K 线边界的区间保留完整指标并标记裁切", () => {
  const item = segment({ start_time: "2026-03-01", end_time: "2026-05-01", direction_return: 0.1234, max_gain: 0.2 });
  const [indexed] = indexSignalSegments([item], bars);
  assert.equal(indexed.startIndex, 0);
  assert.equal(indexed.endIndex, 3);
  assert.equal(indexed.startsBeforeData, true);
  assert.equal(indexed.endsAfterData, true);
  assert.equal(indexed.item, item);
});

test("非交易日边界按交易日定位，不显示价格历史之外的区间", () => {
  const indexed = indexSignalSegments([
    segment({ start_time: "2026-04-04" }),
    segment({ segment_id: 2, start_time: "2025-01-01", end_time: "2025-12-31" }),
    segment({ segment_id: 3, start_time: "2027-01-01", end_time: "2027-12-31" }),
  ], bars);
  assert.equal(indexed.length, 1);
  assert.equal(indexed[0].startIndex, 2);
  assert.equal(indexed[0].endIndex, 3);
  assert.deepEqual(indexSignalSegments([segment({})], []), []);
});

test("进行中信号按最新观察日延伸，不受旧 end_time 截断", () => {
  const [indexed] = indexSignalSegments([segment({ signal_status: 1, end_time: "2026-04-03", latest_date: "2026-04-08" })], bars);
  assert.equal(indexed.endIndex, 3);
});

test("卡片不越出主图边缘，同一行卡片不会重叠", () => {
  const cards = layoutSegmentCards([{ left: 0, right: 8 }, { left: 2, right: 50 }, { left: 55, right: 450 }, { left: 590, right: 600 }], 600);
  for (const card of cards) {
    assert.ok(card.left >= 0);
    assert.ok(card.left + card.width <= 600);
    const previous = cards.filter((entry) => entry.lane === card.lane && entry.left < card.left).at(-1);
    if (previous) assert.ok(previous.left + previous.width + 6 <= card.left);
  }
  assert.ok(new Set(cards.map((card) => card.lane)).size > 1);
});
