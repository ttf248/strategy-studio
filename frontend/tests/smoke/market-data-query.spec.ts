import { expect, test, type Page } from "@playwright/test";
import { registerWorkbenchMocks } from "./workbench-fixtures";

async function mocks(page: Page) {
  await page.route("**/api/**", route => route.fulfill({ status: 501, json: { detail: "uncovered fixture" } }));
  await registerWorkbenchMocks(page);
}
const input = (page: Page) => page.getByPlaceholder("输入代码 / 名称，例如 1810.HK、SPY", { exact: true });
async function singleMode(page: Page) {
  await expect(page.getByLabel("行情核心指标")).toBeVisible();
  await page.locator(".ant-segmented-item", { hasText: "单合约同步" }).click();
  await expect(page.getByLabel("当前运行配置")).toContainText("指标 2 项");
}

for (const query of ["", "?symbol=SPY&interval=15m"]) {
  test(`行情${query ? "预设" : "默认"}入口在应用脚本未加载时显示原等待态`, async ({ browser, baseURL }) => {
    const context = await browser.newContext({ baseURL });
    try {
      const page = await context.newPage();
      const apiReads: string[] = [];
      await page.route("**/_next/static/**/*.js", route => route.abort());
      page.on("request", request => { if (new URL(request.url()).pathname.startsWith("/api/")) apiReads.push(request.url()); });
      await page.goto(`/market-data${query}`);
      await expect(page.getByRole("heading", { name: "数据汇总", exact: true })).toBeVisible();
      await expect(page.getByText("正在读取行情工作台摘要与质量指标。", { exact: true })).toBeVisible();
      await expect(page.getByLabel("行情核心指标")).toHaveCount(0);
      await expect(page.getByLabel("数据准备工作台")).toHaveCount(0);
      expect(apiReads).toEqual([]);
    } finally { await context.close(); }
  });
}

test("行情预设只初始化一次，保持合约池默认模式及单合约提交规则", async ({ page }) => {
  await mocks(page);
  await page.route("**/api/market-data/sync", route => route.fulfill({ json: { provider: "yahoo", mode: "pipeline", ingestion_job_id: 61, status: "queued", interval: "all", requested_via: "api" } }));
  await page.goto("/market-data?symbol=%20spy%20&symbol=1810.HK&interval=%201d%20");
  await expect(page.locator(".ant-segmented-item-selected")).toContainText("按合约池同步");
  await singleMode(page);
  await expect(input(page)).toHaveValue("SPY");
  const submit = async () => {
    const request = page.waitForRequest(request => request.method() === "POST" && new URL(request.url()).pathname === "/api/market-data/sync");
    const button = page.getByRole("button", { name: "同步价格并按配置重算", exact: true });
    await button.click();
    const payload = (await request).postDataJSON();
    await expect(button).not.toHaveClass(/ant-btn-loading/);
    return payload;
  };
  expect(await submit()).toEqual({ provider: "yahoo", mode: "pipeline", interval: "all", symbol: "SPY" });
  await page.evaluate(() => history.pushState(null, "", "/market-data?symbol=QQQ&interval=1m"));
  await expect(input(page)).toHaveValue("SPY");
  await input(page).fill("1810.hk");
  await input(page).press("Escape");
  await page.evaluate(() => history.replaceState(null, "", "/market-data?symbol=SPY&interval=15m"));
  await expect(input(page)).toHaveValue("1810.hk");
  expect(await submit()).toEqual({ provider: "yahoo", mode: "pipeline", interval: "all", symbol: "1810.HK" });
});

test("行情首次空查询后，history 变化不会重新填入用户字段", async ({ page }) => {
  await mocks(page);
  await page.goto("/market-data");
  await singleMode(page);
  await expect(input(page)).toHaveValue("");
  await page.evaluate(() => history.pushState(null, "", "/market-data?symbol=SPY&interval=15m"));
  await expect(input(page)).toHaveValue("");
  await input(page).fill("1810.hk");
  await page.evaluate(() => history.replaceState(null, "", "/market-data?symbol=QQQ&interval=1m"));
  await expect(input(page)).toHaveValue("1810.hk");
});

test("行情摘要迟到时保持等待态，完成后保留 URL 初值", async ({ page }) => {
  await mocks(page);
  let release!: () => void;
  const barrier = new Promise<void>(resolve => { release = resolve; });
  let reads = 0;
  await page.route("**/api/market-data/page-summary", async route => { reads += 1; await barrier; await route.fallback(); });
  try {
    await page.goto("/market-data?symbol=SPY&interval=1d");
    await expect.poll(() => reads).toBe(1);
    await expect(page.getByText("正在读取行情工作台摘要与质量指标。", { exact: true })).toBeVisible();
    await expect(page.getByLabel("行情核心指标")).toHaveCount(0);
    release();
    await singleMode(page);
    await expect(input(page)).toHaveValue("SPY");
  } finally { release(); }
});

test("行情失败及重试切换保留初次查询预设", async ({ page }) => {
  await mocks(page);
  let attempts = 0;
  await page.route("**/api/market-data/page-summary", route => ++attempts <= 2
    ? route.fulfill({ status: 503, json: { detail: "temporary summary failure" } }) : route.fallback());
  await page.goto("/market-data?symbol=SPY&interval=1d");
  await expect.poll(() => attempts).toBe(2);
  await expect(page.getByText("行情研究页暂时不可用", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "重新加载", exact: true }).click();
  await singleMode(page);
  await expect(input(page)).toHaveValue("SPY");
});

test("行情选择行情表行仍更新合约与预览周期", async ({ page }) => {
  await mocks(page);
  await page.goto("/market-data?symbol=1810.HK&interval=15m");
  await expect(page.getByLabel("行情核心指标")).toBeVisible();
  await page.locator(".ant-segmented-item", { hasText: "按市场批量同步" }).click();
  await page.locator(".mr-ticker-row-button").filter({ hasText: "SPY" }).first().click();
  await expect(page.locator(".ant-segmented-item-selected")).toContainText("单合约同步");
  await expect(input(page)).toHaveValue("SPY");
  await expect(page.getByRole("heading", { name: "当前样本（SPY）", exact: true })).toBeVisible();
});
