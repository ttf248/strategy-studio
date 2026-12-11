import assert from "node:assert/strict";
import { test } from "node:test";
import { createRequestScope } from "../../src/lib/request-scope";

test("乱序返回时只有最新读取可以提交，旧请求同时收到取消", async () => {
  const scope = createRequestScope();
  const first = scope.begin();
  const second = scope.begin();
  const results: string[] = [];
  await Promise.resolve().then(() => { if (second.isCurrent()) results.push("new"); });
  await Promise.resolve().then(() => { if (first.isCurrent()) results.push("old"); });
  assert.deepEqual(results, ["new"]);
  assert.equal(first.signal.aborted, true);
  assert.equal(second.signal.aborted, false);
});

test("卸载和本地编辑使在途响应失效，重新订阅可以读取", () => {
  const scope = createRequestScope();
  const request = scope.begin();
  scope.cancel();
  assert.equal(request.isCurrent(), false);
  assert.equal(request.signal.aborted, true);
  assert.equal(scope.begin().isCurrent(), true);
});
