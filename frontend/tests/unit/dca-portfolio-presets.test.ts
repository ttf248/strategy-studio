import assert from "node:assert/strict";
import test from "node:test";
import { cleanPortfolioAllocations, deletePortfolioPreset, equalizeWeights, loadPortfolioPresets, loadRecentPortfolios,
  rememberPortfolio, savePortfolioPreset } from "../../src/components/dca-pools/dca-portfolio-presets";
import type { PortfolioBacktestRequest } from "../../src/lib/dca-portfolio";

function memoryStorage(): Storage {
  const data = new Map<string, string>();
  return { get length() { return data.size; }, clear: () => data.clear(), key: index => [...data.keys()][index] ?? null,
    getItem: key => data.get(key) ?? null, removeItem: key => { data.delete(key); }, setItem: (key, value) => { data.set(key, value); } };
}
const allocations = [{ symbol: " qqq ", weight: 6 }, { symbol: "QQQ", weight: 4 }, { symbol: "510300.ss", weight: 1 },
  { symbol: "SPY", weight: 0 }];

test("清洗代码、去重、排除零权重且支持等权", () => {
  const clean = cleanPortfolioAllocations(allocations);
  assert.deepEqual(clean, [{ symbol: "QQQ", weight: 6 }, { symbol: "510300.SS", weight: 1 }]);
  assert.deepEqual(equalizeWeights(clean), [{ symbol: "QQQ", weight: 1 }, { symbol: "510300.SS", weight: 1 }]);
  assert.equal(clean[0].weight, 6);
});

test("方案保存、重名覆盖、读取清洗和删除", () => {
  const data = memoryStorage();
  const saved = savePortfolioPreset({ name: " 两地宽基 ", allocations, base_amount: 2000,
    schedule: { frequency: "weekly", weekdays: [5, 3, 3, 8], month_day: 99 } }, data);
  assert.equal(saved[0].name, "两地宽基");
  assert.deepEqual(loadPortfolioPresets(data)[0].schedule, { frequency: "weekly", weekdays: [3, 5], month_day: 1 });
  const overwritten = savePortfolioPreset({ name: "两地宽基", allocations, base_amount: 3000 }, data);
  assert.equal(overwritten.length, 1);
  assert.equal(loadPortfolioPresets(data)[0].base_amount, 3000);
  assert.deepEqual(deletePortfolioPreset(overwritten[0].id, data), []);
  data.setItem("strategy-studio:dca:portfolio-presets:v1", "{");
  assert.deepEqual(loadPortfolioPresets(data), []);
});

test("只保留最近五次有效的组合回测配置", () => {
  const data = memoryStorage();
  const request: PortfolioBacktestRequest = { allocations: cleanPortfolioAllocations(allocations), start_date: "2024-01-01", end_date: "2025-01-01",
    base_amount: 3000, frequency: "monthly", weekdays: [3], month_day: 15, rebalance_mode: "quarterly", rebalance_drift_pct: 5,
    reinvest_dividends: true, fee_rate_bps: 2, slippage_bps: 1, risk_free_rate_pct: 2.5 };
  for (let i = 0; i < 8; i++) rememberPortfolio({ ...request, base_amount: 1000 + i }, data);
  assert.deepEqual(loadRecentPortfolios(data).map(item => item.base_amount), [1007, 1006, 1005, 1004, 1003]);
  assert.equal(loadRecentPortfolios(data)[0].month_day, 15);
});
