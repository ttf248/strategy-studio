import { existsSync, readFileSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { FULL_CAPABILITIES, type ModuleId, type RuntimeCapabilities } from "../../src/lib/runtime-capabilities";
import { DEFAULT_DCA_PARAMETERS } from "../../src/lib/dca-config-rules";
import { poolHistoryDetail } from "./dca-pool-detail-fixture";
import { registerWorkbenchMocks } from "./workbench-fixtures";

const runtimePath = resolve(".next/standalone/strategy-studio-frontend-runtime.json");

function profile(
  id: string, label: string, explicit: ModuleId, dependencies: ModuleId[], entry: string,
): RuntimeCapabilities {
  const enabled = [...dependencies, explicit];
  return {
    ...FULL_CAPABILITIES,
    profile: id, profile_label: label, requested_modules: [explicit], default_route: entry,
    enabled_modules: enabled,
    disabled_modules: FULL_CAPABILITIES.enabled_modules.filter((module) => !enabled.includes(module)),
    modules: Object.fromEntries(enabled.map((module) => [
      module, { ...FULL_CAPABILITIES.modules[module],
        load_mode: module === explicit ? "explicit" : "dependency", required_by: module === explicit ? [] : [explicit] },
    ])),
    workers: { work_pool_queues: [], dca_pool_worker: explicit === "dca" },
    navigation: FULL_CAPABILITIES.navigation.filter((item) => enabled.includes(item.module_id)).map((item) => ({
      ...item,
      load_mode: item.module_id === explicit ? "explicit" : "dependency",
      visible_in_topbar: item.module_id === explicit,
    })),
    allowed_route_prefixes: [entry, "/market-data", "/market-data/kline"],
  };
}

const dcaCapabilities = profile("dca-only", "定投研究工作台", "dca", ["symbols", "market_data"], "/dca-pools");
const reportCapabilities = profile("report-viewer", "报告复盘", "reports", ["symbols", "market_data", "strategies"], "/reports");

async function setup(page: Page, capabilities: RuntimeCapabilities) {
  const original = existsSync(runtimePath) ? readFileSync(runtimePath) : null;
  const config = original ? JSON.parse(original.toString()) : {
    frontendHost: "127.0.0.1", frontendPort: 3000, apiOrigin: "http://127.0.0.1:8000",
  };
  const temporary = runtimePath + ".test-tmp";
  writeFileSync(temporary, JSON.stringify({ ...config, schemaVersion: 2, capabilities }));
  renameSync(temporary, runtimePath);
  const unexpected: string[] = [];
  await page.route("**/api/**", (route) => {
    unexpected.push(new URL(route.request().url()).pathname);
    return route.fulfill({ status: 503, json: { detail: "Unexpected modular smoke request" } });
  });
  await registerWorkbenchMocks(page);
  await page.route("**/api/runtime/capabilities", (route) => route.fulfill({ json: capabilities }));
  const forbidden = capabilities.profile === "dca-only"
    ? /^\/api\/(?:backtests|strategies|templates|reports|macro-data|signals|dashboard|workbench|principal|market-data\/(?:research-catalog|signals|indicators))/
    : /^\/api\/(?:backtests|dca-pools|market-data\/dca-|signals|macro-data|dashboard|workbench)/;
  const disabledRequests: string[] = [];
  page.on("request", (request) => {
    const pathname = new URL(request.url()).pathname;
    if (forbidden.test(pathname)) disabledRequests.push(pathname);
  });
  return {
    disabledRequests, unexpected,
    restore() {
      if (original === null) rmSync(runtimePath, { force: true });
      else {
        writeFileSync(temporary, original);
        renameSync(temporary, runtimePath);
      }
    },
  };
}

test("定投预设在 SSR 重定向并阻止未启用页面请求，保留 K 线定投深链", async ({ page, request }) => {
  const runtime = await setup(page, dcaCapabilities);
  try {
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.route("**/api/market-data/kline-context?**", (route) => route.fulfill({ json: {
      chart_summary: {
        symbol: "SPY", instrument_name: "测试定投标的", exchange: "US", asset_type: "equity",
        default_interval: "1d", latest_bar_time: "2026-06-15 00:00:00",
        intervals: [{ interval: "1d", bar_count: 6, start_time: "2026-01-01", end_time: "2026-06-15" }],
      },
    } }));
    await page.route("**/api/symbol-pools", (route) => route.fulfill({ json: { items: [{ key: "tech", label: "科技股票池" }] } }));
    await page.route("**/api/symbol-pools/tech", (route) => route.fulfill({ json: { key: "tech", label: "科技股票池", members: [] } }));
    await page.addInitScript(() => localStorage.setItem("dca-pools:history", "modular-history"));
    const detail = poolHistoryDetail();
    const job = { id: "modular-history", pool_key: "tech", pool_name: "科技股票池", mode: "history",
      status: "succeeded", parameters: DEFAULT_DCA_PARAMETERS, total: 1, completed: 1,
      created_at: 1793145600, updated_at: 1793145600, counts: { succeeded: 1 }, progress_pct: 100 };
    await page.route("**/api/dca-pools/jobs**", (route) => {
      const path = new URL(route.request().url()).pathname;
      if (path.endsWith("/jobs")) return route.fulfill({ json: { items: [job] } });
      if (path.endsWith("/results")) return route.fulfill({ json: {
        total: 1, currencies: ["USD"], counts: { succeeded: 1 }, items: [{
          symbol: "SPY", name: "测试定投标的", currency: "USD", status: "succeeded", progress: 100,
          data_start_date: "2026-06-14", data_end_date: "2026-06-15", return_pct: 2, max_drawdown: 1,
        }],
      } });
      return route.fulfill({ json: path.includes("/items/") ? detail : job });
    });
    await page.route("**/api/market-data/dca-comparison", (route) => route.fulfill({ json: {
      ...detail, parameters: route.request().postDataJSON(), strategies: [detail.result], curves: [],
    } }));
    await page.route("**/api/market-data/dca-details", (route) => route.fulfill({ json: detail }));
    for (const path of ["/", "/dashboard"]) {
      const home = await request.get(path, { maxRedirects: 0 });
      expect(home.status()).toBe(307);
      expect(new URL(home.headers().location, home.url()).pathname).toBe("/dca-pools");
    }
    await page.goto("/");
    await expect(page).toHaveURL(/\/dca-pools$/);
    await page.getByRole("button", { name: "展开主导航" }).click();
    const nav = page.getByRole("navigation", { name: "主导航" });
    await expect(nav.getByRole("link")).toHaveText(["股票池定投"]);
    await expect(page.getByRole("button", { name: "定投研究 · 3 模块" })).toBeVisible();
    await expect(page.getByRole("link", { name: "发起实验" })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "提醒中心" })).toHaveCount(0);
    await page.keyboard.press("Escape");
    await page.getByRole("link", { name: /测试定投标的.*SPY/ }).click();
    await expect(page).toHaveURL(/\/market-data\/kline\?/);
    await expect(page.locator("#dca-research-panel")).toBeVisible();
    await expect(page.getByRole("toolbar", { name: "K线图工具栏" })).toBeVisible();
    await expect(page.getByLabel("信号选择")).toHaveCount(0);
    await expect(page.getByLabel("宏观图层")).toHaveCount(0);
    await expect(page.getByRole("button", { name: "返回股票池定投" })).toBeVisible();
    await page.goto("/backtests");
    await expect(page.getByRole("heading", { name: /策略回测.*未加载/ })).toBeVisible();
    await expect(page.locator(".module-command code")).toHaveText("start.bat --modules dca,backtests");
    expect(runtime.disabledRequests).toEqual([]);
  } finally {
    runtime.restore();
  }
});

