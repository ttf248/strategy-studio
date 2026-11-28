const assert = require("node:assert/strict");
const { test } = require("node:test");
const { gunzipSync } = require("node:zlib");
const { proxyBackendRequest } = require("../../src/lib/runtime-api-proxy.ts");

const payload = JSON.stringify({ values: Array.from({ length: 2000 }, (_, index) => ({ index, value: 12.34 })) });

for (const [encoding, compressed] of [["gzip, br", true], ["gzip;q=0, *;q=1", false], ["br", false], ["*;q=0.5", true], ["GZIP; q=0.3", true], ["", false]]) {
  test(`proxy preserves JSON with Accept-Encoding ${encoding}`, async (context) => {
    context.mock.method(global, "fetch", async (_url, init) => {
      assert.equal(init.headers.get("accept-encoding"), "identity");
      assert.ok(init.signal);
      return new Response(payload, { headers: { "content-type": "application/json", "content-length": String(payload.length), "vary": "Origin", "etag": '"example"' } });
    });
    const response = await proxyBackendRequest(new Request("http://localhost/api/test", { headers: { "accept-encoding": encoding } }), "/api/test");
    const bytes = Buffer.from(await response.arrayBuffer());
    assert.equal(response.headers.get("content-encoding"), compressed ? "gzip" : null);
    assert.equal(response.headers.get("content-length"), null);
    assert.equal(response.headers.get("vary"), "Origin, Accept-Encoding");
    assert.equal((compressed ? gunzipSync(bytes) : bytes).toString(), payload);
    if (compressed) {
      assert.ok(bytes.length < payload.length / 3);
      assert.equal(response.headers.get("etag"), 'W/"example"');
    }
  });
}

test("already decoded upstream response never retains gzip headers", async (context) => {
  context.mock.method(global, "fetch", async () => new Response(payload, { headers: { "content-type": "application/json", "content-encoding": "gzip", "content-length": "100" } }));
  const response = await proxyBackendRequest(new Request("http://localhost/api/test"), "/api/test");
  assert.equal(response.headers.get("content-encoding"), null);
  assert.equal(await response.text(), payload);
});

for (const status of [204, 304]) {
  test(`bodyless response ${status} remains bodyless`, async (context) => {
    context.mock.method(global, "fetch", async () => new Response(null, { status, headers: { etag: '"empty"' } }));
    const response = await proxyBackendRequest(new Request("http://localhost/api/test", { headers: { "accept-encoding": "gzip" } }), "/api/test");
    assert.equal(response.status, status);
    assert.equal(response.body, null);
    assert.equal(response.headers.get("content-encoding"), null);
  });
}

test("small JSON and non-JSON downloads remain unchanged", async (context) => {
  for (const [type, text] of [["application/json", "{}"], ["application/pdf", payload]]) {
    context.mock.method(global, "fetch", async () => new Response(text, { headers: { "content-type": type, "content-length": String(text.length) } }));
    const response = await proxyBackendRequest(new Request("http://localhost/api/test", { headers: { "accept-encoding": "gzip" } }), "/api/test");
    assert.equal(response.headers.get("content-encoding"), null);
    assert.equal(await response.text(), text);
  }
});

test("POST query, body and abort signal are preserved", async (context) => {
  const request = new Request("http://localhost/api/search?q=abc", { method: "POST", body: '{"page":2}' });
  context.mock.method(global, "fetch", async (url, init) => {
    assert.equal(url.search, "?q=abc");
    assert.equal(init.method, "POST");
    assert.equal(Buffer.from(init.body).toString(), '{"page":2}');
    assert.equal(init.signal, request.signal);
    return new Response("{}", { headers: { "content-type": "application/json" } });
  });
  assert.equal((await proxyBackendRequest(request, "/api/search")).status, 200);
});

test("情景进度经过代理即时送达，不缓冲压缩，并传递流取消", async (context) => {
  let source;
  let cancelled = false;
  const stream = new ReadableStream({ start(controller) { source = controller; }, cancel() { cancelled = true; } });
  context.mock.method(global, "fetch", async () => new Response(stream, { headers: {
    "content-type": "application/x-ndjson", "cache-control": "no-store, no-transform", "x-accel-buffering": "no",
  } }));
  const response = await proxyBackendRequest(new Request("http://localhost/api/market-data/dca-scenarios", {
    method: "POST", body: "{}", headers: { "accept-encoding": "gzip" },
  }), "/api/market-data/dca-scenarios");
  assert.equal(response.headers.get("content-encoding"), null);
  const reader = response.body.getReader();
  const pending = reader.read();
  const first = '{"type":"progress","completed":1,"total":800}\n';
  source.enqueue(new TextEncoder().encode(first));
  assert.equal(new TextDecoder().decode((await pending).value), first);
  await reader.cancel();
  assert.equal(cancelled, true);
});
