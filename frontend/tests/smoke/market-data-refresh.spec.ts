import { expect, test } from "@playwright/test";
import { registerWorkbenchMocks } from "./workbench-fixtures";
import { controlVisibility, countMarketRefreshRequests, marketRefreshSnapshot, readyMarketRefreshPage, setVisibility } from "./market-refresh-fixtures";

test("活动同步在隐藏时停止批量轮询，恢复可见后立即补齐五类数据", async ({ page }) => {
  await controlVisibility(page);
  await registerWorkbenchMocks(page, () => marketRefreshSnapshot());
  const requests = countMarketRefreshRequests(page);
  await readyMarketRefreshPage(page);
  await setVisibility(page, "hidden");
  await page.waitForTimeout(700);
  requests.reset();
  await page.waitForTimeout(4500);
  expect(Object.values(requests.counts)).toEqual([0, 0, 0, 0, 0]);
  await setVisibility(page, "visible");
  await expect.poll(() => Object.values(requests.counts).every(count => count >= 1), { timeout: 1500 }).toBeTruthy();
});

test("配置刷新不再为开始和结束各重复读取码表状态", async ({ page }) => {
  await controlVisibility(page);
  await registerWorkbenchMocks(page, () => marketRefreshSnapshot());
  const requests = countMarketRefreshRequests(page);
  await readyMarketRefreshPage(page);
  requests.reset();
  await expect.poll(() => requests.counts.options, { timeout: 8000 }).toBeGreaterThanOrEqual(2);
  await page.waitForTimeout(500);
  expect(requests.counts.freshness).toBeGreaterThanOrEqual(1);
  expect(requests.counts.freshness).toBeLessThanOrEqual(requests.counts.options + 1);
});

test("持续切换同步方式不会推迟活动任务的数据刷新", async ({ page }) => {
  await controlVisibility(page);
  await registerWorkbenchMocks(page, () => marketRefreshSnapshot());
  const requests = countMarketRefreshRequests(page);
  await readyMarketRefreshPage(page);
  requests.reset();
  for (let index = 0; index < 12; index++) {
    await page.locator(".ant-segmented-item", { hasText: index % 2 === 0 ? "单合约同步" : "按合约池同步" }).click();
    await page.waitForTimeout(350);
  }
  expect(requests.counts.coverages).toBeGreaterThanOrEqual(1);
  expect(requests.counts.tickers).toBeGreaterThanOrEqual(1);
});

test("活动任务结束后补齐覆盖与汇总，随后停止轮询", async ({ page }) => {
  let completed = false;
  await controlVisibility(page);
  await registerWorkbenchMocks(page, () => marketRefreshSnapshot(completed));
  const requests = countMarketRefreshRequests(page);
  await readyMarketRefreshPage(page);
  completed = true;
  await expect(page.locator(".mr-sidebar-job-row.is-completed")).toContainText("#600");
  await expect(page.getByLabel("行情核心指标")).toContainText("1,234,567");
  await expect(page.getByLabel("合约池成员预览")).toContainText("9,999");
  await page.waitForTimeout(1000);
  requests.reset();
  await page.waitForTimeout(4500);
  expect(Object.values(requests.counts)).toEqual([0, 0, 0, 0, 0]);
});

test("慢码表请求不重叠，也不阻塞摘要与覆盖进度", async ({ page }) => {
  await controlVisibility(page);
  await registerWorkbenchMocks(page, () => marketRefreshSnapshot());
  const requests = countMarketRefreshRequests(page);
  await readyMarketRefreshPage(page);
  let slow = 0;
  let release: () => void = () => {};
  const gate = new Promise<void>(resolve => { release = resolve; });
  await page.route("**/api/market-data/market-universe/freshness?market=all", async route => {
    slow += 1;
    await gate;
    await route.fallback();
  });
  requests.reset();
  try {
    await expect.poll(() => slow).toBeGreaterThanOrEqual(1);
    await page.waitForTimeout(4500);
    expect(slow).toBe(1);
    expect(requests.counts.summary).toBeGreaterThanOrEqual(2);
    expect(requests.counts.coverages).toBeGreaterThanOrEqual(2);
  } finally { release(); }
});


