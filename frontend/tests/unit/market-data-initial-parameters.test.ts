import assert from "node:assert/strict";
import test from "node:test";
import { createMarketDataInitialParameters } from "../../src/lib/market-data-initial-parameters";

function setup() {
  const values = { symbol: "", interval: "1d" };
  const writes: Array<[string, string]> = [];
  const state = createMarketDataInitialParameters({
    setSymbol(value) { values.symbol = value; writes.push(["symbol", value]); },
    setInterval(value) { values.interval = value; writes.push(["interval", value]); },
  });
  return { state, values, writes };
}

test("空查询沿用空合约与日线默认值", () => {
  const { state, values } = setup(); state.initialize("");
  assert.deepEqual(values, { symbol: "", interval: "1d" });
});
test("编码、重复参数和首值规则与原 URL 初始化一致", () => {
  const { state, values } = setup(); state.initialize("symbol=%20spy%20&symbol=QQQ&interval=%2015m%20");
  assert.deepEqual(values, { symbol: "SPY", interval: "15m" });
});
test("空白周期回退日线", () => {
  const { state, values } = setup(); state.initialize("symbol=&interval=%20%20");
  assert.deepEqual(values, { symbol: "", interval: "1d" });
});
test("保留旧初始化允许的原始周期，不新增白名单过滤", () => {
  const { state, values } = setup(); state.initialize("symbol=1810.hk&interval=custom_interval");
  assert.deepEqual(values, { symbol: "1810.HK", interval: "custom_interval" });
});
test("URL 后续变化不重新应用初值", () => {
  const { state, values, writes } = setup(); state.initialize("symbol=SPY&interval=15m"); state.initialize("symbol=QQQ&interval=1d");
  assert.deepEqual(values, { symbol: "SPY", interval: "15m" }); assert.equal(writes.length, 2);
});
test("空 URL 的首次读取也锁定初始化，后续预设不会覆盖", () => {
  const { state, values, writes } = setup(); state.initialize(""); state.initialize("symbol=QQQ&interval=1m");
  assert.deepEqual(values, { symbol: "", interval: "1d" }); assert.equal(writes.length, 2);
});
test("晚到查询保留已经编辑的合约，同时初始化未编辑周期", () => {
  const { state, values } = setup(); state.setSymbol(" qqq "); state.initialize("symbol=SPY&interval=15m");
  assert.deepEqual(values, { symbol: " qqq ", interval: "15m" });
});
test("晚到查询保留已经编辑的周期，同时初始化未编辑合约", () => {
  const { state, values } = setup(); state.setInterval("1m"); state.initialize("symbol=SPY&interval=15m");
  assert.deepEqual(values, { symbol: "SPY", interval: "1m" });
});
test("多次编辑及后续 URL 变化都保留最新字段", () => {
  const { state, values } = setup(); state.setSymbol("A"); state.setSymbol("B"); state.setInterval("1m");
  state.initialize("symbol=SPY&interval=15m"); state.setInterval("1d"); state.initialize("symbol=QQQ&interval=1h");
  assert.deepEqual(values, { symbol: "B", interval: "1d" });
});
test("初始化写回过程中产生的编辑仍优先，重入查询不会再初始化", () => {
  const values = { symbol: "", interval: "1d" };
  const state = createMarketDataInitialParameters({
    setSymbol(value) { values.symbol = value; state.setInterval("1m"); state.initialize("symbol=QQQ&interval=1h"); },
    setInterval(value) { values.interval = value; },
  });
  state.initialize("symbol=SPY&interval=15m");
  assert.deepEqual(values, { symbol: "SPY", interval: "1m" });
});
