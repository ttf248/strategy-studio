import assert from "node:assert/strict";
import test, { type TestContext } from "node:test";
import { DEFAULT_DCA_PARAMETERS } from "../../src/lib/dca-config-rules";
import { DCA_HANDOFF_MAX_ENTRIES, DCA_HANDOFF_STORAGE_PREFIX, DCA_HANDOFF_TTL_MS, consumeDcaKlineHandoff,
  createPoolToKlineHref, pruneExpiredHandoffs, type DcaKlineHandoffPayload } from "../../src/lib/dca-handoff";

const payload: Omit<DcaKlineHandoffPayload, "createdAt" | "version"> = {
  source: "pool-table", sourceLabel: "科技股票池", mode: "history", symbol: "0700.HK", strategy: "alipay",
  startDate: "2023-01-01", endDate: "2025-01-01", parameters: { ...DEFAULT_DCA_PARAMETERS, base_amount: 1500,
    opening_cost: 5000, opening_units: 100, risk_free_rate_pct: 2.5, take_profit_mode: "target_return", take_profit_sell_ratio_pct: 40 },
};
const search = (href: string) => new URL(href, "https://studio.test").searchParams;

function installStorage(t: TestContext) {
  const entries = new Map<string, string>();
  const storage = {
    get length() { return entries.size; },
    key: (index: number) => [...entries.keys()][index] ?? null,
    getItem: (key: string) => entries.get(key) ?? null,
    setItem: (key: string, value: string) => entries.set(key, value),
    removeItem: (key: string) => entries.delete(key),
  };
  Object.defineProperty(globalThis, "window", { value: { sessionStorage: storage }, configurable: true });
  t.after(() => Reflect.deleteProperty(globalThis, "window"));
  return entries;
}

test("凭证按标的单次消费，保留费用、持仓、止盈和风险配置", t => {
  installStorage(t);
  const query = search(createPoolToKlineHref(payload));
  const token = query.get("dca_handoff");
  assert.ok(token);
  assert.equal(query.get("dca_start"), payload.startDate);
  assert.equal(consumeDcaKlineHandoff(token, "QQQ"), null);
  const result = consumeDcaKlineHandoff(token, payload.symbol);
  assert.deepEqual(result?.parameters, payload.parameters);
  assert.equal(result?.strategy, payload.strategy);
  assert.equal(consumeDcaKlineHandoff(token, payload.symbol), null);
});

test("过期和损坏的凭证清理，存储拒绝时提供可读 URL", t => {
  const entries = installStorage(t);
  entries.set(DCA_HANDOFF_STORAGE_PREFIX + "expired", JSON.stringify({ ...payload, version: 1, createdAt: Date.now() - DCA_HANDOFF_TTL_MS - 1 }));
  entries.set(DCA_HANDOFF_STORAGE_PREFIX + "broken", "{!");
  assert.equal(consumeDcaKlineHandoff("expired", payload.symbol), null);
  pruneExpiredHandoffs();
  assert.equal(entries.size, 0);
  Object.defineProperty(window, "sessionStorage", { get: () => { throw new Error("Blocked"); } });
  const query = search(createPoolToKlineHref(payload));
  assert.equal(query.get("dca_handoff"), null);
  assert.equal(query.get("dca_strategy"), "alipay");
  assert.equal(consumeDcaKlineHandoff("broken", payload.symbol), null);
});

test("凭证上限淘汰最早创建的项目", t => {
  const entries = installStorage(t);
  for (let index = 0; index < DCA_HANDOFF_MAX_ENTRIES; index++) {
    entries.set(DCA_HANDOFF_STORAGE_PREFIX + index, JSON.stringify({ ...payload, version: 1, createdAt: Date.now() - 100 + index }));
  }
  assert.ok(search(createPoolToKlineHref(payload)).get("dca_handoff"));
  assert.equal(entries.size, DCA_HANDOFF_MAX_ENTRIES);
  assert.ok(!entries.has(DCA_HANDOFF_STORAGE_PREFIX + "0"));
});
