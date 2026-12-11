import assert from "node:assert/strict";
import test from "node:test";
import { createActivityRefresh, type ActivityRefreshResource } from "../../src/lib/activity-refresh";

const settle = () => new Promise<void>(resolve => setImmediate(resolve));
function deferred() {
  let resolve: () => void = () => {};
  const promise = new Promise<void>(done => { resolve = done; });
  return { promise, resolve };
}
function setup(refresh: () => Promise<unknown> = async () => {}, initiallyVisible = true) {
  let visible = initiallyVisible;
  const timers = new Set<() => void>();
  const listeners = new Set<() => void>();
  const errors: unknown[] = [];
  let resources: ActivityRefreshResource[] = [{ key: "main", refresh }];
  let createdTimers = 0;
  const loop = createActivityRefresh({ intervalMs: 2000, resources: () => resources, onError: error => errors.push(error), host: {
    isVisible: () => visible,
    every(callback, delay) {
      assert.equal(delay, 2000);
      createdTimers += 1; timers.add(callback);
      return () => { timers.delete(callback); };
    },
    onVisibilityChange(callback) { listeners.add(callback); return () => { listeners.delete(callback); }; },
  } });
  return { loop, timers, listeners, errors, addResource: (key: string, read: () => Promise<unknown>) => { resources.push({ key, refresh: read }); }, replaceResources: (key: string, read: () => Promise<unknown>) => { resources = [{ key, refresh: read }]; }, createdTimers: () => createdTimers,
    resources: () => resources,
    tick: () => { for (const callback of [...timers]) callback(); },
    visibility(value: boolean) { visible = value; for (const callback of [...listeners]) callback(); },
  };
}

test("空闲没有轮询计时器，活动开始后按既定周期读取", async () => {
  let calls = 0;
  const state = setup(async () => { calls += 1; });
  assert.equal(state.timers.size, 0); assert.equal(state.listeners.size, 1);
  state.loop.setActive(true); assert.equal(state.timers.size, 1); assert.equal(calls, 0);
  state.tick(); await settle(); assert.equal(calls, 1); state.loop.dispose();
});

test("重复活动状态不重建或推迟计时器", () => {
  const state = setup();
  for (let index = 0; index < 100; index++) state.loop.setActive(true);
  assert.equal(state.timers.size, 1); assert.equal(state.createdTimers(), 1); state.loop.dispose();
});

test("隐藏移除计时器，恢复后立即刷新并重新计时", async () => {
  let calls = 0;
  const state = setup(async () => { calls += 1; });
  state.loop.setActive(true); state.visibility(false); state.tick(); await settle();
  assert.equal(state.timers.size, 0); assert.equal(calls, 0);
  state.visibility(true); await settle(); assert.equal(calls, 1); assert.equal(state.timers.size, 1);
  state.visibility(true); await settle(); assert.equal(calls, 1); state.loop.dispose();
});

test("首次隐藏挂载也能在恢复可见后启动", async () => {
  let calls = 0;
  const state = setup(async () => { calls += 1; }, false);
  state.loop.setActive(true); assert.equal(state.timers.size, 0);
  state.visibility(true); await settle(); assert.equal(calls, 1); assert.equal(state.timers.size, 1); state.loop.dispose();
});

test("活动结束只补刷一次，空闲不会再次触发", async () => {
  let calls = 0;
  const state = setup(async () => { calls += 1; });
  state.loop.setActive(true); state.loop.setActive(false); await settle();
  assert.equal(calls, 1); assert.equal(state.timers.size, 0);
  state.loop.setActive(false); state.visibility(false); state.visibility(true); state.tick(); await settle();
  assert.equal(calls, 1); state.loop.dispose();
});

test("慢资源在途时分别去重，其他资源仍周期更新", async () => {
  let slow = 0, fast = 0;
  const gate = deferred();
  const state = setup(async () => { slow += 1; await gate.promise; });
  state.addResource("fast", async () => { fast += 1; });
  state.loop.setActive(true);
  for (let index = 0; index < 3; index++) { state.tick(); await settle(); }
  assert.equal(slow, 1); assert.equal(fast, 3); gate.resolve(); await settle(); state.loop.dispose();
});

test("终态补刷只等待对应资源，其他统计立即更新", async () => {
  let slow = 0, fast = 0;
  const gate = deferred();
  const state = setup(async () => { slow += 1; await gate.promise; });
  state.addResource("fast", async () => { fast += 1; });
  state.loop.setActive(true); state.tick(); await settle();
  state.loop.setActive(false); await settle(); assert.equal(slow, 1); assert.equal(fast, 2);
  gate.resolve(); await settle(); assert.equal(slow, 2); assert.equal(fast, 2);
  assert.equal(state.timers.size, 0); state.loop.dispose();
});

test("隐藏期间的终态补刷延后到恢复可见", async () => {
  let calls = 0;
  const state = setup(async () => { calls += 1; });
  state.loop.setActive(true); state.visibility(false); state.loop.setActive(false); await settle(); assert.equal(calls, 0);
  state.visibility(true); await settle(); assert.equal(calls, 1); assert.equal(state.timers.size, 0); state.loop.dispose();
});

