import { test } from "node:test";
import assert from "node:assert/strict";
import { createElement, type ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { poolDates, canDeletePoolJob, isPoolActive, poolKlineHref, type PoolRow } from "../../src/lib/dca-pools";
import { poolColumns } from "../../src/components/dca-pool-columns";
import { DcaPoolAllMetrics } from "../../src/components/dca-pool-all-metrics";
import { poolSortOptions, poolMetricText, poolMetricKeys, formatPoolMetricHint } from "../../src/lib/dca-pool-metrics";
import { DcaPoolSortOption, PoolMetricHintContent } from "../../src/components/dca-pools/dca-pool-sort-option";

test("缺失、未亏损、未回本、零值和持股精度分别保留", () => {
  const text = (key: Parameters<typeof poolMetricText>[1], row: Partial<PoolRow>) => poolMetricText(row as PoolRow, key);
  assert.equal(text("max_loss_pct", { max_loss_pct: 0 }), "0.00%");
  assert.equal(text("cash_balance", {}), "未保存");
  assert.equal(text("first_recovery_days", { has_loss: false }), "未发生亏损");
  assert.equal(text("first_recovery_days", { has_loss: true }), "尚未回本");
  assert.equal(text("first_recovery_days", { first_recovery_days: 0 }), "0 天");
  assert.equal(text("units", { units: 123.456789 }), "123.456789");
  assert.equal(text("xirr_pct", { xirr_reason: "无法求解" }), "不可计算");
  assert.equal(text("annualized_volatility_pct", { annualized_volatility_pct: 22.5 }), "22.50%");
  assert.equal(text("sharpe_ratio", { sharpe_ratio: 1.25 }), "1.25");
  assert.equal(text("recovery_p50_days", { recovery_p50_days: 75 }), "75 天");
});

test("主表收益极值绑定当日盈亏和日期，零值与缺失分别展示", () => {
  const columns = poolColumns({ mode: "history", sort: "return_pct", descending: true, onDetail: () => {} });
  const render = (key: string, row: Partial<PoolRow>) => renderToStaticMarkup(createElement("div", null,
    columns.find(column => column.key === key)!.render!(undefined, row as PoolRow, 0) as ReactNode));
  const high = render("highest_return", { currency: "USD", highest_return_point: { return_pct: 22, profit: 2200, date: "2025-06-03" } });
  assert.match(high, /22\.00%/);
  assert.match(high, /2,200\.00/);
  assert.match(high, /2025-06-03/);
  const low = render("lowest_return", { currency: "USD", lowest_return_point: { return_pct: 0, profit: 0, date: "2024-01-02" } });
  assert.match(low, /0\.00%/);
  assert.match(low, /2024-01-02/);
  assert.match(render("highest_return", { highest_return: 15 }), /15\.00%.*极值时点未保存/);
  assert.match(render("lowest_return", {}), /未保存/);
});

test("主表区分自然日实值与窗口均值，盈亏持平统计包含零值", () => {
  for (const mode of ["history", "rolling"] as const) {
    const key = mode === "history" ? "profit_time_pct" : "mean_profit_time_pct";
    const breakdown = { observed_days: 100, profit_days: 65.25, flat_days: 0, loss_days: 34.75, profit_time_pct: 65.25, flat_time_pct: 0, loss_time_pct: 34.75 };
    const row = (mode === "history" ? { time_breakdown: breakdown } : { mean_time_breakdown: breakdown }) as PoolRow;
    const column = poolColumns({ mode, sort: key, descending: true, onDetail: () => {} }).find(column => column.key === key)!;
    const html = renderToStaticMarkup(createElement("div", null, column.render!(undefined, row, 0) as ReactNode));
    assert.match(html, /65\.25%/);
    assert.match(html, /持平<\/dt>/);
    assert.match(html, /亏损<\/dt>/);
    assert.match(html, /65\.25 天/);
    assert.match(html, mode === "rolling" ? /各窗口平均盈亏时间/ : /盈亏时间自然日统计/);
    assert.match(html, mode === "rolling" ? /0\.00 天/ : /0 天/);
    assert.match(renderToStaticMarkup(createElement("div", null, column.render!(undefined, {} as PoolRow, 0) as ReactNode)), /时间明细未保存/);
  }
});

test("盈亏时间色条使用保存的比例，零值不扩宽，缺失比例不生成误导色条", () => {
  const column = poolColumns({ mode: "history", sort: "return_pct", descending: true, onDetail: () => {} })
    .find(column => column.key === "profit_time_pct")!;
  const render = (time: PoolRow["time_breakdown"]) => renderToStaticMarkup(createElement("div", null,
    column.render!(undefined, { time_breakdown: time } as PoolRow, 0) as ReactNode));
  const time = { observed_days: 100, profit_days: 99, flat_days: 0, loss_days: 1, profit_time_pct: 99, flat_time_pct: 0, loss_time_pct: 1 };
  const html = render(time);
  assert.match(html, /盈利时间 99\.00%，持平时间 0\.00%，亏损时间 1\.00%/);
  assert.match(html, /class="is-flat" style="width:0%"/);
  assert.match(html, /class="is-loss" style="width:1%"/);
  for (const incomplete of [{ ...time, flat_time_pct: null }, { ...time, profit_time_pct: 80 }]) {
    const missing = render(incomplete);
    assert.match(missing, /占比暂不可用/);
    assert.doesNotMatch(missing, /role="img"/);
    assert.match(missing, /99 天/);
  }
});

for (const mode of ["history", "rolling"] as const) {
  test(`${mode} 主表包含收益风险、极值与盈亏时间，全指标排序最多增加一列`, () => {
    const primary = mode === "history"
      ? ["symbol", "data_start_date", "return_pct", "xirr_pct", "max_loss_pct", "max_drawdown", "longest_loss_days", "invested_amount", "highest_return", "lowest_return", "profit_time_pct", "status"]
      : ["symbol", "sample_count", "win_rate_pct", "median_return_pct", "p10_return_pct", "drawdown_p90", "loss_days_p90", "unrecovered_rate_pct", "best_return_pct", "worst_return_pct", "mean_profit_time_pct", "status"];
    const columns = poolColumns({ mode, sort: mode === "history" ? "return_pct" : "win_rate_pct", descending: true, onDetail: () => {} });
    assert.deepEqual(columns.map(column => column.key), primary);
    for (const strategy of ["fixed", "alipay"] as const) {
      const options = poolSortOptions(mode, strategy);
      assert.equal(new Set(options.map(option => option.value)).size, options.length);
      for (const { value: sort } of options) for (const descending of [true, false]) {
        const sorted = poolColumns({ mode, strategy, sort, descending, onDetail: () => {} });
        assert.equal(sorted.length, primary.includes(sort) ? 12 : 13);
        assert.equal(sorted.filter(column => column.sortOrder).length, 1);
        assert.equal(sorted.find(column => column.key === sort)?.sortOrder, descending ? "descend" : "ascend");
        assert.ok(sorted.every(column => column.sorter === true));
      }
    }
  });
  test(`${mode} 常规不与自身比较，完整指标保留非主表数据`, () => {
    const fixed = poolMetricKeys(mode, "fixed");
    const compared = poolMetricKeys(mode, "alipay");
    const comparison = mode === "history" ? "excess_return_pp" : "paired_outperform_rate_pct";
    assert.ok(!fixed.includes(comparison));
    assert.ok(compared.includes(comparison));
    const html = renderToStaticMarkup(createElement(DcaPoolAllMetrics, { row: { currency: "USD", cash_balance: 0 } as PoolRow, mode, strategy: "fixed" }));
    for (const key of fixed) assert.ok(html.includes(`data-metric="${key}"`), key);
    assert.ok(!html.includes(`data-metric="${comparison}"`));
    assert.ok(html.includes("未保存"));
    if (mode === "history") assert.ok(html.includes("0.00"));
    else assert.ok(html.includes("分母只算「曾经亏过」的窗口"));
  });
}

test("合约跳转固定日 K 并安全编码符号", () => {
  const url = new URL(poolKlineHref("^GSPC&test"), "http://localhost");
  assert.equal(url.pathname, "/market-data/kline");
  assert.equal(url.searchParams.get("symbol"), "^GSPC&test");
  assert.equal(url.searchParams.get("interval"), "1d");
  assert.equal(url.searchParams.size, 2);
});
test("日期默认使用本地日期且任务结束后停止结果轮询", () => {
  assert.deepEqual(poolDates(new Date(2026, 9, 28)), { start: "2023-10-28", end: "2026-10-28" });
  assert.equal(isPoolActive("cancelling"), true);
  assert.equal(isPoolActive("partial"), false);
  assert.equal(isPoolActive("cancelled"), false);
});

test("只允许删除已完成、部分失败和已取消的整池任务", () => {
  for (const status of ["succeeded", "partial", "cancelled"]) assert.equal(canDeletePoolJob(status), true);
  for (const status of ["queued", "running", "cancelling", "unknown", ""]) assert.equal(canDeletePoolJob(status), false);
});

test("定投快捷范围以本地今天为锚点，支持半年及一至十年且不修改输入日期", () => {
  const now = new Date(2026, 9, 29, 0, 5);
  const original = now.getTime();
  for (const [months, start] of [[6, "2026-04-29"], [12, "2025-10-29"], [24, "2024-10-29"],
    [36, "2023-10-29"], [60, "2021-10-29"], [120, "2016-10-29"]] as const) {
    assert.deepEqual(poolDates(now, months), { start, end: "2026-10-29" });
  }
  assert.equal(now.getTime(), original);
});

test("定投快捷范围在月末和闰年回溯时截到目标月最后一天", () => {
  assert.deepEqual(poolDates(new Date(2024, 7, 31), 6), { start: "2024-02-29", end: "2024-08-31" });
  assert.deepEqual(poolDates(new Date(2025, 7, 31), 6), { start: "2025-02-28", end: "2025-08-31" });
  assert.deepEqual(poolDates(new Date(2024, 1, 29), 12), { start: "2023-02-28", end: "2024-02-29" });
  assert.deepEqual(poolDates(new Date(2024, 1, 29)), { start: "2021-02-28", end: "2024-02-29" });
});

test("每个排序项都带三段式业务说明，无风险利率占位符按任务参数替换", () => {
  for (const mode of ["history", "rolling"] as const) for (const strategy of ["fixed", "alipay"] as const) {
    const options = poolSortOptions(mode, strategy, 2.5);
    for (const option of options) {
      assert.ok(option.hint.meaning.length >= 12, `${mode}/${strategy}/${option.value}`);
      assert.ok(option.hint.reading.length >= 4, `${mode}/${strategy}/${option.value}`);
      for (const part of [option.hint.meaning, option.hint.reading, option.hint.note ?? ""]) assert.ok(!part.includes("{rf}"), option.value);
    }
    if (mode === "history") assert.match(options.find(option => option.value === "sharpe_ratio")!.hint.note!, /Rf = 2\.5%/);
    assert.match(options.find(option => option.value === "status")!.hint.meaning, /处理结果/);
  }
  assert.match(formatPoolMetricHint("var_95_pct"), /^在正常情况下.*怎么看：越小越好。.*注意：/);
  const hint = { meaning: "用大白话解释", reading: "越高越好", note: "留意口径" };
  const html = renderToStaticMarkup(createElement(DcaPoolSortOption, { label: "夏普比率", hint }));
  assert.match(html, /夏普比率/);
  assert.match(html, /anticon-info-circle/);
  const content = renderToStaticMarkup(createElement(PoolMetricHintContent, { hint }));
  assert.match(content, /<p>用大白话解释<\/p>/);
  assert.match(content, /<b>怎么看<\/b>越高越好/);
  assert.match(content, /<b>注意<\/b>留意口径/);
  assert.doesNotMatch(renderToStaticMarkup(createElement(PoolMetricHintContent, { hint: { meaning: "解释", reading: "越高越好" } })), /注意/);
  assert.match(renderToStaticMarkup(createElement(DcaPoolSortOption, { label: "无提示" })), /^<span>无提示<\/span>$/);
});
