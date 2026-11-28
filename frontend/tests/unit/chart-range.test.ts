import assert from "node:assert/strict";
import test from "node:test";

// Node 原生类型擦除要求显式扩展名；项目 tsc 使用 bundler 解析且不允许该写法。
// @ts-expect-error 仅用于兼容直接执行此测试文件。
import { resolveSymmetricYAxisBounds } from "../../src/lib/chart-range.ts";

test("大数据量下使用常量调用栈计算对称 Y 轴范围", () => {
  const values = Array.from({ length: 250_000 }, (_, index) => index - 125_000);

  assert.deepEqual(resolveSymmetricYAxisBounds([values]), {
    min: -140_000,
    max: 140_000,
  });
});

test("忽略非有限值并为小幅波动保留最小范围", () => {
  assert.deepEqual(
    resolveSymmetricYAxisBounds([[Number.NaN, Number.POSITIVE_INFINITY, -0.25, 0.5]]),
    { min: -1.12, max: 1.12 },
  );
});
