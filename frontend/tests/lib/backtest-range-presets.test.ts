// Node 内置 ``node:test`` 单测：覆盖 backtest-range-presets 的关键路径。
// 使用项目统一的 TypeScript 测试加载器，不依赖 Node 原生 TS 支持。

import { test } from "node:test";
import assert from "node:assert/strict";
import dayjs from "dayjs";
import {
  BACKTEST_RANGE_PRESETS,
  formatBacktestDate,
  getBacktestRangePreset,
  parseBacktestDate,
  resolvePresetRange,
} from "../../src/lib/backtest-range-presets";

const ANCHOR = dayjs("2026-06-25");

test("BACKTEST_RANGE_PRESETS 暴露自定义与 5 个固定选项且顺序稳定", () => {
  assert.deepEqual(
    BACKTEST_RANGE_PRESETS.map((preset: { key: string }) => preset.key),
    ["custom", "last_6m", "last_1y", "last_3y", "last_5y", "last_10y"],
  );
});

test("resolvePresetRange 按今天向前回溯 N 年并输出 YYYY-MM-DD 字符串", () => {
  assert.deepEqual(resolvePresetRange("last_6m", ANCHOR), {
    start: "2025-12-25",
    end: "2026-06-25",
  });
  assert.deepEqual(resolvePresetRange("last_1y", ANCHOR), {
    start: "2025-06-25",
    end: "2026-06-25",
  });
  assert.deepEqual(resolvePresetRange("last_3y", ANCHOR), {
    start: "2023-06-25",
    end: "2026-06-25",
  });
  assert.deepEqual(resolvePresetRange("last_5y", ANCHOR), {
    start: "2021-06-25",
    end: "2026-06-25",
  });
  assert.deepEqual(resolvePresetRange("last_10y", ANCHOR), {
    start: "2016-06-25",
    end: "2026-06-25",
  });
});

test("resolvePresetRange 对 custom 返回空字符串与 undefined", () => {
  assert.deepEqual(resolvePresetRange("custom", ANCHOR), { start: undefined, end: "" });
});

test("resolvePresetRange 对未知 key 退回 custom", () => {
  const fallback = resolvePresetRange("nonsense", ANCHOR);
  assert.equal(fallback.end, "");
  assert.equal(fallback.start, undefined);
});

test("getBacktestRangePreset 对未知 key 返回第一个预设", () => {
  const preset = getBacktestRangePreset(undefined);
  assert.equal(preset.key, "custom");
});

test("formatBacktestDate 把 dayjs / 字符串 / 时间戳统一成 YYYY-MM-DD", () => {
  assert.equal(formatBacktestDate(dayjs("2025-01-01")), "2025-01-01");
  assert.equal(formatBacktestDate("2025-01-01"), "2025-01-01");
  assert.equal(formatBacktestDate(new Date("2025-01-01T08:00:00Z").toISOString()), "2025-01-01");
  assert.equal(formatBacktestDate(undefined), undefined);
  assert.equal(formatBacktestDate(""), undefined);
  assert.equal(formatBacktestDate(null), undefined);
});

test("formatBacktestDate 对非法输入返回 undefined", () => {
  assert.equal(formatBacktestDate("not-a-date"), undefined);
});

test("parseBacktestDate 把字符串还原成 dayjs 实例", () => {
  const parsed = parseBacktestDate("2025-01-02");
  assert.ok(parsed && parsed.isValid());
  assert.equal(parsed?.format("YYYY-MM-DD"), "2025-01-02");
});

test("parseBacktestDate 对空值或非法值返回 undefined", () => {
  assert.equal(parseBacktestDate(""), undefined);
  assert.equal(parseBacktestDate(undefined), undefined);
  assert.equal(parseBacktestDate(null), undefined);
  assert.equal(parseBacktestDate("not-a-date"), undefined);
});
