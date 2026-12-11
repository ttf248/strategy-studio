import assert from "node:assert/strict";
import test from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import type { DcaPerformanceSummary as Summary, DcaStrategyResult } from "../../src/lib/api-types/dca";
import { DcaPerformanceSummary } from "../../src/components/market-data/dca-performance-summary";

const summary: Summary = {
  highest_return: { date: "2026-01-06", return_pct: 50, profit: 50, invested_amount: 100 },
  highest_profit: { date: "2026-01-07", return_pct: 10, profit: 100, invested_amount: 1000 },
  lowest_return: { date: "2026-01-09", return_pct: -5, profit: -5, invested_amount: 100 },
  lowest_profit: { date: "2026-01-08", return_pct: -1, profit: -10, invested_amount: 1000 },
  max_drawdown: { drawdown_pct: 20, peak_date: "2026-01-06", trough_date: "2026-01-08", recovery_date: null },
};
const result = { status: "ok", reason: null, return_pct: 10, performance_summary: summary } as DcaStrategyResult;
const render = (props: Partial<Parameters<typeof DcaPerformanceSummary>[0]> = {}) => renderToStaticMarkup(createElement(DcaPerformanceSummary, { result, currency: "CNY", ...props }));

test("四种极值独立展示日期、对应收益、注资与峰值到期末变化", () => {
  const html = render();
  for (const label of ["最高累计收益率", "最低累计收益率", "最高累计收益金额", "最低累计收益金额"]) assert.match(html, new RegExp(label));
  assert.match(html, /2026-01-06/);
  assert.match(html, /50\.00%/);
  assert.match(html, /100\.00 CNY/);
  assert.match(html, /1,000\.00 CNY/);
  assert.match(html, /期末较最高点回落 40\.00 个百分点/);
  assert.match(html, /历史极值为事后统计/);
  assert.match(html, /截至估值日尚未修复/);
});

test("摘要仅展示两个收益率极值及同日金额，和完整版使用同一份快照", () => {
  const html = render({ compact: "expanded" });
  assert.match(html, /最高收益率/);
  assert.match(html, /50\.00%/);
  assert.match(html, /2026-01-06<\/time>/);
  assert.match(html, /当时盈亏/);
  assert.match(html, /当时本金 100\.00 CNY/);
  assert.match(html, /-5\.00/);
  assert.doesNotMatch(html, /最高累计收益金额|最大净值回撤过程/);
});

test("回撤修复与无回撤状态不虚构日期", () => {
  assert.match(render({ result: { ...result, performance_summary: { ...summary, max_drawdown: { ...summary.max_drawdown!, recovery_date: "2026-01-10" } } } }), /2026-01-10/);
  const html = render({ result: { ...result, performance_summary: { ...summary, max_drawdown: null } } });
  assert.match(html, /未发生回撤/);
  assert.doesNotMatch(html, /峰值日|谷底日/);
});

test("加载、错误、无注资和不可计算状态不泄漏旧极值", () => {
  for (const compact of [undefined, "sidebar", "expanded"] as const) {
    for (const props of [{ loading: true }, { error: true }, { result: undefined },
      { result: { ...result, status: "empty", performance_summary: null } as DcaStrategyResult },
      { result: { ...result, status: "unavailable", reason: "均线预热不足", performance_summary: null } as DcaStrategyResult }]) {
      const html = render({ compact, ...props });
      assert.match(html, /计算中|加载失败|暂无可用|尚无注资|均线预热不足/);
      assert.doesNotMatch(html, /2026-01-06|NaN|undefined/);
    }
  }
});

test("已成功计算收益但缺少极值字段时提示重启后端，不误报为无估值", () => {
  const missing = { ...result };
  Reflect.deleteProperty(missing, "performance_summary");
  for (const compact of [undefined, "sidebar", "expanded"] as const) {
    const html = render({ result: missing, compact });
    assert.match(html, /当前服务未返回区间极值，请重启后端并刷新页面/);
    assert.doesNotMatch(html, /暂无可用的区间极值/);
  }
});

test("侧栏常显收益率极值的同日盈亏和日期，不混用金额极值或期末收益", () => {
  const html = render({ compact: "sidebar" });
  assert.match(html, /最高收益率/);
  assert.match(html, /最低收益率/);
  assert.match(html, /50\.00%/);
  assert.match(html, /2026-01-06/);
  assert.match(html, /2026-01-09/);
  assert.match(html, /当时盈亏/);
  assert.match(html, /50\.00 <small>CNY/);
  assert.match(html, /-5\.00 <small>CNY/);
  assert.doesNotMatch(html, /当时本金|2026-01-07|2026-01-08|100\.00/);
});

test("大屏默认展示收益率、同日盈亏、日期及本金，无展开控件", () => {
  const html = render({ compact: "expanded" });
  assert.match(html, /最高收益率/);
  assert.match(html, /最低收益率/);
  assert.match(html, /50\.00%/);
  assert.match(html, /-5\.00%/);
  assert.match(html, /50\.00 <small>CNY/);
  assert.match(html, /2026-01-06/);
  assert.match(html, /当时本金 100\.00 CNY/);
  assert.doesNotMatch(html, /<details|<button|展开|收起/);
});
