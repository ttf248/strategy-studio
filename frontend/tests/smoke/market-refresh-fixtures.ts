import { expect, type Page } from "@playwright/test";
import { mockWorkbenchSnapshot } from "./workbench-fixtures";

export const MARKET_REFRESH_PATHS = {
  summary: "/api/market-data/page-summary",
  coverages: "/api/market-data/coverages",
  tickers: "/api/market-data/market-tickers",
  options: "/api/market-data/sync-options",
  freshness: "/api/market-data/market-universe/freshness",
} as const;

export function marketRefreshSnapshot(completed = false) {
  const snapshot = mockWorkbenchSnapshot();
  snapshot.ingestion_jobs = [{
    id: 600, provider_key: "yahoo", provider_name: "Yahoo Finance", job_type: "yahoo_pipeline_batch",
    status: completed ? "completed" : "running", targets_total: 100, targets_completed: completed ? 100 : 10,
    rows_inserted: completed ? 9999 : 0, rows_updated: 0, error_count: 0,
    requested_at: "2026-06-25T12:00:00+08:00", completed_at: completed ? "2026-06-25T12:15:00+08:00" : "",
    error_message: "", target_symbol: "", target_symbol_set: "nasdaq_100", interval: "all", requested_via: "api",
    workflow_type: "pipeline", summary_json: { symbols_total: 100, symbols_processed: completed ? 100 : 10, progress_pct: completed ? 100 : 10 },
  }];
  snapshot.stats.recent_ingestion_jobs = snapshot.ingestion_jobs;
  if (completed) {
    snapshot.stats.management_overview.price_summary.daily_bar_count = 1234567;
    snapshot.coverages = snapshot.coverages.map(coverage => coverage.symbol === "SPY" && coverage.interval === "1d" ? { ...coverage, bar_count: 9999 } : coverage);
  }
  return snapshot;
}

type VisibilityWindow = Window & { __marketRefreshVisibility?: DocumentVisibilityState };

export async function controlVisibility(page: Page, initial: DocumentVisibilityState = "visible") {
  await page.addInitScript(value => {
    (window as VisibilityWindow).__marketRefreshVisibility = value;
    Object.defineProperty(document, "visibilityState", { configurable: true, get: () => (window as VisibilityWindow).__marketRefreshVisibility });
    Object.defineProperty(document, "hidden", { configurable: true, get: () => (window as VisibilityWindow).__marketRefreshVisibility === "hidden" });
  }, initial);
}

export async function setVisibility(page: Page, visibility: DocumentVisibilityState) {
  await page.evaluate(value => {
    (window as VisibilityWindow).__marketRefreshVisibility = value;
    document.dispatchEvent(new Event("visibilitychange"));
  }, visibility);
}

export function countMarketRefreshRequests(page: Page) {
  const counts: Record<keyof typeof MARKET_REFRESH_PATHS, number> = { summary: 0, coverages: 0, tickers: 0, options: 0, freshness: 0 };
  page.on("request", request => {
    const pathname = new URL(request.url()).pathname;
    for (const [name, path] of Object.entries(MARKET_REFRESH_PATHS)) if (pathname === path) counts[name as keyof typeof counts] += 1;
  });
  return { counts, reset: () => { for (const name of Object.keys(counts)) counts[name as keyof typeof counts] = 0; } };
}

export async function readyMarketRefreshPage(page: Page) {
  await page.goto("/market-data");
  await expect(page.locator(".mr-sidebar-job-row")).toContainText("#600");
  await expect(page.getByLabel("合约池成员预览")).toContainText("SPY");
  await page.waitForTimeout(1000);
}
