import assert from "node:assert/strict";
import test from "node:test";
import {
  builtinDcaPresets,
  deleteUserDcaPreset,
  loadSavedDcaParameters,
  loadSavedRollingStartStep,
  loadUserDcaPresets,
  saveLastDcaParameters,
  saveRollingStartStep,
  saveUserDcaPreset,
} from "../../src/lib/dca-presets";
import { DEFAULT_DCA_PARAMETERS } from "../../src/components/market-data/dca-settings-form";
import { createDcaWorkspace } from "../../src/lib/dca-workspace";

function memoryStorage(): Storage {
  const map = new Map<string, string>();
  return {
    get length() {
      return map.size;
    },
    clear() {
      map.clear();
    },
    getItem(key: string) {
      return map.get(key) ?? null;
    },
    key(index: number) {
      return Array.from(map.keys())[index] ?? null;
    },
    removeItem(key: string) {
      map.delete(key);
    },
    setItem(key: string, value: string) {
      map.set(key, value);
    },
  };
}

test("本地参数持久化能保存与恢复新参数及已有持仓并过滤非法值", () => {
  const storage = memoryStorage();
  const custom = {
    ...DEFAULT_DCA_PARAMETERS,
    base_amount: 2000,
    reinvest_dividends: true,
    risk_free_rate_pct: 2.5,
    max_total_investment: 50000,
    take_profit_mode: "trailing_stop" as const,
    take_profit_pct: 25,
    trailing_drawdown_pct: 6,
    take_profit_sell_ratio_pct: 80,
    opening_amount: 10000,
    opening_return_pct: -20,
  };
  saveLastDcaParameters(custom, storage);
  const loaded = loadSavedDcaParameters(DEFAULT_DCA_PARAMETERS, storage);
  assert.equal(loaded.base_amount, 2000);
  assert.equal(loaded.reinvest_dividends, true);
  assert.equal(loaded.risk_free_rate_pct, 2.5);
  assert.equal(loaded.max_total_investment, 50000);
  assert.equal(loaded.take_profit_mode, "trailing_stop");
  assert.equal(loaded.opening_amount, 10000);
  assert.equal(loaded.opening_return_pct, -20);

  storage.setItem("strategy-studio:dca:last-parameters:v1", "{bad-json");
  assert.deepEqual(loadSavedDcaParameters(DEFAULT_DCA_PARAMETERS, storage), DEFAULT_DCA_PARAMETERS);
});

test("用户命名方案支持保存、同名覆盖、删除及内置方案列表", () => {
  const storage = memoryStorage();
  assert.ok(builtinDcaPresets(DEFAULT_DCA_PARAMETERS).length >= 3);
  const saved = saveUserDcaPreset("纳指周投", { ...DEFAULT_DCA_PARAMETERS, base_amount: 500, weekdays: [3] }, DEFAULT_DCA_PARAMETERS, storage);
  assert.equal(saved.length, 1);
  assert.equal(loadUserDcaPresets(DEFAULT_DCA_PARAMETERS, storage)[0].parameters.base_amount, 500);
  const overwritten = saveUserDcaPreset("纳指周投", { ...DEFAULT_DCA_PARAMETERS, base_amount: 800, weekdays: [3] }, DEFAULT_DCA_PARAMETERS, storage);
  assert.equal(overwritten.length, 1);
  assert.equal(overwritten[0].parameters.base_amount, 800);
  const afterDelete = deleteUserDcaPreset(overwritten[0].id, DEFAULT_DCA_PARAMETERS, storage);
  assert.equal(afterDelete.length, 0);
});

test("滚动起点抽样精度持久化支持恢复并过滤非法值", () => {
  const storage = memoryStorage();
  assert.equal(loadSavedRollingStartStep(storage), "daily");
  saveRollingStartStep("weekly", storage);
  assert.equal(loadSavedRollingStartStep(storage), "weekly");
  storage.setItem("strategy-studio:dca:rolling-start-step:v1", "invalid");
  assert.equal(loadSavedRollingStartStep(storage), "daily");
  const ws = createDcaWorkspace(DEFAULT_DCA_PARAMETERS, { initialRollingStartStep: "weekly" });
  assert.equal(ws.rolling.startStep, "weekly");
});
