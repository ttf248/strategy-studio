import assert from "node:assert/strict";
import test from "node:test";
// @ts-expect-error Node 原生类型擦除需要显式扩展名。
import { resolveKlineTimeRange } from "../../src/lib/kline-time-range.ts";

const bars = (...dates: string[]) => dates.map((date) => ({ bar_time: `${date} 00:00:00` }));

test("时间范围以最新行情而非当前日期回溯，并跳过休市日期", () => {
  assert.deepEqual(resolveKlineTimeRange(bars("2025-04-24", "2025-04-28", "2025-10-26"), 6), { from: 1, to: 3 });
});

test("半年跨月末及一年跨闰日时，截止到目标月最后一天", () => {
  assert.deepEqual(resolveKlineTimeRange(bars("2024-02-28", "2024-02-29", "2024-03-01", "2024-08-31"), 6), { from: 1, to: 4 });
  assert.deepEqual(resolveKlineTimeRange(bars("2023-02-27", "2023-02-28", "2023-03-01", "2024-02-29"), 12), { from: 1, to: 4 });
});

test("较长范围和单根行情展示全部可用数据，空数据和无效参数不生成区间", () => {
  assert.deepEqual(resolveKlineTimeRange(bars("2025-01-01", "2026-01-01"), 120), { from: 0, to: 2 });
  assert.deepEqual(resolveKlineTimeRange(bars("2026-01-01"), 6), { from: 0, to: 1 });
  assert.equal(resolveKlineTimeRange([], 6), null);
  assert.equal(resolveKlineTimeRange(bars("invalid"), 6), null);
  assert.equal(resolveKlineTimeRange(bars("2026-01-01"), 0), null);
});
