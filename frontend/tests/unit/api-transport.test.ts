import assert from "node:assert/strict";
import { test } from "node:test";
import { apiFetch, apiStream, ApiError, buildApiPath } from "../../src/lib/api";

function pendingBody(signal: AbortSignal) {
  return new ReadableStream<Uint8Array>({
    start(controller) {
      controller.enqueue(new TextEncoder().encode('{"items":'));
      signal.addEventListener("abort", () => controller.error(signal.reason), { once: true });
    },
  });
}

test("超时包含收到响应头后的 JSON 响应体读取", async context => {
  context.mock.method(globalThis, "fetch", async (_url: unknown, init: RequestInit) =>
    new Response(pendingBody(init.signal!), { headers: { "Content-Type": "application/json" } }));
  await assert.rejects(apiFetch("/api/bars", { timeoutMs: 15 }), (error: unknown) => error instanceof ApiError && error.code === "TIMEOUT");
});

for (const reason of [undefined, "unmounted", "timeout", new Error("route changed")]) {
  test(`调用方取消原因 ${String(reason)} 不会被当作网络错误或重试`, async context => {
    const upstream = new AbortController();
    let requests = 0;
    context.mock.method(globalThis, "fetch", async (_url: unknown, init: RequestInit) => {
      requests += 1;
      queueMicrotask(() => upstream.abort(reason));
      return new Response(pendingBody(init.signal!));
    });
    await assert.rejects(apiFetch("/api/bars", { signal: upstream.signal, retries: 3 }),
      (error: unknown) => error instanceof ApiError && error.code === "ABORTED");
    assert.equal(requests, 1);
  });
}

test("已经取消的请求不会触发 fetch", async context => {
  const fetch = context.mock.method(globalThis, "fetch", async () => new Response("{}"));
  const upstream = new AbortController();
  upstream.abort("unmounted");
  await assert.rejects(apiFetch("/api/test", { signal: upstream.signal, retries: 2 }),
    (error: unknown) => error instanceof ApiError && error.code === "ABORTED");
  assert.equal(fetch.mock.callCount(), 0);
});

test("调用方先取消后，响应读取延迟结束不会被后续截止时间改判超时", async context => {
  const upstream = new AbortController();
  context.mock.method(globalThis, "fetch", async () => {
    const response = new Response("{}");
    response.json = async () => {
      upstream.abort("navigation");
      await new Promise(resolve => setTimeout(resolve, 25));
      return {};
    };
    return response;
  });
  await assert.rejects(apiFetch("/api/test", { signal: upstream.signal, timeoutMs: 5 }),
    (error: unknown) => error instanceof ApiError && error.code === "ABORTED");
});

test("响应体读取期间用户取消仍然有效", async context => {
  const upstream = new AbortController();
  let bodyStarted!: () => void;
  const started = new Promise<void>(resolve => { bodyStarted = resolve; });
  context.mock.method(globalThis, "fetch", async (_url: unknown, init: RequestInit) => {
    const response = new Response(pendingBody(init.signal!));
    const json = response.json.bind(response);
    response.json = () => { bodyStarted(); return json(); };
    return response;
  });
  const result = apiFetch("/api/test", { signal: upstream.signal });
  await started;
  upstream.abort("navigation");
  await assert.rejects(result, (error: unknown) => error instanceof ApiError && error.code === "ABORTED");
});

test("成功读取 JSON 保留结果，显式 GET 重试仅用于瞬时故障", async context => {
  let count = 0;
  context.mock.method(globalThis, "fetch", async () => ++count === 1
    ? new Response('{"detail":"busy"}', { status: 503, headers: { "Content-Type": "application/json" } })
    : new Response('{"ok":true}'));
  assert.deepEqual(await apiFetch("/api/test", { retries: 1 }), { ok: true });
  assert.equal(count, 2);
});

test("POST 不自动重试，校验错误保留字段路径和文案", async context => {
  const fetch = context.mock.method(globalThis, "fetch", async () => new Response(JSON.stringify({ detail: [{ loc: ["body", "symbol"], msg: "Field required" }] }),
    { status: 422, headers: { "Content-Type": "application/json" } }));
  await assert.rejects(apiFetch("/api/test", { method: "POST", retries: 3 }),
    (error: unknown) => error instanceof ApiError && error.status === 422 && error.message === "请求参数不合法：symbol: Field required");
  assert.equal(fetch.mock.callCount(), 1);
});

test("进度流使用同一套网络错误分类与完整生命周期超时", async context => {
  context.mock.method(globalThis, "fetch", async () => { throw new TypeError("offline"); });
  await assert.rejects(apiStream("/api/progress", {}, () => {}),
    (error: unknown) => error instanceof ApiError && error.code === "NETWORK_ERROR");
  context.mock.method(globalThis, "fetch", async (_url: unknown, init: RequestInit) => new Response(pendingBody(init.signal!)));
  await assert.rejects(apiStream("/api/progress", { timeoutMs: 15 }, () => {}),
    (error: unknown) => error instanceof ApiError && error.code === "TIMEOUT");
});

test("查询参数独立编码，省略空缺参数，保留零值", () => {
  const path = buildApiPath("/api/bars", { symbol: "^HSI", interval: "1d", start: "2020-01-01", limit: 0, end: null });
  assert.deepEqual(Object.fromEntries(new URL(path, "http://localhost").searchParams), { symbol: "^HSI", interval: "1d", start: "2020-01-01", limit: "0" });
  assert.equal(buildApiPath("/api/bars", {}), "/api/bars");
});