test("首次隐藏加载的活动同步也能在可见后恢复", async ({ page }) => {
  await controlVisibility(page, "hidden");
  await registerWorkbenchMocks(page, () => marketRefreshSnapshot());
  const requests = countMarketRefreshRequests(page);
  await readyMarketRefreshPage(page);
  requests.reset();
  await page.waitForTimeout(4500);
  expect(Object.values(requests.counts)).toEqual([0, 0, 0, 0, 0]);
  await setVisibility(page, "visible");
  await expect.poll(() => Object.values(requests.counts).every(count => count >= 1), { timeout: 1500 }).toBeTruthy();
});

test("离开页面会取消在途码表读取并停止活动刷新", async ({ page }) => {
  await controlVisibility(page);
  await registerWorkbenchMocks(page, () => marketRefreshSnapshot());
  const requests = countMarketRefreshRequests(page);
  await readyMarketRefreshPage(page);
  let started = 0;
  let aborted = 0;
  let release: () => void = () => {};
  const gate = new Promise<void>(resolve => { release = resolve; });
  page.on("requestfailed", request => {
    if (new URL(request.url()).pathname === "/api/market-data/market-universe/freshness") aborted += 1;
  });
  await page.route("**/api/market-data/market-universe/freshness?market=all", async route => {
    started += 1;
    await gate;
    await route.fallback();
  });
  try {
    await expect.poll(() => started).toBeGreaterThanOrEqual(1);
    await page.getByRole("navigation", { name: "主导航" }).getByRole("link", { name: /策略模板$/ }).click();
    await expect(page.getByRole("region", { name: "模板研究正文", exact: true })).toBeVisible();
    await expect.poll(() => aborted).toBeGreaterThanOrEqual(1);
    const counts = { ...requests.counts };
    await page.waitForTimeout(2500);
    expect(requests.counts).toEqual(counts);
  } finally { release(); }
});

test("终态的汇总和覆盖补刷不等待慢码表，码表完成后再补读一次", async ({ page }) => {
  await controlVisibility(page);
  let completed = false;
  await registerWorkbenchMocks(page, () => marketRefreshSnapshot(completed));
  await readyMarketRefreshPage(page);
  let started = 0;
  let release: () => void = () => {};
  const gate = new Promise<void>(resolve => { release = resolve; });
  await page.route("**/api/market-data/market-universe/freshness?market=all", async route => {
    started += 1;
    await gate;
    await route.fallback();
  });
  try {
    await expect.poll(() => started).toBeGreaterThanOrEqual(1);
    completed = true;
    await expect(page.locator(".mr-sidebar-job-row.is-completed")).toContainText("#600", { timeout: 5000 });
    await expect(page.getByLabel("行情核心指标")).toContainText("1,234,567");
    await expect(page.getByLabel("合约池成员预览")).toContainText("9,999");
    expect(started).toBe(1);
    release();
    await expect.poll(() => started).toBe(2);
    await page.waitForTimeout(1000);
    expect(started).toBe(2);
  } finally { release(); }
});

test("合约池保存后的慢配置回调不会在离页后发起码表读取", async ({ page }) => {
  await controlVisibility(page);
  await registerWorkbenchMocks(page, () => marketRefreshSnapshot(true));
  const requests = countMarketRefreshRequests(page);
  await readyMarketRefreshPage(page);
  let started = 0;
  let release: () => void = () => {};
  const gate = new Promise<void>(resolve => { release = resolve; });
  await page.route("**/api/market-data/sync-options", async route => {
    started += 1;
    await gate;
    await route.fallback();
  });
  try {
    await page.getByRole("button", { name: /管理合约池/ }).first().click();
    const drawer = page.getByRole("dialog", { name: "合约池管理", exact: true });
    await drawer.getByRole("button", { name: /保存合约池/ }).click();
    await expect.poll(() => started).toBe(1);
    await page.waitForTimeout(200);
    const beforeLeave = requests.counts.freshness;
    await drawer.locator(".ant-drawer-close").click();
    await expect(drawer).toBeHidden();
    await page.getByRole("navigation", { name: "主导航" }).getByRole("link", { name: /策略模板$/ }).click();
    await expect(page.getByRole("region", { name: "模板研究正文", exact: true })).toBeVisible();
    await page.waitForTimeout(1000);
    expect(requests.counts.freshness).toBe(beforeLeave);
  } finally { release(); }
});