test("在途批次结束时若仍隐藏，不提前执行终态补刷", async () => {
  let calls = 0;
  const gate = deferred();
  const state = setup(async () => { calls += 1; await gate.promise; });
  state.loop.setActive(true); state.tick(); await settle();
  state.loop.setActive(false); state.visibility(false); gate.resolve(); await settle(); assert.equal(calls, 1);
  state.visibility(true); await settle(); assert.equal(calls, 2); state.loop.dispose();
});

test("失败释放在途状态，下一周期仍可恢复", async () => {
  let calls = 0;
  const failure = new Error("失败样本");
  const state = setup(async () => { if (calls++ === 0) throw failure; });
  state.loop.setActive(true); state.tick(); await settle(); assert.deepEqual(state.errors, [failure]);
  state.tick(); await settle(); assert.equal(calls, 2); state.loop.dispose();
});

test("卸载撤销监听及计时器，晚到响应不再补刷", async () => {
  let calls = 0;
  const gate = deferred();
  const state = setup(async () => { calls += 1; await gate.promise; });
  state.loop.setActive(true); state.tick(); await settle(); state.loop.setActive(false);
  state.loop.dispose(); state.loop.dispose(); gate.resolve(); await settle(); state.visibility(true); state.tick();
  assert.equal(calls, 1); assert.equal(state.timers.size, 0); assert.equal(state.listeners.size, 0);
});

test("新活动周期替代旧终态待刷新状态", async () => {
  let calls = 0;
  const gate = deferred();
  const state = setup(async () => { calls += 1; await gate.promise; });
  state.loop.setActive(true); state.tick(); await settle(); state.loop.setActive(false); state.loop.setActive(true);
  gate.resolve(); await settle(); assert.equal(calls, 1); assert.equal(state.timers.size, 1);
  state.tick(); await settle(); assert.equal(calls, 2); state.loop.dispose();
});

test("刷新回调尚未派发时卸载，不再读取数据", async () => {
  let calls = 0;
  const state = setup(async () => { calls += 1; });
  state.loop.setActive(true); state.tick(); state.loop.dispose(); await settle();
  assert.equal(calls, 0);
});

test("刷新回调尚未派发时隐藏，不在后台读取数据", async () => {
  let calls = 0;
  const state = setup(async () => { calls += 1; });
  state.loop.setActive(true); state.tick(); state.visibility(false); await settle(); assert.equal(calls, 0);
  state.visibility(true); await settle(); assert.equal(calls, 1); state.loop.dispose();
});


test("查询键变化后不等待旧查询，旧响应也不触发过时补刷", async () => {
  let oldCalls = 0, newCalls = 0;
  const gate = deferred();
  const state = setup(async () => { oldCalls += 1; await gate.promise; });
  state.loop.setActive(true); state.tick(); await settle();
  state.replaceResources("new-query", async () => { newCalls += 1; });
  state.tick(); await settle(); assert.equal(newCalls, 1);
  state.loop.setActive(false); await settle(); assert.equal(newCalls, 2);
  gate.resolve(); await settle(); assert.equal(oldCalls, 1); assert.equal(newCalls, 2); state.loop.dispose();
});

test("终态补刷派发前隐藏，恢复后仍会补齐", async () => {
  let calls = 0;
  const state = setup(async () => { calls += 1; });
  state.loop.setActive(true); state.loop.setActive(false); state.visibility(false); await settle(); assert.equal(calls, 0);
  state.visibility(true); await settle(); assert.equal(calls, 1); state.loop.dispose();
});

test("不需终态补刷的聚合读取停止后不额外发请求", async () => {
  let calls = 0;
  const state = setup(async () => { calls += 1; });
  state.resources()[0].refreshOnStop = false;
  state.loop.setActive(true); state.tick(); await settle();
  state.loop.setActive(false); state.visibility(false); state.visibility(true); await settle();
  assert.equal(calls, 1); assert.equal(state.timers.size, 0); state.loop.dispose();
});

test("终态补刷按各资源策略执行，保留任务摘要补齐", async () => {
  let summary = 0, aggregate = 0;
  const state = setup(async () => { summary += 1; });
  state.addResource("aggregate", async () => { aggregate += 1; });
  state.resources()[1].refreshOnStop = false;
  state.loop.setActive(true); state.tick(); await settle(); state.loop.setActive(false); await settle();
  assert.equal(summary, 2); assert.equal(aggregate, 1); state.loop.dispose();
});

test("聚合读取在途结束后也不补发终态请求", async () => {
  let calls = 0;
  const gate = deferred();
  const state = setup(async () => { calls += 1; await gate.promise; });
  state.resources()[0].refreshOnStop = false;
  state.loop.setActive(true); state.tick(); await settle(); state.loop.setActive(false); gate.resolve(); await settle();
  assert.equal(calls, 1); state.loop.dispose();
});
