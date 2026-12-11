import { expect, test, type Page } from "@playwright/test";
import { mockWorkbenchSnapshot, registerWorkbenchMocks } from "./workbench-fixtures";

const PRIMARY_NAV_LABELS = ["工作台", "信号预览", "股票池定投", "行情数据", "策略回测", "策略回报", "策略模板", "运行维护"];

async function registerTopbarMocks(page: Page) {
  // 顶栏测试只关心导航壳层。未显式模拟的业务接口返回 503，
  // 让页面进入错误/空态，避免测试误依赖本机后端。
  await page.route("**/api/**", async (route) => {
    await route.fulfill({
      status: 503,
      json: { detail: "topbar smoke mock: endpoint is intentionally unavailable" },
    });
  });
  await registerWorkbenchMocks(page, () => mockWorkbenchSnapshot());
  await page.route("**/api/principal/portfolio/snapshot", async (route) => {
    await route.fulfill({
      json: {
        principal_key: "smoke",
        source: "default",
        has_data: false,
        focus_report_id: null,
        symbol: "SPY",
        currency: "USD",
        total_capital: null,
        final_equity: null,
        today_pnl: null,
        today_pnl_pct: null,
        holding_pnl: null,
        holding_pnl_pct: null,
        display_message: "暂无真实资金快照",
        generated_at: "2026-06-16T00:00:00+08:00",
      },
    });
  });
  await page.route("**/api/experiments?limit=50", async (route) => {
    await route.fulfill({ json: [] });
  });
  await page.route("**/api/market-data/instruments", async (route) => {
    await route.fulfill({
      json: [
        {
          symbol: "SPY",
          name: "SPDR S&P 500 ETF",
          exchange: "US",
          intervals: ["1d"],
          last_end_time: "2026-06-15 00:00:00",
        },
      ],
    });
  });
  await page.route("**/api/market-data/chart-summary?symbol=SPY", async (route) => {
    await route.fulfill({
      json: {
        symbol: "SPY",
        instrument_name: "SPDR S&P 500 ETF",
        exchange: "US",
        asset_type: "equity",
        default_interval: "1d",
        intervals: [
          {
            interval: "1d",
            bar_count: 2,
            start_time: "2026-06-14 00:00:00",
            end_time: "2026-06-15 00:00:00",
            last_ingested_at: "2026-06-15 01:00:00+08:00",
            provider_key: "yahoo",
            provider_name: "Yahoo Finance",
            adjustment_kind: "raw",
            series_id: 1,
          },
        ],
        latest_bar_time: "2026-06-15 00:00:00",
        latest_ingested_at: "2026-06-15 01:00:00+08:00",
      },
    });
  });
  await page.route("**/api/market-data/bars?symbol=SPY&interval=1d&limit=300", async (route) => {
    await route.fulfill({
      json: [
        {
          symbol: "SPY",
          interval: "1d",
          bar_time: "2026-06-14 00:00:00",
          open: 500,
          high: 506,
          low: 498,
          close: 504,
          adj_close: 504,
          volume: 100000,
          source: "yahoo",
        },
        {
          symbol: "SPY",
          interval: "1d",
          bar_time: "2026-06-15 00:00:00",
          open: 504,
          high: 510,
          low: 503,
          close: 508,
          adj_close: 508,
          volume: 110000,
          source: "yahoo",
        },
      ],
    });
  });
  await page.route("**/api/macro-data/series", async (route) => {
    await route.fulfill({ json: [] });
  });
  await page.route("**/api/macro-data/chart-summary", async (route) => {
    await route.fulfill({
      json: {
        series_count: 0,
        point_count: 0,
        fx_series_count: 0,
        yield_series_count: 0,
        latest_data_date: "",
        latest_ingested_at: "",
        missing_count: 0,
        stale_count: 0,
        status: "empty",
        category_counts: [],
        source_counts: [],
        series: [],
      },
    });
  });
  await page.route("**/api/platform/status", async (route) => {
    await route.fulfill({
      json: {
        api: { status: "ok", host: "127.0.0.1", port: 8000, base_url: "http://127.0.0.1:8000" },
        frontend: { status: "ok", host: "127.0.0.1", port: 3000, base_url: "http://127.0.0.1:3000" },
        database: { status: "ok", url: "postgresql://mock", table_count: 0 },
        market_data_runtime: {
          yahoo: {
            status: "ok",
            proxy_configured: false,
            proxy_source: "none",
            default_symbol_set: "US Equities",
            workflow_intervals: ["1d"],
          },
        },
        heartbeats: [],
        queue: { queued: 0, running: 0, failed: 0, succeeded: 0 },
        process_control_enabled: false,
        sync_schedule: [],
      },
    });
  });
  await page.route("**/api/platform/processes", async (route) => {
    await route.fulfill({ json: [] });
  });
  await page.route("**/api/platform/logs?**", async (route) => {
    await route.fulfill({ json: { service: "all", lines: [], entries: [] } });
  });
  await page.route("**/api/platform/queue-timeseries?**", async (route) => {
    await route.fulfill({ json: { samples: [], window_hours: 6, bucket_minutes: 15 } });
  });
  await page.route("**/api/platform/queue-detail?**", async (route) => {
    await route.fulfill({
      json: {
        summary: {},
        runtime: {},
        items: [],
        window: { limit: 40, returned_count: 0, generated_at: "2026-06-16T00:00:00+08:00" },
      },
    });
  });
}

