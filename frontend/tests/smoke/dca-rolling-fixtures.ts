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
  return { symbol, currency: "HKD", fingerprint: "a".repeat(64), model_version: "dca-rolling-v9", parameters,
    data_start_date: "2015-01-02", data_end_date: "2026-10-21", bar_count: 3000, eligible_starts: 2700,
    min_months: 13, max_months: 36, elapsed_ms: 120, computed_at: "2026-10-26T00:00:00Z", cached: false,
    threshold_min_samples: 30, threshold_min_entry_span_days: 365, future_profit_guaranteed: false,
    strategies: ROLLING_STRATEGIES.map(row => ({ strategy: row.key, first_90_months: 30, first_all_win_months: null, sustained_all_win_months: null })),
    duration_rows: Array.from({ length: 24 }, (_, index) => ({ months: index + 13, strategies: ROLLING_STRATEGIES.map((strategy, strategyIndex) => ({
      strategy: strategy.key, months: index + 13, eligible_count: 100, sample_count: 100, unavailable_count: 0,
      win_count: 70 + Math.min(25, index), flat_count: 5, loss_count: 25 - Math.min(25, index),
      win_rate_pct: 70 + Math.min(25, index), worst_return_pct: -20 + strategyIndex, median_return_pct: 9,
      p10_return_pct: -5, p90_return_pct: 20, best_return_pct: 32, first_start: "2015-01-02", last_start: "2020-01-02",
      entry_span_days: 1826, threshold_eligible: true, unavailable_reasons: {},
      time_exposure: {
        observed_days: { mean: (index + 13) * 30, p50: (index + 13) * 30, p90: (index + 13) * 30, maximum: (index + 13) * 30 },
        profit_days: { mean: (index + 13) * 18, p50: (index + 13) * 18, p90: (index + 13) * 24, maximum: (index + 13) * 27 },
        flat_days: { mean: (index + 13) * 3, p50: (index + 13) * 3, p90: (index + 13) * 6, maximum: (index + 13) * 12 },
        loss_days: { mean: (index + 13) * 9, p50: (index + 13) * 9, p90: (index + 13) * 15, maximum: (index + 13) * 24 },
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
      extrema: extremaFixture(index + 13, strategyIndex),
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
      reason: options.insufficient ? "至少需要完整 13 个月本地日线，当前历史不足。" : null,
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
