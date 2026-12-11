const assert = require("node:assert/strict");
const { test } = require("node:test");
const Module = require("node:module");

test("报告 K 线真实 hook 传出正确的 symbol、周期、日期和 limit", () => {
  const original = Module._load;
  let captured;
  let useKlineData;
  try {
    Module._load = function (id, ...args) {
      if (id === "@/lib/api-resource") return { useApiResource: (key, path, options) => {
        captured = { key, path, options };
        return { data: [], loading: false, error: null, refresh() {} };
      } };
      return original.call(this, id, ...args);
    };
    ({ useKlineData } = require("../../src/hooks/use-kline-data.ts"));
  } finally { Module._load = original; }
  useKlineData({ symbol: "510300.SS", interval: "1d", start: "2020-01-01", end: "2026-01-01" });
  assert.deepEqual(Object.fromEntries(new URL(captured.path, "http://localhost").searchParams), {
    symbol: "510300.SS", interval: "1d", start: "2020-01-01", end: "2026-01-01", limit: "12000",
  });
  useKlineData({ symbol: "SPY", interval: "15m" });
  assert.deepEqual(Object.fromEntries(new URL(captured.path, "http://localhost").searchParams), { symbol: "SPY", interval: "15m", limit: "12000" });
  useKlineData({ symbol: "SPY", interval: "1d", enabled: false });
  assert.equal(captured.options.enabled, false);
  assert.equal(captured.path, "");
});
