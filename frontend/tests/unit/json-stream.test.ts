import assert from "node:assert/strict";
import test from "node:test";
import { readJsonLines } from "../../src/lib/json-stream";

test("进度在结果到达前消费，跨字节中文和末尾无换行正确解析", async () => {
  let writer!: ReadableStreamDefaultController<Uint8Array>;
  const body = new ReadableStream<Uint8Array>({ start(controller) { writer = controller; } });
  const events: unknown[] = [];
  const reading = readJsonLines(body, (event) => events.push(event));
  const bytes = new TextEncoder().encode('{"type":"progress","stage":"大幅下跌","completed":1}\n');
  for (const byte of bytes) writer.enqueue(new Uint8Array([byte]));
  await new Promise((resolve) => setImmediate(resolve));
  assert.deepEqual(events, [{ type: "progress", stage: "大幅下跌", completed: 1 }]);
  writer.enqueue(new TextEncoder().encode('\n{"type":"result","data":42}'));
  writer.close();
  await reading;
  assert.deepEqual(events.at(-1), { type: "result", data: 42 });
});
test("残缺数据或业务错误终止消费并释放流", async () => {
  let cancelled = false;
  const body = new ReadableStream<Uint8Array>({ start(controller) {
    controller.enqueue(new TextEncoder().encode('{"type":"error","message":"计算失败"}\n'));
  }, cancel() { cancelled = true; } });
  await assert.rejects(readJsonLines<{ message: string }>(body, (event) => { throw new Error(event.message); }), /计算失败/);
  assert.equal(cancelled, true);
  assert.equal(body.locked, false);
  const truncated = new ReadableStream<Uint8Array>({ start(controller) {
    controller.enqueue(new TextEncoder().encode('{"type":"res')); controller.close();
  } });
  await assert.rejects(readJsonLines(truncated, () => {}), SyntaxError);
});
test("已取消的请求不再交付后续事件", async () => {
  const controller = new AbortController();
  controller.abort();
  const body = new ReadableStream<Uint8Array>();
  await assert.rejects(readJsonLines(body, () => assert.fail("不应继续接收进度"), controller.signal), { name: "AbortError" });
  assert.equal(body.locked, false);
});
