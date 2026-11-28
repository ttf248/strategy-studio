import { expect, type Page } from "@playwright/test";
import { mockPlatformStatus, mockWorkbenchSnapshot, registerWorkbenchMocks } from "./workbench-fixtures";

export const SHARED_REFRESH_ROUTES = [
  { path: "/", intervalMs: 4000, endpoints: ["/api/workbench/snapshot", "/api/dashboard/snapshot"] },
  { path: "/dashboard", intervalMs: 4000, endpoints: ["/api/workbench/snapshot", "/api/dashboard/snapshot"] },
  { path: "/backtests", intervalMs: 3000, endpoints: ["/api/backtests", "/api/backtests/summary"] },
  { path: "/platform", intervalMs: 5000, endpoints: ["/api/platform/status"] },
  { path: "/reports?tab=batches", intervalMs: 15000, endpoints: ["/api/report-batches"] },
] as const;

export function sharedRefreshSnapshot(active = true) {
  const snapshot = mockWorkbenchSnapshot();
  snapshot.jobs = [{ id: 901, status: active ? "running" : "succeeded", job_type: "backtest", request_payload: { symbol: "SPY", interval: "1d", strategy_kind: "grid" }, progress_pct: active ? 25 : 100, runtime_details: { stage_label: active ? "共享刷新样本" : "完成样本", elapsed_seconds: 30 }, submitted_at: "2026-06-25T12:00:00+08:00", started_at: "2026-06-25T12:00:01+08:00", completed_at: active ? "" : "2026-06-25T12:00:30+08:00", error_message: "", reports: active ? [] : [{ id: 7, report_name: "共享刷新结果", strategy_kind: "grid", interval: "1d" }] }];
  snapshot.backtest_summary.active_count = active ? 1 : 0;
  snapshot.backtest_summary.total_count = 1;
  snapshot.backtest_summary.completed_count = active ? 0 : 1;
  snapshot.backtest_summary.status_counts = [{ key: active ? "running" : "succeeded", count: 1 }];
  snapshot.header_summary.backtests = snapshot.backtest_summary;
  return snapshot;
}

export async function registerSharedRefreshMocks(page: Page, active: () => boolean = () => true) {
  await registerWorkbenchMocks(page, () => sharedRefreshSnapshot(active()));
  await page.route("**/api/platform/status", route => {
    const status = mockPlatformStatus();
    status.queue = { queued: 0, running: active() ? 1 : 0, cancel_requested: 0, failed: 0 };
    return route.fulfill({ json: status });
  });
  await page.route("**/api/report-batches?**", route => route.fulfill({ json: [{
    id: 1, experiment_key: "shared_refresh", experiment_name: "共享刷新批次", description: "周期读取样本", experiment_kind: "rolling", symbol_pool_key: "nasdaq_100", status: active() ? "running" : "completed", created_at: "2026-06-25T12:00:00+08:00", updated_at: "2026-06-25T12:00:30+08:00", summary: { run_count: 1 }, metrics: { completed_count: active() ? 0 : 1, average_return_pct: 8.2 },
  }] }));
}

export function countSharedRequests(page: Page, endpoints: readonly string[]) {
  const counts = Object.fromEntries(endpoints.map(endpoint => [endpoint, 0]));
  page.on("request", request => { const pathname = new URL(request.url()).pathname; if (pathname in counts) counts[pathname] += 1; });
  return counts;
}

export async function readySharedPage(page: Page, route: typeof SHARED_REFRESH_ROUTES[number], counts: Record<string, number>) {
  await page.goto(route.path);
  await expect.poll(() => Object.values(counts).every(value => value >= 1)).toBeTruthy();
  await expect(page.locator("main.app-main-v2")).toBeVisible();
  if (route.path === "/" || route.path === "/dashboard") await expect(page.getByRole("region", { name: "工作台详情", exact: true })).toBeVisible();
  await page.waitForTimeout(400);
}

type TimerWindow = Window & { __sharedTimers?: { created: number; wakeups: number; active: Map<number, number> } };
export async function monitorSharedTimers(page: Page) {
  await page.addInitScript(() => {
    const state = { created: 0, wakeups: 0, active: new Map<number, number>() };
    (window as TimerWindow).__sharedTimers = state;
    const timerHost = window as unknown as { setInterval: (handler: TimerHandler, delay?: number, ...args: unknown[]) => number; clearInterval: (id?: number) => void };
    const start = timerHost.setInterval.bind(window), stop = timerHost.clearInterval.bind(window);
    timerHost.setInterval = (handler: TimerHandler, delay?: number, ...args: unknown[]) => {
      if (typeof handler !== "function" || ![3000, 4000, 5000, 15000].includes(delay ?? 0)) return start(handler, delay, ...args);
      state.created += 1;
      const id = start(() => { state.wakeups += 1; handler(...args); }, delay);
      state.active.set(id, delay ?? 0);
      return id;
    };
    timerHost.clearInterval = id => { if (id !== undefined) state.active.delete(id); stop(id); };
  });
}
export async function sharedTimers(page: Page) {
  return page.evaluate(() => {
    const state = (window as TimerWindow).__sharedTimers!;
    return { created: state.created, wakeups: state.wakeups, active: [...state.active.values()] };
  });
}

export async function freezeSharedDate(page: Page) {
  // 只固定日期；保留原生计时器，避免覆盖用于计数的 setInterval 包裹层。
  await page.addInitScript(() => {
    const NativeDate = Date;
    const fixed = NativeDate.parse("2026-10-26T00:00:00Z");
    window.Date = new Proxy(NativeDate, {
      construct(target, args) { return Reflect.construct(target, args.length ? args : [fixed]); },
      apply() { return new NativeDate(fixed).toString(); },
      get(target, key, receiver) { return key === "now" ? () => fixed : Reflect.get(target, key, receiver); },
    });
  });
}
