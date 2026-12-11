import assert from "node:assert/strict";
import fs from "node:fs";
import test from "node:test";
import ts from "typescript";

const source = fs.readFileSync(new URL("../../src/lib/research-prices.ts", import.meta.url), "utf8");
const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } });
const prices = {};
new Function("exports", compiled.outputText)(prices);

test("research candles scale OHLC to adjusted close without mutating input", () => {
  const raw = { open: 98, high: 110, low: 90, close: 100, adj_close: 50, volume: 1000 };
  const adjusted = prices.adjustedPriceBar(raw);
  assert.deepEqual(adjusted, { open: 49, high: 55, low: 45, close: 50, adj_close: 50, volume: 1000 });
  assert.equal(raw.close, 100);
  assert.deepEqual(prices.adjustedPriceBar(adjusted), adjusted);
});

test("unadjusted input remains usable when no adjustment series exists", () => {
  const raw = { open: 98, high: 110, low: 90, close: 100 };
  assert.deepEqual(prices.adjustedPriceBar(raw), raw);
});
