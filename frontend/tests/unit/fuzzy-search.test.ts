import assert from "node:assert/strict";
import test from "node:test";
import {
  enrichInstrumentAliases,
  fuzzyHighlightRanges,
  fuzzyMatch,
  fuzzyMatchScore,
  shouldTriggerRemoteLookup,
} from "../../src/lib/fuzzy-search";

test("模糊搜索支持股票代码、去分隔符、中文、英文、多词与跳字子序列", () => {
  const aliases = enrichInstrumentAliases("510300.SS", "沪深300ETF华泰柏瑞", ["Huatai-PineBridge CSI 300 ETF"]);
  const fields = ["510300.SS", "沪深300ETF华泰柏瑞", "SSE", ...aliases];

  assert.equal(fuzzyMatch("510300", ...fields), true);
  assert.equal(fuzzyMatch("510300ss", ...fields), true);
  assert.equal(fuzzyMatch("５１０３００", ...fields), true);
  assert.equal(fuzzyMatch("沪深300", ...fields), true);
  assert.equal(fuzzyMatch("沪深 华泰", ...fields), true);
  assert.equal(fuzzyMatch("沪深柏瑞", ...fields), true);
  assert.equal(fuzzyMatch("huatai csi", ...fields), true);
  assert.equal(fuzzyMatch("hs300", ...fields), true);
  assert.equal(fuzzyMatch("茅台", ...fields), false);

  const exactScore = fuzzyMatchScore("510300.SS", fields, 1)!;
  const prefixScore = fuzzyMatchScore("5103", fields, 1)!;
  const subseqScore = fuzzyMatchScore("沪深柏瑞", fields, 1)!;
  assert.ok(exactScore > prefixScore);
  assert.ok(prefixScore > subseqScore);
});

test("跨语种别名支持中文搜美股/港股以及英文搜中文合约", () => {
  const aaplAliases = enrichInstrumentAliases("AAPL", "Apple Inc. Common Stock");
  assert.equal(fuzzyMatch("苹果", "AAPL", "Apple Inc. Common Stock", ...aaplAliases), true);
  assert.equal(fuzzyMatch("apple stock", "AAPL", "Apple Inc. Common Stock", ...aaplAliases), true);

  const xiaomiAliases = enrichInstrumentAliases("1810.HK", "小米集团-W", ["Xiaomi Corporation"]);
  assert.equal(fuzzyMatch("1810hk", "1810.HK", "小米集团-W", ...xiaomiAliases), true);
  assert.equal(fuzzyMatch("xiaomi", "1810.HK", "小米集团-W", ...xiaomiAliases), true);
  assert.equal(fuzzyMatch("小米", "1810.HK", "小米集团-W", ...xiaomiAliases), true);
});

test("远端联想触发阈值允许单汉字并限制单英文字母", () => {
  assert.equal(shouldTriggerRemoteLookup(""), false);
  assert.equal(shouldTriggerRemoteLookup("a"), false);
  assert.equal(shouldTriggerRemoteLookup("aa"), true);
  assert.equal(shouldTriggerRemoteLookup("茅"), true);
  assert.equal(shouldTriggerRemoteLookup("苹果"), true);
});

test("高亮区间支持连续子串、多词与跳字子序列", () => {
  assert.deepEqual(fuzzyHighlightRanges("沪深300ETF华泰柏瑞", "沪深 柏瑞"), [
    [0, 2],
    [10, 12],
  ]);
  assert.deepEqual(fuzzyHighlightRanges("Apple Inc.", "apple"), [[0, 5]]);
  assert.deepEqual(fuzzyHighlightRanges("沪深300ETF华泰柏瑞", "沪深柏瑞"), [
    [0, 2],
    [10, 12],
  ]);
});
