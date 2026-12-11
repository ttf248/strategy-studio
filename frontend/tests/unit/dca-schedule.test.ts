import assert from "node:assert/strict";
import test from "node:test";
import {
  TRADING_WEEKDAYS,
  applySchedulePreset,
  detectSchedulePreset,
  formatScheduleSummary,
} from "../../src/lib/dca-schedule";

test("按天、按周、按周几、按月与现有定投日程参数双向无损映射", () => {
  const base = { frequency: "weekly" as const, weekdays: [3, 5], month_day: 15 };
  assert.equal(detectSchedulePreset(base), "weekly_custom");
  assert.equal(formatScheduleSummary(base), "按周几 · 每周三、周五");

  const daily = applySchedulePreset(base, "daily");
  assert.equal(daily.frequency, "weekly");
  assert.deepEqual(daily.weekdays, [...TRADING_WEEKDAYS]);
  assert.equal(detectSchedulePreset(daily), "daily");
  assert.match(formatScheduleSummary(daily), /按天/);

  const weekly = applySchedulePreset(daily, "weekly_single");
  assert.equal(weekly.frequency, "weekly");
  assert.deepEqual(weekly.weekdays, [3]);
  assert.equal(detectSchedulePreset(weekly), "weekly_single");
  assert.equal(formatScheduleSummary(weekly), "按周 · 每周三");

  const customFromDaily = applySchedulePreset(daily, "weekly_custom");
  assert.deepEqual(customFromDaily.weekdays, [3, 5]);
  assert.equal(detectSchedulePreset(customFromDaily), "weekly_custom");

  const monthly = applySchedulePreset(base, "monthly");
  assert.equal(monthly.frequency, "monthly");
  assert.equal(monthly.month_day, 15);
  assert.equal(detectSchedulePreset(monthly), "monthly");
  assert.equal(formatScheduleSummary(monthly), "按月 · 每月 15 日");
});

test("按周模式在原有单日基础上保留原周几", () => {
  const mondayOnly = { frequency: "weekly" as const, weekdays: [1], month_day: 1 };
  assert.deepEqual(applySchedulePreset(mondayOnly, "weekly_single").weekdays, [1]);
  assert.equal(formatScheduleSummary(mondayOnly), "按周 · 每周一");
});
