import assert from "node:assert/strict";
import test from "node:test";
import { changeHiddenKlinePanes, parseHiddenKlinePanes, getPaneSnapshot, setKlinePanesVisible, subscribeKlinePanes, KLINE_PANES_STORAGE_KEY } from "../../src/lib/kline-pane-visibility";

test("副图偏好过滤旧值、重复项与非法存储，始终保护主图", () => {
  for (const value of [null, "", "broken", "null", "{}", "1"]) assert.deepEqual(parseHiddenKlinePanes(value), []);
  assert.deepEqual(parseHiddenKlinePanes('["volume","macd","macd","candle_pane",null,"unknown"]'), ["volume", "macd"]);
});

test("单独关闭和恢复副图不会影响其他模板及定投副图的偏好", () => {
  const original = ["rsi", "dca-profit"] as const;
  const closed = changeHiddenKlinePanes(original, ["volume", "macd"], false);
  assert.deepEqual(closed, ["volume", "macd", "rsi", "dca-profit"]);
  assert.deepEqual(original, ["rsi", "dca-profit"]);
  assert.deepEqual(changeHiddenKlinePanes(closed, ["volume"], true), ["macd", "rsi", "dca-profit"]);
  assert.deepEqual(changeHiddenKlinePanes(closed, ["volume", "macd"], true), ["rsi", "dca-profit"]);
  assert.deepEqual(changeHiddenKlinePanes(closed, ["macd"], false), closed);
});

test("副图存储禁写仍可恢复，并按主题独立的存储键跨标签同步", () => {
  const previous = Object.getOwnPropertyDescriptor(globalThis, "window");
  const browser = new EventTarget();
  let saved = "[]";
  let blocked = true;
  Object.assign(browser, { localStorage: { getItem: () => saved, setItem: (_: string, value: string) => {
    if (blocked) throw new Error("blocked");
    saved = value;
  } } });
  Object.defineProperty(globalThis, "window", { value: browser, configurable: true });
  let notifications = 0;
  const stop = subscribeKlinePanes(() => { notifications += 1; });
  try {
    setKlinePanesVisible(["volume"], false);
    assert.deepEqual(parseHiddenKlinePanes(getPaneSnapshot()), ["volume"]);
    assert.equal(saved, "[]");
    setKlinePanesVisible(["volume"], true);
    assert.deepEqual(parseHiddenKlinePanes(getPaneSnapshot()), []);
    blocked = false;
    setKlinePanesVisible(["macd"], false);
    assert.equal(saved, '["macd"]');
    const event = (key: string | null) => browser.dispatchEvent(Object.assign(new Event("storage"), { key }));
    event("strategy-studio.theme.v1");
    assert.equal(notifications, 3);
    saved = '["rsi"]';
    event(KLINE_PANES_STORAGE_KEY);
    assert.equal(notifications, 4);
    assert.deepEqual(parseHiddenKlinePanes(getPaneSnapshot()), ["rsi"]);
    saved = "[]";
    event(null);
    assert.deepEqual(parseHiddenKlinePanes(getPaneSnapshot()), []);
    stop();
    event(KLINE_PANES_STORAGE_KEY);
    assert.equal(notifications, 5);
  } finally {
    stop();
    if (previous) Object.defineProperty(globalThis, "window", previous);
    else Reflect.deleteProperty(globalThis, "window");
  }
});
