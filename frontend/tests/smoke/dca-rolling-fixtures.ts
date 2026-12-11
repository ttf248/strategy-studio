import type { Page } from "@playwright/test";
import type { DcaParameters } from "../../src/components/market-data/dca-settings-form";
import { ROLLING_STRATEGIES, type RollingResult, type RollingContext, type RollingExtrema, type RollingWindow } from "../../src/lib/dca-rolling";

function extremaFixture(months: number, strategyIndex: number): RollingExtrema {
  const window = (start: string, rate: number, invested = 10000): RollingWindow => {
    const day = new Date(`${start}T00:00:00Z`);
    day.setUTCMonth(day.getUTCMonth() + months);
    return { start_date: start, end_date: day.toISOString().slice(0, 10), return_pct: rate,
      profit: invested * rate / 100, invested_amount: invested, buy_count: months };
  };
  const extreme = (sample: RollingWindow, field: "return_pct" | "profit", point = {
    date: sample.end_date, return_pct: sample.return_pct, profit: sample.profit, invested_amount: sample.invested_amount,
  }) => ({ value: point[field], window: sample, point });
  const best = window("2015-01-02", 32);
  const worst = window("2018-01-02", -20 + strategyIndex);
  const richest = window("2016-01-02", 25, 20000);
  const poorest = window("2017-01-02", -15, 20000);
  const peak = { date: "2015-10-02", return_pct: 60 + months / 12 + strategyIndex, profit: 6500, invested_amount: 10000 };
  peak.profit = peak.return_pct * 100;
  const trough = { date: "2018-10-02", return_pct: -35 - strategyIndex, profit: -3500 - strategyIndex * 100, invested_amount: 10000 };
  return {
    terminal: { highest_return: extreme(best, "return_pct"), lowest_return: extreme(worst, "return_pct"),
      highest_profit: extreme(richest, "profit"), lowest_profit: extreme(poorest, "profit") },
    path: { highest_return: extreme(best, "return_pct", peak), lowest_return: extreme(worst, "return_pct", trough),
      highest_profit: extreme(richest, "profit", { date: "2016-10-02", return_pct: 45, profit: 9000, invested_amount: 20000 }),
      lowest_profit: extreme(poorest, "profit", { date: "2017-10-02", return_pct: -30, profit: -6000, invested_amount: 20000 }),
      max_drawdown: { value: 50, window: worst, drawdown: { drawdown_pct: 50, peak_date: "2018-06-02", trough_date: "2018-10-02", recovery_date: null } },
      largest_return_retreat: { value: peak.return_pct - best.return_pct, window: best, peak } },
  };
}