async function expectActiveNav(page: Page, path: string, label: string) {
  await page.goto(path, { waitUntil: "domcontentloaded" });
  if (path.startsWith("/market-data/kline") || path.startsWith("/dca-pools")) {
    await page.getByRole("button", { name: "展开主导航" }).click();
  }
  const nav = page.getByRole("navigation", { name: "主导航" });
  await expect(nav).toBeVisible();
  await expect(nav.locator("a.is-active")).toHaveText(label);
}

test("顶部菜单包含信号预览一级入口", async ({ page }) => {
  await registerTopbarMocks(page);
  await page.goto("/", { waitUntil: "domcontentloaded" });

  const nav = page.getByRole("navigation", { name: "主导航" });
  await expect(nav.getByRole("link")).toHaveText(PRIMARY_NAV_LABELS);
  await expect(nav.getByRole("link", { name: "研究工作台" })).toHaveCount(0);
  await expect(nav.getByRole("link", { name: "行情研究" })).toHaveCount(0);
  await expect(nav.getByRole("link", { name: "报告中心" })).toHaveCount(0);
});

test("K 线页导航默认收起，悬浮按钮为股票搜索留出空间", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await registerTopbarMocks(page);
  for (const width of [1600, 1280, 768, 390]) {
    await page.setViewportSize({ width, height: 1000 });
    await page.goto("/market-data/kline?symbol=SPY&interval=1d");
    const trigger = page.getByRole("button", { name: "展开主导航" });
    const search = page.getByPlaceholder("搜索合约代码 / 名称");
    await expect(trigger).toBeVisible();
    await expect(trigger).toHaveAttribute("aria-expanded", "false");
    await expect(page.getByRole("navigation", { name: "主导航" })).not.toBeVisible();
    await expect(page.locator(".topbar-v2")).toHaveCount(0);
    await expect(search).toBeVisible();
    const buttonBox = (await trigger.boundingBox())!;
    // 行情工具栏会自适应分配宽度；检查完整控件不被导航覆盖，并验证输入可用。
    const searchBox = (await page.locator(".kline-instrument-control .instrument-lookup").boundingBox())!;
    expect(buttonBox.x + buttonBox.width + 8).toBeLessThanOrEqual(searchBox.x);
    // 数据错误提示可能在测量间插入；同一帧读取两者，避免将页面位移误报为控件错位。
    await expect.poll(() => page.locator(".kline-command-card").evaluate(card => {
      const lookup = card.querySelector(".kline-instrument-control .instrument-lookup")!;
      return lookup.getBoundingClientRect().top - card.getBoundingClientRect().top;
    })).toBeLessThan(20);
    expect(searchBox.x + searchBox.width).toBeLessThanOrEqual(width);
    await search.click();
    await expect(search).toBeFocused();
    await search.fill("510300.SS");
    await expect(search).toHaveValue("510300.SS");

    await trigger.click();
    const drawer = page.getByRole("dialog", { name: "导航与搜索" });
    await expect(drawer).toBeVisible();
    await expect(drawer.getByRole("navigation", { name: "主导航" }).getByRole("link")).toHaveText(PRIMARY_NAV_LABELS);
    await expect(drawer.getByRole("link", { name: "发起实验" })).toBeVisible();
    await expect(trigger).toHaveAttribute("aria-expanded", "true");
    await page.keyboard.press("Escape");
    await expect(drawer).not.toBeVisible();
    await expect(trigger).toBeFocused();
  }

  await page.keyboard.press("Control+k");
  const drawer = page.getByRole("dialog", { name: "导航与搜索" });
  await expect(drawer).toBeVisible();
  await expect(drawer.getByRole("textbox", { name: "全局搜索" })).toBeFocused();
  await drawer.getByRole("button", { name: "Close", exact: true }).click();
  await expect(drawer).not.toBeVisible();

  await page.getByRole("button", { name: "展开主导航" }).click();
  await page.getByRole("navigation", { name: "主导航" }).getByRole("link", { name: "行情数据" }).click();
  await expect(page).toHaveURL(/\/market-data$/);
  await expect(page.locator(".topbar-v2")).toBeVisible();
  await expect(page.getByRole("button", { name: "展开主导航" })).toHaveCount(0);
  expect(errors).toEqual([]);
});

test("顶部菜单深层路由归属保持稳定", async ({ page }) => {
  await registerTopbarMocks(page);

  await expectActiveNav(page, "/", "工作台");
  await expectActiveNav(page, "/dashboard", "工作台");
  await expectActiveNav(page, "/signals", "信号预览");
  await expectActiveNav(page, "/dca-pools", "股票池定投");
  await expectActiveNav(page, "/market-data", "行情数据");
  await expectActiveNav(page, "/market-data/kline?symbol=SPY&interval=1d", "行情数据");
  await expectActiveNav(page, "/backtests", "策略回测");
  await expectActiveNav(page, "/experiments", "策略回测");
  await expectActiveNav(page, "/reports", "策略回报");
  await expectActiveNav(page, "/reports/7", "策略回报");
  await expectActiveNav(page, "/templates", "策略模板");
  await expectActiveNav(page, "/platform", "运行维护");
});
