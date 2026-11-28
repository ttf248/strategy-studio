// 验证 signals-preview-view 里的 resolvePresetApplication，
// 以及"重新点已选中预设"的修复路径（onSelect 通路模拟）。

import assert from "node:assert/strict";
import test from "node:test";

import {
  resolvePresetApplication,
  type ResolvedPresetApplication,
} from "../../src/lib/signal-segment-presets";
import { SIGNAL_COUNT_PRESETS, SIGNAL_COUNT_UNLIMITED } from "../../src/components/signals/utils";

const baseResolved = (overrides: Partial<ResolvedPresetApplication>) =>
  ({
    signalKey: "merla_trend_sma_6_13",
    scope: "",
    closedFilter: "all" as const,
    direction: "all" as const,
    days: 60,
    startYear: null,
    endYear: null,
    startDate: null,
    endDate: null,
    sort: "direction_return:desc",
    eventType: "",
    minHoldingDays: undefined,
    minReturn: undefined,
    minWinRate: undefined,
    minSignalCount: undefined,
    capitalLimits: {},
    includeSignalKey: false,
    includeScope: false,
    includeClosed: false,
    includeDirection: false,
    includeDays: false,
    includeEventType: false,
    includeMinHoldingDays: false,
    includeMinReturn: false,
    includeMinWinRate: false,
    includeMinSignalCount: false,
    includeCapitalLimits: false,
    ...overrides,
  }) as ResolvedPresetApplication;

test("完整 payload：把所有字段都包含在内", () => {
  const r = resolvePresetApplication({
    signal_key: "ema_cross_20_100",
    market: "CN",
    closed: true,
    direction: "buy",
    days: 20,
    sort_by: "start_time",
    sort_order: "asc",
  });
  assert.deepEqual(
    r,
    baseResolved({
      signalKey: "ema_cross_20_100",
      scope: "market:CN" as unknown as ResolvedPresetApplication["scope"],
      closedFilter: "closed",
      direction: "buy",
      days: 20,
      sort: "start_time:asc",
      includeSignalKey: true,
      includeScope: true,
      includeClosed: true,
      includeDirection: true,
      includeDays: true,
    }),
  );
});

test("空 payload：fallback 到默认值，include 全 false", () => {
  const r = resolvePresetApplication({});
  assert.deepEqual(
    r,
    baseResolved({}),
  );
  assert.equal(r.signalKey, "merla_trend_sma_6_13", "应回退默认 signal_key");
  assert.equal(r.days, 60, "应回退默认 60 天");
});

test("symbol_pool 优先于 market", () => {
  const r = resolvePresetApplication({
    market: "CN",
    symbol_pool: "us_core",
  });
  // symbol_pool 出现 → scope 应为 pool:*（pool 优先），includeScope 也应为 true
  assert.equal(r.scope, "pool:us_core");
  assert.equal(r.includeScope, true);
});

test("只有 market：scope 为 market:*", () => {
  const r = resolvePresetApplication({ market: "US" });
  assert.equal(r.scope, "market:US");
  assert.equal(r.includeScope, true);
});

test("closed=true / false 映射到 closed / open", () => {
  assert.equal(resolvePresetApplication({ closed: true }).closedFilter, "closed");
  assert.equal(resolvePresetApplication({ closed: false }).closedFilter, "open");
});

test("closed=null（应被 cleanPayload 剔除）后回退到 all", () => {
  // null 在前端 cleanPayload 阶段就会被过滤，所以这里直接传空对象。
  const r = resolvePresetApplication({});
  assert.equal(r.closedFilter, "all");
});

test("年份只在字段为数字时才使用，否则写 null", () => {
  assert.equal(resolvePresetApplication({ start_year: 2024 }).startYear, 2024);
  assert.equal(resolvePresetApplication({}).startYear, null);
});

test("sort_by 单独出现时，默认拼接 desc", () => {
  const r = resolvePresetApplication({ sort_by: "max_gain" });
  assert.equal(r.sort, "max_gain:desc");
});

