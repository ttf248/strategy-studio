import { expect, test, type Page } from "@playwright/test";
import { registerWorkbenchMocks } from "./workbench-fixtures";

const STORAGE_KEY = "strategy-studio.theme.v1";
const routes = ["/", "/dashboard", "/signals", "/dca-pools", "/market-data", "/market-data/kline?symbol=SPY&interval=1d", "/backtests", "/experiments", "/reports", "/reports/7", "/reports/batches/1", "/templates", "/platform"];

async function mocks(page: Page) {
  await page.route("**/api/**", route => route.fulfill({ status: 503, json: { detail: "主题测试：未模拟的业务接口暂不可用" } }));
  await registerWorkbenchMocks(page);
  await page.route("**/api/dca-pools/jobs?**", route => route.fulfill({ json: { items: [] } }));
}

async function switchTheme(page: Page, label: "清爽蓝灰（默认）" | "经典暖白") {
  const navigation = page.getByRole("button", { name: "展开主导航" });
  if (await navigation.isVisible()) await navigation.click();
  await page.getByRole("button", { name: "切换主题" }).click();
  await page.getByRole("menuitem", { name: label, exact: true }).click();
  await expect(page.getByRole("menu")).not.toBeVisible();
}

for (const theme of [
  { id: "cool-blue", background: "rgb(244, 246, 249)", warning: "rgb(255, 245, 223)" },
  { id: "classic-warm", background: "rgb(246, 241, 231)", warning: "rgb(247, 231, 208)" },
]) {
  for (const width of [390, 768, 1280, 1920]) {
    test(`${theme.id} 在 ${width}px 覆盖全部网站路由`, async ({ page }, testInfo) => {
      test.setTimeout(180_000);
      await page.setViewportSize({ width, height: 1000 });
      await page.addInitScript(({ key, id }) => localStorage.setItem(key, id), { key: STORAGE_KEY, id: theme.id });
      await mocks(page);
      const errors: string[] = [];
      page.on("pageerror", error => errors.push(error.message));
      for (const [index, route] of routes.entries()) {
        const collapsedNavigation = route.startsWith("/market-data/kline") || route === "/dca-pools";
        await page.goto(route, { waitUntil: "domcontentloaded" });
        await expect(page.locator("html")).toHaveAttribute("data-theme", theme.id);
        await expect(page.locator(".app-shell-v2")).toHaveCSS("background-color", theme.background);
        await expect(page.locator(".app-shell-v2 > main.app-main-v2")).toBeVisible();
        await expect(page.getByRole("button", { name: "切换主题" })).toBeVisible({ visible: !collapsedNavigation });
        if (route === "/reports/7") {
          await expect(page.locator("#report-equity canvas").first()).toBeVisible();
          await page.getByRole("button", { name: "加载 K 线图", exact: true }).click();
          await expect(page.getByTestId("report-kline-section").locator("canvas:visible").first()).toBeVisible();
          await page.evaluate(() => window.scrollTo(0, 0));
        }
        await expect(page.locator(".ant-skeleton:visible")).toHaveCount(0);
        await page.evaluate(() => document.fonts.ready);
        const warning = page.locator(".inline-error-banner").first();
        if (await warning.isVisible()) await expect(warning).toHaveCSS("background-color", theme.warning);
        if (width >= 1280 && !collapsedNavigation) {
          const navigation = (await page.getByRole("navigation", { name: "主导航" }).boundingBox())!;
          const search = (await page.getByRole("textbox", { name: "全局搜索" }).boundingBox())!;
          expect(navigation.x + navigation.width + 8).toBeLessThanOrEqual(search.x);
        }
        await page.screenshot({ path: testInfo.outputPath(`page-${index}.png`), animations: "disabled" });
      }
      expect(errors).toEqual([]);
    });
  }
}

test("切换主题保留表单和图表实例，并跨标签同步与刷新恢复", async ({ page, context }) => {
  await mocks(page);
  await page.goto("/backtests?symbol=SPY&interval=1d");
  const input = page.getByLabel(/并行任务数/);
  await expect(input).toBeEnabled();
  await input.fill("3");
  await input.blur();
  await expect(input).toHaveValue("3");
  const originalInput = await input.elementHandle();
  await switchTheme(page, "经典暖白");
  await expect(input).toHaveValue("3");
  expect(await originalInput!.evaluate(node => node.isConnected)).toBe(true);
  await expect(page.locator("html")).toHaveAttribute("data-theme", "classic-warm");

  const second = await context.newPage();
  await mocks(second);
  await second.goto("/reports/7");
  await expect(second.locator("html")).toHaveAttribute("data-theme", "classic-warm");
  const chart = second.locator("#report-equity [_echarts_instance_]");
  await expect(chart.locator("canvas").first()).toBeVisible();
  const instanceId = await chart.getAttribute("_echarts_instance_");
  const originalCanvas = await chart.locator("canvas").first().elementHandle();
  await switchTheme(page, "清爽蓝灰（默认）");
  await expect(second.locator("html")).toHaveAttribute("data-theme", "cool-blue");
  await expect(chart).toHaveAttribute("_echarts_instance_", instanceId!);
  expect(await originalCanvas!.evaluate(node => node.isConnected)).toBe(true);
  await second.reload();
  await expect(second.locator("html")).toHaveAttribute("data-theme", "cool-blue");
  await second.close();
});

test("禁用存储仍可切换当前页面，非法偏好使用默认主题", async ({ page }) => {
  await page.addInitScript(() => {
    localStorage.setItem("strategy-studio.theme.v1", "invalid");
    Storage.prototype.setItem = () => { throw new Error("storage unavailable"); };
  });
  await mocks(page);
  await page.goto("/");
  await expect(page.locator("html")).toHaveAttribute("data-theme", "cool-blue");
  await switchTheme(page, "经典暖白");
  await expect(page.locator("html")).toHaveAttribute("data-theme", "classic-warm");
});

test("旧主题在应用脚本加载前已用于正文和 Antd 主按钮", async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem("strategy-studio.theme.v1", "classic-warm"));
  await page.route("**/_next/static/**/*.js", route => route.abort());
  await page.goto("/backtests");
  await expect(page.locator("html")).toHaveAttribute("data-theme", "classic-warm");
  await expect(page.locator(".app-shell-v2")).toHaveCSS("background-color", "rgb(246, 241, 231)");
  const button = page.getByRole("button", { name: "开始回测" });
  await expect(button).toHaveCSS("--ant-color-primary", "#2f6b57");
  await expect(button).toHaveCSS("--ant-color-bg-container", "#fdfaf1");
});