test("按需工作台保留已启用的回测与报告入口，隐藏信号和定投", async ({ page }) => {
  const capabilities = profile("custom", "按需工作台", "dashboard",
    ["symbols", "market_data", "strategies", "backtests", "reports"], "/");
  const runtime = await setup(page, capabilities);
  try {
    await page.goto("/dashboard");
    const entries = page.getByRole("region", { name: "研究入口" });
    await expect(entries.getByRole("heading")).toHaveText(["行情研究", "回测与复盘"]);
    await expect(entries.getByRole("link", { name: "回测实验" })).toHaveAttribute("href", "/backtests");
    await expect(entries.getByRole("link", { name: "报告中心" })).toHaveAttribute("href", "/reports");
    await expect(entries.getByRole("button", { name: "快速发起信号回测" })).toHaveCount(0);
    await expect(page.getByRole("region", { name: "近期信号" })).toHaveCount(0);
    await expect(page.getByRole("region", { name: "最近报告" })).toBeVisible();
  } finally {
    runtime.restore();
  }
});

test("报告复盘仅显示报告入口，保留成交图与双主题响应式守卫", async ({ page }, testInfo) => {
  const runtime = await setup(page, reportCapabilities);
  try {
    await page.goto("/reports/7");
    await expect(page.getByRole("navigation", { name: "主导航" }).getByRole("link")).toHaveText(["策略回报"]);
    await expect(page.locator(".page-hero--report-detail")).toBeVisible();
    await expect(page.getByRole("link", { name: /重跑/ })).toHaveCount(0);
    await expect(page.getByRole("link", { name: /查看价格 K 线/ })).toBeVisible();
    await page.getByRole('button', { name: '加载 K 线图' }).click();
    await expect(page.getByTestId('report-kline-section').locator('canvas:visible').first()).toBeVisible();
    for (const [theme, width] of [["cool-blue", 1280], ["classic-warm", 390]] as const) {
      await page.setViewportSize({ width, height: 890 });
      await page.evaluate((id) => localStorage.setItem("strategy-studio.theme.v1", id), theme);
      await page.goto("/backtests");
      await expect(page.locator(".module-disabled-shell")).toBeVisible();
      await page.getByRole("button", { name: "报告复盘 · 4 模块" }).click();
      await expect(page.locator(".module-scope-popover")).toBeVisible();
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      await page.screenshot({ path: testInfo.outputPath(`module-guard-${theme}-${width}.png`) });
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
      for (const selector of [".module-disabled-shell", ".module-scope-popover"]) {
        const box = (await page.locator(selector).boundingBox())!;
        expect(box.x).toBeGreaterThanOrEqual(0);
        expect(box.x + box.width).toBeLessThanOrEqual(width + 1);
      }
    }
    expect(runtime.disabledRequests).toEqual([]);
  } finally {
    runtime.restore();
  }
});
