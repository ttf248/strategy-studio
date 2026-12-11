import assert from "node:assert/strict";
import { test } from "node:test";
import { buildKlineRouteQuery } from "../../src/components/market-data/use-kline-route";

const selection = {
  activeSymbol: "SPY", benchmarkSymbol: "510300.SS", selectedInterval: "1d", viewMode: "price" as const,
  focusEventDate: "2020-01-02", signalSelectionHydrated: false, routeSignalKeys: ["ema_cross_20_100"],
  resolvedSelectedSignalKeys: [], macroSelectionHydrated: false, routeMacroSelection: ["USD_CNY"], selectedMacroCodes: [],
};
test("目录尚未加载时 URL 保留带入的信号、焦点与宏观参数", () => {
  assert.deepEqual(Object.fromEntries(new URLSearchParams(buildKlineRouteQuery(selection))), {
    benchmark_symbol: "510300.SS", symbol: "SPY", interval: "1d", signal_key: "ema_cross_20_100", event_date: "2020-01-02", macro: "USD_CNY",
  });
});
test("目录已就绪时 URL 使用当前选择，空信号移除对应焦点日期", () => {
  assert.deepEqual(Object.fromEntries(new URLSearchParams(buildKlineRouteQuery({ ...selection, signalSelectionHydrated: true, macroSelectionHydrated: true }))),
    { benchmark_symbol: "510300.SS", symbol: "SPY", interval: "1d" });
});
