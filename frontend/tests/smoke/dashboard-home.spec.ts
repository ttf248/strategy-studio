import { expect, test, type Page } from "@playwright/test";
import { FULL_CAPABILITIES } from "../../src/lib/runtime-capabilities";
import { sharedRefreshSnapshot } from "./shared-refresh-fixtures";
import { registerWorkbenchMocks } from "./workbench-fixtures";

const entryNames = ["行情研究", "信号研究", "定投研究", "回测与复盘"];
const entryHrefs = ["/market-data/kline", "/market-data", "/signals", "/dca-pools", "/backtests", "/reports"];

async function registerHomeMocks(page: Page) {
  await registerWorkbenchMocks(page, () => sharedRefreshSnapshot());
  await page.route("**/api/runtime/capabilities", (route) => route.fulfill({ json: FULL_CAPABILITIES }));
}

for (const path of ["/", "/dashboard"]) {
  test(`${path} 提供四个研究入口与紧凑的研究动态`, async ({ page }) => {
    await registerHomeMocks(page);
    await page.goto(path);
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("策略研究工作台");
    const entries = page.getByRole("region", { name: "研究入口" });
    await expect(entries.getByRole("heading")).toHaveText(entryNames);
    await expect.poll(() => entries.getByRole("link").evaluateAll(
      (links) => links.map((link) => link.getAttribute("href")),
    )).toEqual(entryHrefs);
    const activity = page.getByRole("region", { name: "研究动态" });
    await expect(activity.getByRole("link", { name: "回测 #901" })).toBeVisible();
    await expect(activity.getByRole("link", { name: "grid-report" })).toHaveAttribute("href", "/reports/7");
    await expect(activity.getByText("最近同步结束于")).toBeVisible();
  });
}

test("近期信号只在展开后请求，可再次收起", async ({ page }) => {
  await registerHomeMocks(page);
  const requests: string[] = [];
  page.on("request", (request) => {
    const path = new URL(request.url()).pathname;
    if (path === "/api/signals/recent-buys") requests.push(path);
  });
  await page.goto("/");
  const disclosure = page.getByRole("region", { name: "近期信号" });
  await expect(disclosure.getByRole("button", { name: "展开近期信号" })).toHaveAttribute("aria-expanded", "false");
  await expect(page.getByRole("link", { name: "grid-report" })).toBeVisible();
  await page.waitForTimeout(1400); // 超过旧首页预览的延迟请求时间，捕获意外的首屏请求。
  expect(requests).toHaveLength(0);
  await disclosure.getByRole("button", { name: "展开近期信号" }).click();
  await expect(disclosure.getByRole("table")).toBeVisible();
  await expect(disclosure.getByRole("link", { name: /查看 SPY/ })).toBeVisible();
  expect(requests).toHaveLength(1);
  await disclosure.getByRole("button", { name: "收起近期信号" }).click();
  await expect(disclosure.getByRole("table")).toHaveCount(0);
});

test("快照加载和失败时仍可进入研究页面与打开信号回测", async ({ page }) => {
  await registerHomeMocks(page);
  let finishSnapshot!: () => void;
  const holdSnapshot = new Promise<void>((resolve) => { finishSnapshot = resolve; });
  await page.route("**/api/workbench/snapshot?**", async (route) => {
    await holdSnapshot;
    await route.fulfill({ status: 500, json: { detail: "工作台快照读取失败" } });
  });
  await page.goto("/dashboard");
  const entries = page.getByRole("region", { name: "研究入口" });
  const activity = page.getByRole("region", { name: "研究动态" });
  await expect(entries.getByRole("link")).toHaveCount(6);
  await expect(activity.getByRole("status")).toContainText("正在读取研究动态");
  finishSnapshot();
  await expect(activity.getByRole("alert")).toContainText("工作台快照读取失败");
  await expect(entries.getByRole("link")).toHaveCount(6);
  const quickBacktest = entries.getByRole("button", { name: "快速发起信号回测" });
  await quickBacktest.click();
  const panel = page.getByRole("region", { name: "快速发起信号回测" });
  await expect(panel.getByLabel("标的代码")).toBeVisible();
  await expect(panel.getByText("当前信号")).toBeVisible();
  await panel.getByRole("button", { name: /^收\s*起$/ }).click();
  await expect(quickBacktest).toBeFocused();
  await entries.getByRole("link", { name: "回测实验" }).click();
  await expect(page).toHaveURL(/\/backtests$/);
});

test("研究入口在桌面、平板和手机上分别为四列、两列和一列", async ({ page }, testInfo) => {
  await registerHomeMocks(page);
  await page.goto("/");
  const entries = page.getByRole("region", { name: "研究入口" });
  for (const [width, columns] of [[1440, 4], [800, 2], [390, 1]]) {
    await page.setViewportSize({ width, height: 900 });
    await expect.poll(() => entries.evaluate(
      (element) => getComputedStyle(element).gridTemplateColumns.split(" ").length,
    )).toBe(columns);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    if (width !== 800) await page.screenshot({ path: testInfo.outputPath(`workbench-${width}.png`), fullPage: true });
  }
  await page.getByRole("button", { name: "展开近期信号" }).click();
  await expect(page.getByRole("table", { name: "最近信号合约级回测收益" })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
});
