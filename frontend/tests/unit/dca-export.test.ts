import assert from "node:assert/strict";
import test from "node:test";
import {
  buildHistoryTransactionsCsv,
  buildPoolResultsCsv,
  buildPoolResultsMarkdown,
  buildRollingDcaCsv,
  buildRollingDcaMarkdown,
} from "../../src/lib/dca-export";
import { rollingFixture } from "../smoke/dca-rolling-fixtures";
import { DEFAULT_DCA_PARAMETERS } from "../../src/components/market-data/dca-settings-form";
import type { DcaTransaction } from "../../src/lib/api-types/dca";
import type { PoolJob, PoolRow } from "../../src/lib/dca-pools";

test("滚动回测 Markdown 与 CSV 导出包含核心回本与波动指标并正确转义", () => {
  const result = rollingFixture(DEFAULT_DCA_PARAMETERS, "510300.SS");
  const md = buildRollingDcaMarkdown(result, 24, "fixed");
  assert.match(md, /# 510300\.SS 定投滚动历史回测报告（2年）/);
  assert.match(md, /历史上多久能回本/);
  assert.match(md, /年化波动率 P50/);
  const csv = buildRollingDcaCsv(result);
  assert.ok(csv.startsWith("\uFEFF"));
  assert.match(csv, /持有月数,算法,有效样本/);
  assert.match(csv, /3,常规定投/);
});

test("股票池与交易明细导出保留 UTF-8 BOM 并转义逗号引号", () => {
  const tx = [{
    sequence: 1, trade_date: "2024-01-03", status: "filled", contribution: 1000, execution_price: 3.5,
    price: 3.5, units: 200, amount: 700, fee: 5, total_units: 200, invested_amount: 1000, cash_balance: 295,
    reason: '测试,"含逗号"',
  }] as unknown as DcaTransaction[];
  const txCsv = buildHistoryTransactionsCsv(tx);
  assert.match(txCsv, /"测试,""含逗号"""/);

  const job: PoolJob = {
    id: "j1", mode: "history", pool_key: "global_indices", pool_name: "全球指数合集", status: "succeeded",
    parameters: { ...DEFAULT_DCA_PARAMETERS, start_date: "2023-01-01", end_date: "2025-12-31" },
    created_at: 1700000000, updated_at: 1700000010, total: 1, completed: 1, counts: { succeeded: 1 }, progress_pct: 100,
  };
  const rows: PoolRow[] = [{
    symbol: "SPY", name: "标普500ETF", currency: "USD", status: "succeeded", reason: null, progress: 100,
    data_start_date: "2023-01-03", data_end_date: "2025-12-31", fingerprint: null, model_version: "pool-history-v1",
    return_pct: 32.5, xirr_pct: 18.2, annualized_volatility_pct: 15.1, sharpe_ratio: 1.12, max_drawdown: 11.4, profit: 3250, invested_amount: 10000,
  }];
  const poolMd = buildPoolResultsMarkdown(job, rows, "fixed", 24);
  assert.match(poolMd, /全球指数合集/);
  assert.match(poolMd, /32\.50%/);
  assert.match(poolMd, /15\.10%/);
  const poolCsv = buildPoolResultsCsv(rows, "history", "fixed");
  assert.match(poolCsv, /年化波动率/);
  assert.match(poolCsv, /SPY,标普500ETF,USD,succeeded/);
});