export function rollingFixture(parameters: DcaParameters, symbol = "1810.HK"): RollingResult {
  const monthsList = [3, 6, 12, ...Array.from({ length: 24 }, (_, index) => index + 13)];
  return { symbol, currency: "HKD", fingerprint: "a".repeat(64), model_version: "dca-rolling-v10", parameters,
    data_start_date: "2015-01-02", data_end_date: "2026-10-21", bar_count: 3000, eligible_starts: 2700,
    min_months: 3, max_months: 36, elapsed_ms: 120, computed_at: "2026-10-26T00:00:00Z", cached: false,
    threshold_min_samples: 30, threshold_min_entry_span_days: 365, future_profit_guaranteed: false,
    strategies: ROLLING_STRATEGIES.map(row => ({ strategy: row.key, first_90_months: 30, first_all_win_months: null, sustained_all_win_months: null })),
    duration_rows: monthsList.map((months, index) => ({ months, strategies: ROLLING_STRATEGIES.map((strategy, strategyIndex) => ({
      strategy: strategy.key, months, eligible_count: 100, sample_count: 100, unavailable_count: 0,
      win_count: 70 + Math.min(25, index), flat_count: 5, loss_count: 25 - Math.min(25, index),
      win_rate_pct: 70 + Math.min(25, index), worst_return_pct: -20 + strategyIndex, median_return_pct: 9,
      p10_return_pct: -5, p25_return_pct: 2, p75_return_pct: 15, p90_return_pct: 20, best_return_pct: 32,
      median_invested_amount: 10000,
      profit_distribution: { worst: -2000 + strategyIndex * 100, p10: -500, p25: 200, p50: 900, p75: 1500, p90: 2000, best: 3200 },
      recovery: { sample_count: 70, recovered_count: 60, unrecovered_count: 10, recovery_rate_pct: 85.7143,
        min_days: 14, p25_days: 45, p50_days: 100, p75_days: 180, p90_days: 250, max_days: 360,
        median_days_saved_vs_hold: null, recovered_while_hold_unrecovered_count: 0, median_excess_profit_vs_hold: null,
        bins: [
          { key: "le_30", label: "≤1个月", count: 10, pct: 14.29 },
          { key: "d31_90", label: "1-3个月", count: 18, pct: 25.71 },
          { key: "d91_180", label: "3-6个月", count: 16, pct: 22.86 },
          { key: "d181_365", label: "6-12个月", count: 12, pct: 17.14 },
          { key: "gt_365", label: ">1年", count: 4, pct: 5.71 },
          { key: "unrecovered", label: "到期未回本", count: 10, pct: 14.29 },
        ] },
      volatility: {
        annualized_volatility_pct: { mean: 22.4, p50: 21.8, p90: 29.5 },
        downside_volatility_pct: { mean: 15.1, p50: 14.6, p90: 20.2 },
        sharpe_ratio: { mean: 0.65, p50: 0.62, p90: 1.2 },
        sortino_ratio: { mean: 0.92, p50: 0.88, p90: 1.7 },
        calmar_ratio: { mean: 0.48, p50: 0.45, p90: 0.95 },
        ulcer_index: { mean: 8.5, p50: 8.1, p90: 14.2 },
      },
      first_start: "2015-01-02", last_start: "2020-01-02",
      entry_span_days: 1826, threshold_eligible: true, unavailable_reasons: {},
      time_exposure: {
        observed_days: { mean: months * 30, p50: months * 30, p90: months * 30, maximum: months * 30 },
        profit_days: { mean: months * 18, p50: months * 18, p90: months * 24, maximum: months * 27 },
        flat_days: { mean: months * 3, p50: months * 3, p90: months * 6, maximum: months * 12 },
        loss_days: { mean: months * 9, p50: months * 9, p90: months * 15, maximum: months * 24 },
        profit_time_pct: { mean: 60, p50: 60, p90: 80, maximum: 90 },
        flat_time_pct: { mean: 10, p50: 10, p90: 20, maximum: 40 },
        loss_time_pct: { mean: 30, p50: 30, p90: 50, maximum: 80 },
      },
      paired: { sample_count: 100, excluded_count: 0, outperform_count: strategyIndex ? 60 : 0, tie_count: strategyIndex ? 10 : 100,
        underperform_count: strategyIndex ? 30 : 0, outperform_rate_pct: strategyIndex ? 60 : 0, median_return_gap_pp: strategyIndex, median_net_contribution: strategyIndex * 1000 },
      risk: { loss_path_count: 70, unrecovered_count: 20, first_unrecovered_count: 10, unrecovered_rate_pct: 20/70*100, first_recovered_count: 60,
        max_loss_amount: { p50: 1000, p90: 3000, maximum: 5000 }, max_loss_pct: { p50: 10, p90: 20, maximum: 40 },
        longest_profit_days: { p50: 120, p90: 320, maximum: 450 },
        longest_loss_days: { p50: 90, p90: 300, maximum: 400 }, max_drawdown_pct: { p50: 15, p90: 30, maximum: 50 },
        first_recovery_days: { p50: 100, p90: 250, maximum: 360 } },
      extrema: extremaFixture(months, strategyIndex),
    })) })),
  };
}

export async function registerRollingMocks(page: Page, options: { automatic?: boolean; cached?: boolean; insufficient?: boolean } = {}) {
  const runs: Array<Record<string, unknown>> = [];
  const contexts: Array<Record<string, unknown>> = [];
  await page.route("**/api/market-data/dca-rolling-context", async route => {
    const body = route.request().postDataJSON();
    contexts.push(body);
    const { symbol, ...parameters } = body;
    const result = rollingFixture(parameters, symbol);
    const context: RollingContext = { symbol, order_rule: { market: "HK", minimum_quantity: 200, quantity_step: 200, maximum_quantity: 600000, source: "测试", source_url: "" }, fingerprint: result.fingerprint,
      data_start_date: result.data_start_date, data_end_date: result.data_end_date, bar_count: 3000,
      eligible_starts: options.insufficient ? 0 : 2700, estimated_ms: options.automatic ? 200 : 30000, pilot_ms: 10,
      auto_budget_ms: 1000, auto_allowed: Boolean(options.automatic), status: options.insufficient ? "insufficient" : "ready",
      reason: options.insufficient ? "至少需要完整 3 个月本地日线，当前历史不足。" : null,
      result: options.cached ? { ...result, cached: true } : null };
    await route.fulfill({ json: context });
  });
  await page.route("**/api/market-data/dca-rolling", async route => {
    const body = route.request().postDataJSON();
    runs.push(body);
    const { symbol, fingerprint: _fingerprint, automatic: _automatic, ...parameters } = body;
    void _fingerprint; void _automatic;
    const events = [{ type: "progress", completed: 2700, total: 2700, elapsed_ms: 120, progress_pct: 100, remaining_ms: 0, stage: "complete" }, { type: "result", data: rollingFixture(parameters, symbol) }];
    await route.fulfill({ contentType: "application/x-ndjson", body: events.map(row => JSON.stringify(row)).join("\n") + "\n" });
  });
  return { runs, contexts };
}
