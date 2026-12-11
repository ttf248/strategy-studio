import { expect, test, type Page } from "@playwright/test";
import { mockWorkbenchSnapshot, registerWorkbenchMocks } from "./workbench-fixtures";

const primaryRoutePaths = ["/", "/signals", "/dca-pools", "/market-data", "/backtests", "/reports", "/templates", "/platform"];
const primaryRoutes = new Set(primaryRoutePaths);
const contextualRequests = (requests: string[]) => requests.filter(path => !primaryRoutes.has(path));

function recordPrefetch(page: Page) {
  const paths: string[] = [];
  page.on("request", request => {
    if (request.headers()["next-router-prefetch"] === "1") paths.push(new URL(request.url()).pathname);
  });
  return paths;
}

async function openHome(page: Page) {
  await page.goto("/");
  await expect(page.getByRole("region", { name: "研究动态", exact: true })).toBeVisible();
  await page.waitForTimeout(1800);
}

for (const width of [390, 1600]) {
  for (const route of ["/", "/signals", "/reports", "/backtests"]) {
    test(`${route} ${width}px 空闲时只预取主导航，不预取内容链接`, async ({ page }) => {
      await page.setViewportSize({ width, height: 1000 });
      await registerWorkbenchMocks(page);
      const requests = recordPrefetch(page);
      await page.goto(route);
      await expect(page.locator("main")).toBeVisible();
      await page.waitForTimeout(5000);
      expect(contextualRequests(requests)).toEqual([]);
      const links = await page.getByRole("navigation", { name: "主导航" }).getByRole("link").evaluateAll(elements => elements.map(element => [element.textContent, element.getAttribute("href")]));
      expect(links).toHaveLength(primaryRoutePaths.length);
      expect(links.map(link => link[1])).toEqual(primaryRoutePaths);
    });
  }
}

test("悬停只预取目标，重复进入复用缓存并保留客户端导航", async ({ page }) => {
  await registerWorkbenchMocks(page);
  const requests = recordPrefetch(page);
  await openHome(page);
  expect(contextualRequests(requests)).toEqual([]);
  const link = page.getByRole("region", { name: "最近报告" }).getByRole("link");
  await link.hover();
  await expect.poll(() => requests.includes("/reports/7")).toBeTruthy();
  await page.waitForTimeout(500);
  expect([...new Set(contextualRequests(requests))]).toEqual(["/reports/7"]);
  const count = contextualRequests(requests).length;
  await page.mouse.move(0, 0);
  await link.hover();
  await page.waitForTimeout(500);
  expect(contextualRequests(requests).length).toBe(count);
  await link.click();
  await expect(page).toHaveURL(/\/reports\/7$/);
  await expect(page.getByRole("region", { name: "报告详情正文", exact: true })).toBeVisible();
});

test("键盘焦点预取对应目标，Enter 保留导航", async ({ page }) => {
  await registerWorkbenchMocks(page);
  const requests = recordPrefetch(page);
  await openHome(page);
  expect(contextualRequests(requests)).toEqual([]);
  const link = page.getByRole("region", { name: "最近报告" }).getByRole("link");
  await link.focus();
  await expect.poll(() => requests.includes("/reports/7")).toBeTruthy();
  expect([...new Set(contextualRequests(requests))]).toEqual(["/reports/7"]);
  await link.press("Enter");
  await expect(page).toHaveURL(/\/reports\/7$/);
  await expect(page.getByRole("region", { name: "报告详情正文", exact: true })).toBeVisible();
});

test("链接目标更新不继承旧目标的预取状态且保留原生节点", async ({ page }) => {
  let reportId = 7;
  await registerWorkbenchMocks(page, () => {
    const snapshot = mockWorkbenchSnapshot();
    snapshot.reports = snapshot.reports.map(report => ({ ...report, id: reportId }));
    return snapshot;
  });
  const requests = recordPrefetch(page);
  await openHome(page);
  expect(contextualRequests(requests)).toEqual([]);
  const link = page.getByRole("region", { name: "最近报告" }).getByRole("link");
  await expect(link).toHaveAttribute("href", "/reports/7");
  const original = await link.elementHandle();
  if (!original) throw new Error("缺少焦点报告链接");
  await link.hover();
  await expect.poll(() => requests.includes("/reports/7")).toBeTruthy();
  reportId = 8;
  await page.getByRole("button", { name: "刷新工作台快照", exact: true }).click();
  await expect(link).toHaveAttribute("href", "/reports/8");
  expect(await link.evaluate((element, previous) => element === previous, original)).toBeTruthy();
  await page.mouse.move(0, 0);
  await link.scrollIntoViewIfNeeded();
  await page.waitForTimeout(800);
  expect(requests).not.toContain("/reports/8");
  await link.hover();
  await expect.poll(() => requests.includes("/reports/8")).toBeTruthy();
});

test("活动导航的提示和焦点引用仍可使用", async ({ page }) => {
  await registerWorkbenchMocks(page);
  await page.goto("/signals");
  const link = page.getByRole("navigation", { name: "主导航" }).getByRole("link", { name: /信号预览$/ });
  await link.hover();
  await expect(page.getByRole("tooltip")).toContainText("信号收益口径");
  await link.focus();
  await expect(link).toBeFocused();
});

test("预取失败仍可通过一次点击打开目标页面", async ({ page }) => {
  await registerWorkbenchMocks(page);
  let failures = 0;
  await page.route("**/reports/7?**", async route => {
    if (route.request().headers()["next-router-prefetch"] === "1") {
      failures += 1;
      await route.fulfill({ status: 503, contentType: "text/plain", body: "prefetch unavailable" });
    } else await route.fallback();
  });
  await openHome(page);
  const link = page.getByRole("region", { name: "最近报告" }).getByRole("link");
  await link.hover();
  await expect.poll(() => failures).toBeGreaterThan(0);
  expect(new URL(page.url()).pathname).toBe("/");
  await link.click();
  await expect(page).toHaveURL(/\/reports\/7$/);
  await expect(page.getByRole("region", { name: "报告详情正文", exact: true })).toBeVisible();
});

test("修饰键点击保留原页面并在新标签打开真实链接", async ({ context, page }) => {
  await registerWorkbenchMocks(context);
  await openHome(page);
  const popupPromise = context.waitForEvent("page");
  await page.getByRole("region", { name: "最近报告" }).getByRole("link").click({ modifiers: ["ControlOrMeta"] });
  const popup = await popupPromise;
  await expect(popup).toHaveURL(/\/reports\/7$/);
  await expect(popup.getByRole("region", { name: "报告详情正文", exact: true })).toBeVisible();
  expect(new URL(page.url()).pathname).toBe("/");
});

test.describe("触摸导航", () => {
  test.use({ hasTouch: true, isMobile: true, viewport: { width: 390, height: 1000 } });
  test("无悬停时一次轻触即可导航", async ({ page }) => {
    await registerWorkbenchMocks(page);
    const requests = recordPrefetch(page);
    await openHome(page);
    expect(contextualRequests(requests)).toEqual([]);
    await page.getByRole("region", { name: "最近报告" }).getByRole("link").tap();
    await expect(page).toHaveURL(/\/reports\/7$/);
    await expect(page.getByRole("region", { name: "报告详情正文", exact: true })).toBeVisible();
  });
});
