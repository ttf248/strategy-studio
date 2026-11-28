import assert from "node:assert/strict";
import test from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import type { DcaDetailsResponse, DcaTransaction } from "../../src/lib/api-types/dca";
import { DcaQuantityDetails, DcaExecutionRules } from "../../src/components/market-data/dca-allocation-details";
const data = { currency: "CNY", result: { strategy: "alipay" }, parameters: { investment_mode: "quantity", base_quantity: 100 },
  order_rule: { minimum_quantity: 100, quantity_step: 100 } } as DcaDetailsResponse;
const row = { planned_units: 90, prior_pending_units: 90, requested_units: 100, units: 100, pending_units: 80,
  unfilled_units: 0, contribution: 405, amount: 400, fee: 5, cash_balance: 10,
  decision: { pricing_date: "2026-01-01", multiplier: .9 } } as DcaTransaction;
function explain(transaction = row, context = data) {
  return renderToStaticMarkup(createElement(DcaQuantityDetails, { row: transaction, data: context, automaticBase: true })).replace(/<[^>]*>/g, "");
}
test("数量明细分开显示取整结转、实际成交和含费投入", () => {
  const text = explain();
  for (const value of ["本期计划股数：90.00", "上期零散股数：90.00", "取整委托股数：100.00", "实际成交股数：100.00", "零散结转股数：80.00", "实际投入 405.00", "股息现金 10.00"]) assert.ok(text.includes(value), value);
});

test("金额模式展示每笔自动补资与预算结转，不将金额误标为股数", () => {
  const context = { ...data, parameters: { ...data.parameters, investment_mode: "amount" as const, base_amount: 600 } };
  const text = explain({ ...row, planned_amount: 1200, base_contribution: 600, supplemental_contribution: 600,
    contribution: 1200, prior_budget_cash: 100, budget_cash: 895 }, context);
  for (const value of ["本期计划金额 1,200.00", "基础投入 600.00", "额外补资 600.00", "本期注资 1,200.00", "剩余待买预算 895.00"]) assert.ok(text.includes(value), value);
  assert.ok(!text.includes("本期计划股数"));
});

test("理想金额明细保留小数份额并解释全额买入和零费用", () => {
  const context = { ...data, parameters: { ...data.parameters, investment_mode: "ideal_amount" as const, base_amount: 1 } };
  const text = explain({ ...row, planned_amount: 1, contribution: 1, amount: 1, fee: 0,
    requested_units: 1/3, units: 1/3, budget_cash: 0 }, context);
  assert.ok(text.includes("0.333333"));
  assert.ok(text.includes("不按交易单位取整"));
  const rules = renderToStaticMarkup(createElement(DcaExecutionRules, { data: context, automaticBase: true }));
  assert.ok(rules.includes("计划资金全额买入"));
  assert.ok(rules.includes("费用与滑点均为 0"));
  assert.ok(!rules.includes("向下取整买入"));
});

test("金额汇总说明补资为逐期超额投入，不抵扣少投节省", () => {
  const context = { ...data, parameters: { ...data.parameters, investment_mode: "amount" as const, base_amount: 600 },
    result: { ...data.result, base_contributions: 1800, supplemental_contributions: 600, budget_cash: 20 },
    opening_position: { valuation_date: "2026-01-01", units: 100, cost: 600, price: 3, market_value: 300, profit: -300 } };
  const text = renderToStaticMarkup(createElement(DcaExecutionRules, { data: context, automaticBase: true }));
  for (const value of ["自动补足资金", "1,800.00", "累计额外补资 600.00", "2,400.00", "少投期节省金额不抵扣", "不强行凑足一手", "期初持股 100.00"]) assert.ok(text.includes(value), value);
});
test("价格或成交量限制的未成交不作为结转", () => {
  const text = explain({ ...row, units: 0, unfilled_units: 100, contribution: 0, amount: 0, fee: 0, reason: "超过价格上限" });
  assert.ok(text.includes("交易未成交股数：100.00（不自动追单）")); assert.ok(text.includes("零散结转股数：80.00")); assert.ok(text.includes("超过价格上限"));
});
test("分红暂停明确保留零散股数且不补买", () => {
  assert.ok(explain({ ...row, reason_code: "dividend_pause" }).includes("不补买；已有零散股数保留"));
});
test("规则明确不同本金和股息现金处理", () => {
  const text = renderToStaticMarkup(createElement(DcaExecutionRules, { data, automaticBase: true }));
  for (const value of ["不设资金上限", "不抵扣下一笔投入", "实际投入可能不同", "收益排名不固定"]) assert.ok(text.includes(value));
});
test("蛋卷显示目标折股和数量上下限", () => {
  const text = explain({ ...row, decision: { ...row.decision, anchor_price: 4, target_value: 800, position_value: 360,
    raw_units: 110, lower_units: 0, upper_units: 500 } }, { ...data, result: { ...data.result, strategy: "danjuan" } });
  assert.ok(text.includes("目标差额折合 110.00 股")); assert.ok(text.includes("0.00 ～ 500.00 股"));
});

test("均线逐笔说明保留参考日期、均线与振幅，并保留小量结转精度", () => {
  const text = explain({ ...row, pending_units: .000125, decision: { ...row.decision, reference_price: 101, ma_value: 100, amplitude_pct: 5.01 } });
  for (const value of ["2026-01-01", "参考价格 101.00", "均线 100.00", "十日振幅 5.01%", "零散结转股数：0.000125"]) assert.ok(text.includes(value), value);
});
