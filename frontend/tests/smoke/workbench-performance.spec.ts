import { expect, test, type Page } from "@playwright/test";
import { mkdirSync, readdirSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { registerWorkbenchMocks } from "./workbench-fixtures";

type ApiStatsWindow = Window & {
  __STRATEGY_STUDIO_API_STATS__?: {
    totalCount: number;
    slowCount: number;
    byPath: Record<string, unknown>;
  };
  __STRATEGY_STUDIO_RESET_API_STATS__?: () => void;
};

type HotRoute = {
  path: string;
  role: "heading" | "region";
  name: string;
  budgetMs: number;
  apiBudget: number;
  selector?: string;
};

// 首页改成轻量工作台后，首页与独立页面分别按信息密度约束热启动。
const HOT_ROUTES: HotRoute[] = [
  { path: "/", role: "region" as const, name: "策略研究工作台", budgetMs: 500, apiBudget: 1 },
  { path: "/dashboard", role: "region" as const, name: "策略研究工作台", budgetMs: 500, apiBudget: 1 },
  // 默认收益曲线已开启：目录、列表、曲线各一次；不能沿用只含目录与列表的预算。
  { path: "/signals", role: "region" as const, name: "信号筛选与方案", budgetMs: 500, apiBudget: 3 },
  // 历史与胜率工作区同时挂载，各读取一次合约池目录和任务列表。
  { path: "/dca-pools", role: "heading" as const, name: "股票池定投", budgetMs: 500, apiBudget: 4 },
  { path: "/market-data", role: "heading" as const, name: "数据汇总", budgetMs: 500, apiBudget: 2 },
  { path: "/backtests", role: "region" as const, name: "回测实验正文", budgetMs: 500, apiBudget: 2 },
  { path: "/experiments", role: "heading" as const, name: "实验批次", budgetMs: 500, apiBudget: 1 },
  { path: "/reports", role: "region" as const, name: "结果复盘正文", budgetMs: 500, apiBudget: 2 },
  { path: "/reports/7", role: "region" as const, name: "报告详情正文", budgetMs: 500, apiBudget: 2 },
  { path: "/reports/batches/1", role: "region" as const, name: "合约池汇总概览", budgetMs: 500, apiBudget: 1 },
  { path: "/templates", role: "region" as const, name: "模板研究正文", budgetMs: 500, apiBudget: 1 },
  { path: "/platform", role: "heading" as const, name: "运行维护", budgetMs: 500, apiBudget: 1 },
  { path: "/market-data/kline", role: "region" as const, name: "行情研究上下文", budgetMs: 500, apiBudget: 1 },
  { path: "/market-data/kline?symbol=1810.HK&interval=1d", role: "region" as const, name: "行情研究上下文", budgetMs: 500, apiBudget: 8 },
];

const COVERED_PAGE_PATTERNS = new Set([
  "/",
  "/dashboard",
  "/signals",
  "/dca-pools",
  "/market-data",
  "/market-data/kline",
  "/backtests",
  "/experiments",
  "/reports",
  "/reports/[id]",
  "/reports/batches/[id]",
  "/templates",
  "/platform",
]);

function collectAppPagePatterns(directory: string, segments: string[] = []): string[] {
  const entries = readdirSync(directory, { withFileTypes: true });
  const patterns: string[] = [];
  if (entries.some((entry) => entry.isFile() && entry.name === "page.tsx")) {
    patterns.push(segments.length === 0 ? "/" : `/${segments.join("/")}`);
  }
  for (const entry of entries) {
    if (!entry.isDirectory()) continue;
    if (entry.name.startsWith("_")) continue;
    patterns.push(...collectAppPagePatterns(join(directory, entry.name), [...segments, entry.name]));
  }
  return patterns.sort();
}

test("所有 App Router 业务页面都有热启动预算覆盖", () => {
  const appDirectory = join(process.cwd(), "src", "app");
  const pagePatterns = collectAppPagePatterns(appDirectory);
  const missingPatterns = pagePatterns.filter((pattern) => !COVERED_PAGE_PATTERNS.has(pattern));
  const stalePatterns = Array.from(COVERED_PAGE_PATTERNS).filter((pattern) => !pagePatterns.includes(pattern));
  expect(
    missingPatterns,
    `以下页面缺少 500ms 热启动预算覆盖：${missingPatterns.join(", ")}`,
  ).toEqual([]);
  expect(
    stalePatterns,
    `以下性能覆盖入口已不对应实际 App Router 页面：${stalePatterns.join(", ")}`,
  ).toEqual([]);
});

function routeLocator(page: Page, route: HotRoute) {
  if (route.selector) {
    return page.locator(route.selector).first();
  }
  return page.getByRole(route.role, { name: route.name });
}

test("工作台与核心页面热启动主要内容在预算内稳定", async ({ page }) => {
  await registerWorkbenchMocks(page);
  await page.route("**/api/dca-pools/jobs?**", route => route.fulfill({ json: { items: [] } }));
  const measurements = [];

  try {
    // 先完整打开每个路由，保留既有的预热与新文档导航测量口径。
    for (const route of HOT_ROUTES) {
      await page.goto(route.path, { waitUntil: "domcontentloaded" });
      await expect(routeLocator(page, route)).toBeVisible();
    }

    for (const route of HOT_ROUTES) {
      const elapsedSamples: number[] = [];
      const apiSamples: Array<{ totalCount: number; slowCount: number; byPath: Record<string, unknown> }> = [];

      for (let sampleIndex = 0; sampleIndex < 3; sampleIndex += 1) {
        await page.evaluate(() => (window as ApiStatsWindow).__STRATEGY_STUDIO_RESET_API_STATS__?.());
        const startedAt = Date.now();
        await page.goto(route.path, { waitUntil: "commit" });
        await expect(routeLocator(page, route)).toBeVisible();
        const elapsedMs = Date.now() - startedAt;
        elapsedSamples.push(elapsedMs);
        const stats = await page.evaluate(() => (window as ApiStatsWindow).__STRATEGY_STUDIO_API_STATS__ ?? { totalCount: 0, slowCount: 0, byPath: {} });
        apiSamples.push(stats);
        if (route.path === "/signals") {
          const allowed = new Set(["/api/signals/segments/options", "/api/signals/segments/search", "/api/signals/segments/equity-curve/query"]);
          for (const [path, metric] of Object.entries(stats.byPath)) {
            expect.soft(allowed.has(path), `信号首屏出现额外请求：${path}`).toBeTruthy();
            expect.soft((metric as { count: number }).count, `${path} 不应重复请求`).toBe(1);
          }
        }
        expect.soft(
          stats.totalCount,
          `${route.path} 第 ${sampleIndex + 1} 次热启动业务 API 请求 ${stats.totalCount} 个，应不超过 ${route.apiBudget} 个；路径统计 ${JSON.stringify(stats.byPath)}`,
        ).toBeLessThanOrEqual(route.apiBudget);
        expect.soft(
          stats.slowCount,
          `${route.path} 第 ${sampleIndex + 1} 次热启动不允许出现超过 500ms 的业务 API；路径统计 ${JSON.stringify(stats.byPath)}`,
        ).toBe(0);
      }

      const medianElapsedMs = [...elapsedSamples].sort((left, right) => left - right)[1];
      measurements.push({ path: route.path, elapsedSamples, medianElapsedMs, budgetMs: route.budgetMs, apiBudget: route.apiBudget, apiSamples });
      expect.soft(
        medianElapsedMs,
        `${route.path} 三次热启动耗时 ${elapsedSamples.join(" / ")}ms，中位数 ${medianElapsedMs}ms，应小于 ${route.budgetMs}ms`,
      ).toBeLessThan(route.budgetMs);
    }
  } finally {
    // 即使预算或页面可见性失败，已完成的采样也必须可检查。
    if (process.env.ROUTE_PERF_OUTPUT) {
      mkdirSync(dirname(process.env.ROUTE_PERF_OUTPUT), { recursive: true });
      writeFileSync(process.env.ROUTE_PERF_OUTPUT, JSON.stringify(measurements, null, 2));
    }
  }
});
