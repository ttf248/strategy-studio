// 验证 market-data-shared.buildRefreshJobSummary 在 CN 码表刷新任务完成后
// 能从 summary_json 中读出 propagated 字段并展示回写计数。

import assert from "node:assert/strict";
import test from "node:test";

import {
  buildRefreshJobSummary,
  readPropagatedChipCount,
} from "../../src/components/market-data/market-data-shared";
import type { MarketDataIngestionJob } from "../../src/lib/api-types/market-data";

function makeJob(overrides: Partial<MarketDataIngestionJob>): MarketDataIngestionJob {
  return {
    id: 1,
    parent_job_id: null,
    provider_key: "yahoo",
    provider_name: "Yahoo Finance",
    job_type: "market_universe_refresh",
    status: "succeeded",
    targets_total: 1,
    targets_completed: 1,
    rows_inserted: 0,
    rows_updated: 0,
    error_count: 0,
    requested_at: "2026-07-21T00:00:00Z",
    completed_at: "2026-07-21T00:01:00Z",
    error_message: "",
    target_symbol: "",
    interval: "",
    requested_via: "api",
    summary_json: {},
    ...overrides,
  };
}

test("成功时显示回写中文名计数", () => {
  const job = makeJob({
    summary_json: {
      requested_market: "CN",
      fetched: 5200,
      inserted: 5200,
      propagated: 1280,
    },
  });
  const summary = buildRefreshJobSummary(job);
  assert.match(summary, /写入 5,200 条/);
  assert.match(summary, /回写中文名 1,280 条/);
});

test("propagated 为 0 或缺失时不显示回写片段", () => {
  const jobMissing = makeJob({
    summary_json: { requested_market: "CN", fetched: 100, inserted: 100 },
  });
  assert.doesNotMatch(buildRefreshJobSummary(jobMissing), /回写中文名/);

  const jobZero = makeJob({
    summary_json: { requested_market: "CN", fetched: 100, inserted: 100, propagated: 0 },
  });
  assert.doesNotMatch(buildRefreshJobSummary(jobZero), /回写中文名/);
});

test("执行中不显示回写计数", () => {
  const job = makeJob({
    status: "running",
    summary_json: { requested_market: "CN", propagated: 50 },
  });
  const summary = buildRefreshJobSummary(job);
  assert.doesNotMatch(summary, /回写中文名/);
});

test("readPropagatedChipCount: succeeded + propagated>0 返回数值", () => {
  assert.equal(
    readPropagatedChipCount(
      makeJob({ status: "succeeded", summary_json: { propagated: 1280 } }),
    ),
    1280,
  );
});

test("readPropagatedChipCount: 缺失 propagated 返回 0", () => {
  assert.equal(
    readPropagatedChipCount(makeJob({ summary_json: { fetched: 100 } })),
    0,
  );
});

test("readPropagatedChipCount: 非 succeeded 状态返回 0", () => {
  for (const status of ["queued", "running", "failed", "cancelled"]) {
    assert.equal(
      readPropagatedChipCount(
        makeJob({ status, summary_json: { propagated: 50 } }),
      ),
      0,
      `status=${status} 应返回 0`,
    );
  }
});

test("readPropagatedChipCount: 非 market_universe_refresh 任务返回 0", () => {
  assert.equal(
    readPropagatedChipCount(
      makeJob({ job_type: "single_pipeline", summary_json: { propagated: 50 } }),
    ),
    0,
  );
});

