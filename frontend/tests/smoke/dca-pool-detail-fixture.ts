import { DEFAULT_DCA_PARAMETERS } from "../../src/components/market-data/dca-settings-form";
import type { DcaEquityPoint, DcaTransaction } from "../../src/lib/api-types/dca";

export function poolHistoryDetail() {
  const dates = Array.from({ length: 24 }, (_, i) => `2026-01-${String(i + 1).padStart(2, "0")}`);
  const transactions: DcaTransaction[] = dates.map((date, i) => ({
    sequence: i + 1, trade_date: date, amount: i ? 1000 : 0, price: 100, units: i ? 10 : 0, total_units: i * 10,
    invested_amount: i * 1000, status: i ? "filled" : "skipped", reason: i ? null : "当前没有可用参考数据",
    reason_code: i ? null : "missing_reference", execution_price: i ? 100 : null, price_limit: null, requested_units: i ? 10 : 0,
    partial_fill: false, contribution: i ? 1000 : 0, planned_units: null, planned_amount: i ? 1000 : 0,
    base_contribution: i ? 1000 : 0, supplemental_contribution: 0, prior_budget_cash: 0, budget_cash: 0,
    prior_pending_units: 0, pending_units: 0, unfilled_units: 0, fee: 0, cash_balance: 0,
    decision: { pricing_date: date, reference_price: i ? 100 : null, multiplier: 1 },
  }));
  const equity_curve: DcaEquityPoint[] = dates.map((date, i) => ({
    date, exit_estimate: null, price: 100 + i - 5, contribution: i ? 1000 : 0, invested_amount: i * 1000, units: i * 10,
    market_value: i * 1000 * (1 + (i - 5) / 100), cash_balance: 0, total_assets: i * 1000 * (1 + (i - 5) / 100),
    purchase_amount: i ? 1000 : 0, fee: 0, dividend_income: 0, profit: i * 10 * (i - 5), return_pct: i ? i - 5 : null,
    daily_profit: 0, daily_return_pct: null, unit_nav: null, drawdown_pct: null, position_pct: i ? 100 : null,
  }));
  const high = { date: dates.at(-1)!, return_pct: 18, profit: 4140, invested_amount: 23000 };
  const lowReturn = { date: dates[1], return_pct: -4, profit: -40, invested_amount: 1000 };
  const lowProfit = { date: dates[2], return_pct: -3, profit: -60, invested_amount: 2000 };
  return {
    symbol: "AAA", currency: "USD", data_start_date: dates[0], valuation_date: dates.at(-1),
    parameters: DEFAULT_DCA_PARAMETERS, reference_symbol: "510300.SS",
    result: { status: "ok", strategy: "fixed", reason: null, return_pct: 18, profit: 4140, xirr_pct: 9.5,
      invested_amount: 23000, final_value: 27140, supplemental_contributions: 0,
      performance_summary: { highest_return: high, lowest_return: lowReturn, highest_profit: high, lowest_profit: lowProfit,
        max_drawdown: { drawdown_pct: 4.5, peak_date: dates[1], trough_date: dates[2], recovery_date: dates[7] } } },
    equity_curve, transactions,
  };
}
