import assert from "node:assert/strict";
import test from "node:test";
import {
  PORTFOLIO_PRESETS,
  buildPortfolioEquityChart,
  buildPortfolioMarkdown,
  type PortfolioBacktestResponse,
} from "../../src/lib/dca-portfolio";
import { buildEchartsThemeOption } from "../../src/lib/chart-theme";
import { STUDIO_THEMES } from "../../src/lib/theme";

const SAMPLE: PortfolioBacktestResponse = {
  data_start_date: "2023-01-03",
  valuation_date: "2024-12-31",
  trading_days: 480,
  buy_count: 24,
  rebalance_count: 7,
  invested_amount: 72000,
  final_value: 84600,
  profit: 12600,
  return_pct: 17.5,
  xirr_pct: 16.2,
  xirr_reason: null,
  fees: 36,
  dividend_income: 1200,
  max_drawdown_pct: 8.4,
  risk_metrics: {
    annualized_volatility_pct: 11.2,
    downside_volatility_pct: 7.4,
    sharpe_ratio: 1.38,
    sortino_ratio: 2.09,
    calmar_ratio: 1.85,
    ulcer_index: 3.1,
    twrr_annualized_pct: 15.5,
    var_95_pct: 1.15,
    cvar_95_pct: 1.62,
    max_daily_gain_pct: 2.8,
    max_daily_loss_pct: -2.4,
    positive_day_ratio_pct: 54.5,
    max_drawdown_recovery_days: 42,
    observed_return_days: 479,
  },
  diversification: {
    weighted_avg_volatility_pct: 15.4,
    portfolio_volatility_pct: 11.2,
    volatility_reduction_pct: 4.2,
    diversification_ratio: 1.375,
  },
  correlation: {
    symbols: ["510300.SS", "511090.SS"],
    matrix: [[1, -0.32], [-0.32, 1]],
  },
  assets: [
    {
      symbol: "510300.SS", name: "沪深300ETF", currency: "CNY", target_weight_pct: 60, final_weight_pct: 61.2,
      invested_amount: 43200, final_value: 51775, standalone_return_pct: 15.8, standalone_max_drawdown_pct: 14.2, annualized_volatility_pct: 18.6,
    },
    {
      symbol: "511090.SS", name: "30年国债ETF", currency: "CNY", target_weight_pct: 40, final_weight_pct: 38.8,
      invested_amount: 28800, final_value: 32825, standalone_return_pct: 12.1, standalone_max_drawdown_pct: 4.1, annualized_volatility_pct: 10.6,
    },
  ],
  rebalance_events: [
    { date: "2023-04-03", turnover: 620, fee: 0.37, max_drift_pct_before: 3.4, weights_before: { "510300.SS": 63.4, "511090.SS": 36.6 }, weights_after: { "510300.SS": 60, "511090.SS": 40 } },
  ],
  equity_curve: [
    { date: "2023-01-03", invested_amount: 3000, total_assets: 3000, profit: 0, return_pct: 0, drawdown_pct: 0, unit_nav: 1, weights: { "510300.SS": 60, "511090.SS": 40 } },
    { date: "2024-12-31", invested_amount: 72000, total_assets: 84600, profit: 12600, return_pct: 17.5, drawdown_pct: -2.1, unit_nav: 1.32, weights: { "510300.SS": 61.2, "511090.SS": 38.8 } },
  ],
};

test("组合定投预设、曲线双主题解析与 Markdown 导出均正常", () => {
  assert.ok(PORTFOLIO_PRESETS.length >= 3);
  const chart = buildPortfolioEquityChart(SAMPLE);
  for (const theme of Object.values(STUDIO_THEMES)) {
    const resolved = buildEchartsThemeOption(chart, theme);
    assert.equal(JSON.stringify(resolved).includes("var(--"), false);
  }
  const md = buildPortfolioMarkdown(SAMPLE, "quarterly");
  assert.match(md, /多标的组合定投回测报告/);
  assert.match(md, /每季度再平衡/);
  assert.match(md, /分散化比率 1\.38/);
  assert.match(md, /510300\.SS/);
});
