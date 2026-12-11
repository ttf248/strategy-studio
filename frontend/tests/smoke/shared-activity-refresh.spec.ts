import { expect, test } from "@playwright/test";
import { controlVisibility, setVisibility } from "./market-refresh-fixtures";
import { SHARED_REFRESH_ROUTES, countSharedRequests, monitorSharedTimers, readySharedPage, registerSharedRefreshMocks, sharedTimers, sharedRefreshSnapshot } from "./shared-refresh-fixtures";

for (const route of SHARED_REFRESH_ROUTES) {
  test(`${route.path} 首次隐藏加载后恢复可见立即读取`, async ({ page }) => {
    await controlVisibility(page, "hidden");
    await registerSharedRefreshMocks(page);
    const counts = countSharedRequests(page, route.endpoints);
    await readySharedPage(page, route, counts);
    const before = { ...counts };
    await setVisibility(page, "visible");
    await expect.poll(() => route.endpoints.every(endpoint => counts[endpoint] > before[endpoint]), { timeout: 1500 }).toBeTruthy();
  });

  test(`${route.path} 隐藏时撤销周期，恢复后只保留各自调度`, async ({ page }) => {
    await controlVisibility(page);
    await monitorSharedTimers(page);
    await registerSharedRefreshMocks(page);
    const counts = countSharedRequests(page, route.endpoints);
    await readySharedPage(page, route, counts);
    await expect.poll(async () => (await sharedTimers(page)).active.length).toBeGreaterThan(0);
    await setVisibility(page, "hidden");
    await page.waitForTimeout(300);
    expect((await sharedTimers(page)).active).toEqual([]);
    const before = { ...counts };
    await page.waitForTimeout(1200);
    expect(counts).toEqual(before);
    await setVisibility(page, "visible");
    await expect.poll(() => route.endpoints.every(endpoint => counts[endpoint] > before[endpoint]), { timeout: 1500 }).toBeTruthy();
  });

  test(`${route.path} 空闲恢复保持安静且不补发聚合读取`, async ({ page }) => {
    await controlVisibility(page);
    await registerSharedRefreshMocks(page, () => false);
    const counts = countSharedRequests(page, route.endpoints);
    await readySharedPage(page, route, counts);
    const before = { ...counts };
    await setVisibility(page, "hidden"); await setVisibility(page, "visible");
    await page.waitForTimeout(1500);
    expect(counts).toEqual(before);
  });
}

test("回测完成仍补齐任务和摘要，随后停止读取", async ({ page }) => {
  let active = true;
  await controlVisibility(page);
  await registerSharedRefreshMocks(page, () => active);
  const route = SHARED_REFRESH_ROUTES[2];
  const counts = countSharedRequests(page, route.endpoints);
  await readySharedPage(page, route, counts);
  active = false;
  await expect(page.getByRole("region", { name: "运行记录", exact: true }).locator(".bt-job-card.is-succeeded")).toContainText("#901");
  await page.waitForTimeout(1000);
  const before = { ...counts };
  await page.waitForTimeout(4000);
  expect(counts).toEqual(before);
});

test("回测仍运行时持续更新全局摘要，不把列表条数当作活跃总数", async ({ page }) => {
  await controlVisibility(page);
  await registerSharedRefreshMocks(page);
  const route = SHARED_REFRESH_ROUTES[2];
  const counts = countSharedRequests(page, route.endpoints);
  await readySharedPage(page, route, counts);
  await page.route("**/api/backtests/summary", route => route.fulfill({ json: { ...sharedRefreshSnapshot().backtest_summary, active_count: 7 } }));
  await expect(page.locator(".page-hero-pill").filter({ hasText: "活跃" }).locator("strong")).toHaveText("7", { timeout: 7500 });
});