test("sort_by + sort_order 都出现时按原顺序拼接", () => {
  const r = resolvePresetApplication({ sort_by: "end_time", sort_order: "asc" });
  assert.equal(r.sort, "end_time:asc");
});

test("清洗：null 与空字符串字段会被剔除，include 相应为 false", () => {
  const r = resolvePresetApplication({
    signal_key: null,
    market: null,
    symbol_pool: "",
    days: undefined,
  });
  assert.equal(r.includeSignalKey, false);
  assert.equal(r.includeScope, false);
  assert.equal(r.includeDays, false);
});

test("关键：再次点击已选中预设时，payload 重新进入 resolvePresetApplication，state 回退", () => {
  // 场景：用户先选 days=20 的预设；之后手动把 days 改成 60；再点回同一预设。
  // onChange 不会触发（值不变），但 onSelect 会重新进入 handleSelectPreset → resolvePresetApplication。
  const savedPayload = {
    signal_key: "ema_cross_20_100",
    days: 20,
    market: "CN",
    sort_by: "direction_return",
    sort_order: "desc" as const,
  };
  const r = resolvePresetApplication(savedPayload);
  assert.equal(r.days, 20, "重新应用后 days 应回到 20，而非用户手改的 60");
  assert.equal(r.signalKey, "ema_cross_20_100");
  assert.equal(r.includeDays, true);
  assert.equal(r.includeSignalKey, true);
  assert.equal(r.includeScope, true);
});

test("日期窗口：start_date / end_date 原样解析", () => {
  const r = resolvePresetApplication({
    start_date: "2023-06-01",
    end_date: "2024-06-30",
  });
  assert.equal(r.startDate, "2023-06-01");
  assert.equal(r.endDate, "2024-06-30");
});

test("日期窗口与年份窗口并存，互不覆盖", () => {
  // 旧 preset 只填年份，新字段为 null；新 preset 两个都填，应用时由服务层决定优先级。
  const r = resolvePresetApplication({
    start_year: 2023,
    end_year: 2024,
    start_date: "2024-01-01",
    end_date: "2024-12-31",
  });
  assert.equal(r.startYear, 2023);
  assert.equal(r.endYear, 2024);
  assert.equal(r.startDate, "2024-01-01");
  assert.equal(r.endDate, "2024-12-31");
});

test("日期格式非法时回退到 null（避免污染 UI）", () => {
  const r = resolvePresetApplication({
    start_date: "2024/01/01",
    end_date: "not-a-date",
  });
  assert.equal(r.startDate, null);
  assert.equal(r.endDate, null);
});

test("合约胜率：min_win_rate 整数原样解析，include 正确", () => {
  const r = resolvePresetApplication({ min_win_rate: 50 });
  assert.equal(r.minWinRate, 50);
  assert.equal(r.includeMinWinRate, true);
});

test("合约胜率：负值归零为 undefined（保留默认不限）", () => {
  const r = resolvePresetApplication({ min_win_rate: -5 });
  assert.equal(r.minWinRate, undefined);
  assert.equal(r.includeMinWinRate, true);
});

test("合约胜率：未设置则 include=false 且 undefined", () => {
  const r = resolvePresetApplication({});
  assert.equal(r.minWinRate, undefined);
  assert.equal(r.includeMinWinRate, false);
});

test("信号出现次数：min_signal_count 按 symbol 聚合阈值原样解析", () => {
  const r = resolvePresetApplication({ min_signal_count: 5 });
  assert.equal(r.minSignalCount, 5);
  assert.equal(r.includeMinSignalCount, true);
});

test("信号出现次数：无限制使用 Select 可回写的稳定值", () => {
  assert.equal(SIGNAL_COUNT_PRESETS[0]?.value, SIGNAL_COUNT_UNLIMITED);
  assert.notEqual(SIGNAL_COUNT_PRESETS[0]?.value, undefined);
});

test("资金限制：方案应用时保留各市场上限", () => {
  const r = resolvePresetApplication({ capital_limits: { US: 100000, HK: 500000 } });
  assert.deepEqual(r.capitalLimits, { US: 100000, HK: 500000 });
  assert.equal(r.includeCapitalLimits, true);
});
