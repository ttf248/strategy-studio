import { expect, test } from "@playwright/test";
import { DEFAULT_DCA_PARAMETERS } from "../../src/components/market-data/dca-settings-form";
import { registerWorkbenchMocks } from "./workbench-fixtures";
import { poolHistoryDetail } from "./dca-pool-detail-fixture";
import { registerRollingMocks } from "./dca-rolling-fixtures";

test("K 线定投仅保留纯历史标签页并支持快捷栏与滚动 3 个月起回测", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await registerWorkbenchMocks(page);
  await registerRollingMocks(page, { automatic: true });
  await page.route("**/api/market-data/dca-comparison", async (route) => {
    const body = route.request().postDataJSON();
    await route.fulfill({
      json: {
        symbol: body.symbol,
        currency: "HKD",
        currency_source: "test",
        reference_rule: "historical",
        reference_symbol: body.reference_symbol,
        price_basis: "unadjusted_close",
        quantity_reference: { price_date: "2024-01-02", price: 15, base_quantity: 200, estimated_amount: 3000, estimated_fee: 0, calibration_only: false },
        order_rule: { market: "HK", minimum_quantity: 200, quantity_step: 200, maximum_quantity: 600000, source: "test", source_url: "" },
        parameters: body,
        data_start_date: "2024-01-02",
        valuation_date: "2024-12-31",
        lump_sum_benchmark: {
          invest_date: "2024-01-02", invest_price: 15, invested_amount: 12000, units: 800, market_value: 14400, cash_balance: 0,
          dividend_income: 0, fees: 0, final_value: 14400, profit: 2400, return_pct: 20, max_drawdown_pct: 18, max_loss_pct: 18,
          excess_dca_return_pp: 5, drawdown_saved_pp: 0, principal_loss_saved_pp: 6, risk_metrics: null,
        },
        strategies: ["fixed", "alipay", "alipay_change", "danjuan"].map((strategy) => ({
          strategy, status: "ok", reason: null, invested_amount: 12000, base_contributions: 12000, supplemental_contributions: 0,
          budget_cash: 0, final_value: 15000, profit: 3000, return_pct: 25, xirr_pct: 32, xirr_reason: null, contribution_count: 12,
          market_value: 15000, cash_balance: 0, purchase_amount: 12000, fees: 0, dividend_income: 0, planned_units: null, filled_units: 900,
          pending_units: 0, unfilled_units: 0, execution_reasons: {}, units: 900, position_pct: 100, unit_nav: 1.25, max_drawdown_pct: 12,
          excess_profit: 0, excess_return_pp: 0, net_contribution_vs_fixed: 0, buy_count: 12, skip_count: 0,
          first_contribution_date: "2024-01-02", last_contribution_date: "2024-12-02",
          performance_summary: null, exit_analysis: null, account_metrics: null, recovery_summary: null,
          risk_metrics: {
            annualized_volatility_pct: 22.5, downside_volatility_pct: 14.2, sharpe_ratio: 1.15, sortino_ratio: 1.62,
            calmar_ratio: 1.8, ulcer_index: 5.1, twrr_annualized_pct: 26, var_95_pct: 2.1, cvar_95_pct: 2.8,
            max_daily_gain_pct: 4.5, max_daily_loss_pct: -3.9, positive_day_ratio_pct: 55, max_drawdown_recovery_days: 30, observed_return_days: 240,
          },
        })),
        curves: [],
      },
    });
  });
  await page.route("**/api/market-data/dca-details", route => route.fulfill({ json: {
    ...poolHistoryDetail(), lump_sum_benchmark: null, parameters: route.request().postDataJSON(),
  } }));
  await page.goto("/market-data/kline?symbol=1810.HK&interval=1d&dca_mode=history&dca_start=2024-01-02&dca_end=2024-12-31");
  const panel = page.locator("#dca-research-panel");
  await expect(panel.getByText("期末总收益率")).toBeVisible();
  await panel.getByRole("button", { name: /一次性.*pp/ }).click();
  await expect(panel.getByRole("button", { name: /一次性.*pp/ })).toHaveAttribute("aria-expanded", "true");
  await panel.getByRole("button", { name: "大屏阅读", exact: true }).click();
  await expect(panel).toHaveClass(/is-expanded/);
  await panel.getByRole("button", { name: "收回侧栏", exact: true }).click();
  await expect(panel).not.toHaveClass(/is-expanded/);
  await panel.getByRole("tab", { name: "参数设置", exact: true }).click();
  await expect(panel.getByRole("form", { name: "定投参数设置" })).toBeVisible();
  await expect(panel.getByLabel("无风险利率 Rf（%）")).toHaveCount(0);
  await panel.getByText("专业与模拟参数", { exact: true }).click();
  await expect(panel.getByLabel("无风险利率 Rf（%）")).toBeVisible();
  expect(DEFAULT_DCA_PARAMETERS.take_profit_mode).toBe("none");
  expect(DEFAULT_DCA_PARAMETERS.reinvest_dividends).toBe(false);
});
