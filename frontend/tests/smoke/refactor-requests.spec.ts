import { expect, test } from "@playwright/test";
import { mockReportDetail, mockWorkbenchSnapshot, registerWorkbenchMocks } from "./workbench-fixtures";

test.use({ actionTimeout: 10_000 });

test.beforeEach(async ({ page }) => {
  await page.route("**/api/**", route => route.fulfill({ status: 503, json: { detail: "未模拟的业务请求" } }));
  await registerWorkbenchMocks(page);
});

test("报告 K 线使用正确周期和日期范围，加载后目录仍可定位", async ({ page }) => {
  const detail = mockReportDetail();
  await page.goto("/reports/7");
  const barsRequest = page.waitForRequest(request => new URL(request.url()).pathname === "/api/market-data/bars");
  await page.getByRole("button", { name: "加载 K 线图", exact: true }).click();
  const url = new URL((await barsRequest).url());
  expect(Object.fromEntries(url.searchParams)).toEqual({ symbol: detail.symbol, interval: detail.interval,
    start: detail.dataset_start, end: detail.dataset_end, limit: "12000" });
  await expect(page.locator("#report-kline-section canvas:visible").first()).toBeVisible();
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.locator('a[href="#report-kline-section"]').click();
  await expect.poll(() => page.locator("#report-kline-section").evaluate(element => element.getBoundingClientRect().top)).toBeLessThan(150);
});

test("报告首次窗口深链接、选择和浏览器历史使用同一窗口状态", async ({ page }) => {
  const detail = mockReportDetail();
  const windows = ["窗口一", "窗口二"].map((window_label, index) => ({
    report_id: index + 7, window_label, window_regime: "震荡", start_date: "2026-01-01", end_date: "2026-02-01",
    net_return_pct: 8.2, buy_hold_return_pct: 6.7, excess_return_pct: 1.5, annual_return_pct: 10, win_rate_pct: 66.7,
  }));
  await page.route("**/api/reports/7", route => route.fulfill({ json: { ...detail, windows } }));
  await page.goto(`/reports/7?window=${encodeURIComponent("窗口二")}`);
  const table = page.getByTestId("report-window-table");
  await expect(table.locator('[data-window-id="窗口二"]')).toHaveAttribute("aria-pressed", "true");
  await page.getByRole("button", { name: "加载 K 线图", exact: true }).click();
  await expect(page.locator("#report-kline-section canvas:visible").first()).toBeVisible();
  await table.locator('[data-window-id="窗口一"]').click();
  await expect(table.locator('[data-window-id="窗口一"]')).toHaveAttribute("aria-pressed", "true");
  expect(new URL(page.url()).searchParams.get("window")).toBe("窗口一");
  await page.evaluate(() => history.pushState(null, "", `?window=${encodeURIComponent("窗口二")}`));
  await expect(table.locator('[data-window-id="窗口二"]')).toHaveAttribute("aria-pressed", "true");
  await page.goBack();
  await expect(table.locator('[data-window-id="窗口一"]')).toHaveAttribute("aria-pressed", "true");
});

test("报告连续刷新时较旧响应不能覆盖最新列表", async ({ page }) => {
  const snapshot = mockWorkbenchSnapshot();
  await page.goto("/reports");
  await expect(page.getByRole("link", { name: "查看详情", exact: true })).toBeVisible();
  let count = 0;
  let releaseOld!: () => void;
  const oldReleased = new Promise<void>(resolve => { releaseOld = resolve; });
  await page.route("**/api/reports?limit=200", async route => {
    count += 1;
    const requestNumber = count;
    if (requestNumber === 1) await Promise.race([oldReleased, new Promise(resolve => setTimeout(resolve, 2000))]);
    await route.fulfill({ json: [{ ...snapshot.reports[0], report_name: requestNumber === 1 ? "过期报告" : "最新报告" }] });
  });
  const refresh = page.getByRole("button").filter({ hasText: "刷新" });
  try {
    await refresh.click();
    await expect.poll(() => count).toBe(1);
    await refresh.click();
    await expect(page.locator("main")).toContainText("最新报告");
  } finally { releaseOld(); }
  await page.waitForTimeout(150);
  await expect(page.locator("main")).not.toContainText("过期报告");
  await expect(page.locator("main")).toContainText("最新报告");
});

test("浏览器禁止存储时报告列表和收藏仍可使用", async ({ page }) => {
  await page.addInitScript(() => {
    Storage.prototype.setItem = () => { throw new DOMException("blocked", "SecurityError"); };
    Storage.prototype.removeItem = () => { throw new DOMException("blocked", "SecurityError"); };
  });
  const errors: string[] = [];
  page.on("pageerror", error => errors.push(error.message));
  await page.goto("/reports");
  await expect(page.getByRole("link", { name: "查看详情", exact: true })).toBeVisible();
  await expect.poll(() => page.locator(".rp-batch-strip").count()).toBe(1);
  expect(errors).toEqual([]);
});

test("备注读取晚于用户输入时保留草稿", async ({ page }) => {
  let read = false;
  await page.route("**/api/reports/7/note", async route => {
    read = true;
    await new Promise(resolve => setTimeout(resolve, 300));
    await route.fulfill({ json: { report_id: 7, body: "旧备注", updated_at: "2026-01-01" } });
  });
  await page.goto("/reports/7");
  const note = page.getByRole("textbox", { name: "报告备注输入框", exact: true });
  await note.focus();
  await expect.poll(() => read).toBe(true);
  await note.fill("正在编辑的新草稿");
  await page.waitForTimeout(350);
  await expect(note).toHaveValue("正在编辑的新草稿");
});
