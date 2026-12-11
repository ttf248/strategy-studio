import assert from "node:assert/strict";
import test from "node:test";
import { buildPoolRankingOption, buildPoolScatterOption, fetchAllPoolRows, poolIdentityLabel, poolIdentityTitle, summarizePoolRows } from "../../src/lib/dca-pool-insights";
import type { PoolRow } from "../../src/lib/dca-pools";

function row(index: number): PoolRow {
  return { symbol: `S${index}`, name: `测试 ${index}`, currency: index % 2 ? "HKD" : "USD", status: "succeeded", reason: null,
    progress: 100, data_start_date: null, data_end_date: null, fingerprint: null, model_version: null,
    return_pct: index - 2, max_drawdown: -index, win_rate_pct: index * 10, median_return_pct: index, drawdown_p90: index };
}

const filters = { jobId: "job", strategy: "fixed" as const, months: 24, query: "ETF", currency: "HKD", status: "",
  sort: "return_pct", descending: true };

test("旧响应降级统计与排行/散点有效坐标", () => {
  const rows = Array.from({ length: 8 }, (_, index) => row(index));
  rows.push({ ...row(8), return_pct: Infinity });
  const data = summarizePoolRows(rows, "history");
  assert.equal(data.valid_count, 8);
  assert.equal(data.currency_count, 2);
  assert.equal(data.median_return_pct, 1.5);
  assert.equal(data.positive_return_count, 5);
  assert.equal(data.top_performers.length + data.bottom_performers.length, 8);
  assert.ok(data.scatter_points.every(point => Number.isFinite(point.x) && point.x >= 0 && Number.isFinite(point.y)));
  const bars = buildPoolRankingOption(data, "red", "green").series as { data: { name: string; value: number }[] }[];
  assert.ok(bars[0].data.every(item => Number.isFinite(item.value)));
  const scatter = buildPoolScatterOption(data).series as { data: { value: number[] }[] }[];
  assert.ok(scatter[0].data.every(item => item.value.length === 2 && item.value.every(Number.isFinite)));
});

test("洞察带默认展示名称，代码保留在点击标识和悬停提示里", () => {
  const rows = Array.from({ length: 4 }, (_, index) => row(index));
  rows[0].name = "  "; // 名称缺失时退回代码。
  const data = summarizePoolRows(rows, "history");
  const ranking = buildPoolRankingOption(data, "red", "green");
  const axis = ranking.yAxis as { data: string[] };
  assert.deepEqual(axis.data, ["测试 3", "测试 2", "测试 1", "S0"]);
  // 点击事件按代码定位标的，代码不能被名称覆盖。
  assert.deepEqual((ranking.series as { data: { name: string }[] }[])[0].data.map(item => item.name), ["S3", "S2", "S1", "S0"]);
  assert.equal(poolIdentityLabel({ symbol: "S1", name: "测试 1" }), "测试 1");
  assert.equal(poolIdentityTitle({ symbol: "S1", name: "测试 1" }), "测试 1 · 代码 S1");
  assert.equal(poolIdentityTitle({ symbol: "S0", name: " " }), "S0");
  assert.equal(poolIdentityTitle({ symbol: "S0", name: "S0" }), "S0");
});

test("导出按 100 条分页、按页拼接并报告进度", async t => {
  const pages: number[] = [];
  const progress: number[][] = [];
  t.mock.method(globalThis, "fetch", async (url: string) => {
    const query = new URL(url, "https://studio.test").searchParams;
    const page = Number(query.get("page"));
    assert.equal(query.get("page_size"), "100");
    assert.equal(query.get("currency"), "HKD");
    pages.push(page);
    return Response.json({ total: 230, items: Array.from({ length: page === 3 ? 30 : 100 }, (_, i) => row((page - 1) * 100 + i)) });
  });
  const result = await fetchAllPoolRows({ ...filters, onProgress: (loaded, total) => progress.push([loaded, total]) });
  assert.deepEqual(pages, [1, 2, 3]);
  assert.deepEqual(progress, [[100, 230], [200, 230], [230, 230]]);
  assert.equal(result.at(-1)?.symbol, "S229");
});

test("中途取消和页请求错误均拒绝完成导出", async t => {
  const controller = new AbortController();
  const fetch = t.mock.method(globalThis, "fetch", async (url: string) => new URL(url, "https://studio.test").searchParams.get("page") === "1"
    ? Response.json({ total: 101, items: Array.from({ length: 100 }, (_, i) => row(i)) })
    : Response.json({ detail: "读取失败" }, { status: 500 }));
  await assert.rejects(fetchAllPoolRows({ ...filters, signal: controller.signal, onProgress: () => controller.abort() }), { name: "AbortError" });
  assert.equal(fetch.mock.calls.length, 1);
  await assert.rejects(fetchAllPoolRows(filters), /读取失败/);
});
