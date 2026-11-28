import { expect, test, type Page } from "@playwright/test";
import fixture from "../fixtures/template-context.json";
import { mockWorkbenchSnapshot, registerWorkbenchMocks } from "./workbench-fixtures";

async function setup(page: Page, options: { fail?: boolean; hold?: boolean } = {}) {
  await registerWorkbenchMocks(page, () => mockWorkbenchSnapshot({ templates: [fixture.template] }));
  let contextRequests = 0;
  let fullRequests = 0;
  let release!: () => void;
  const gate = new Promise<void>(resolve => { release = resolve; });
  await page.route("**/api/templates/report-context", async route => {
    contextRequests += 1;
    if (options.hold) await gate;
    await route.fulfill(options.fail ? { status: 500, json: { detail: "上下文读取失败" } } : { json: fixture.reports });
  });
  await page.route("**/api/reports?**", async route => { fullRequests += 1; await route.fallback(); });
  await page.goto("/templates");
  await expect(page.getByRole("region", { name: "模板研究正文", exact: true })).toBeVisible();
  return { counts: () => ({ contextRequests, fullRequests }), release };
}

test("模板关联沿用次数、近期四份、候选六个与删除预览口径", async ({ page }) => {
  const mocks = await setup(page);
  await expect(page.locator(".ts-library-card-meta")).toContainText("8 份报告");
  await expect(page.locator(".ts-report-row strong")).toHaveText(["报告 #8", "报告 7", "报告 6", "报告 5"]);
  await expect(page.locator(".ts-report-row > .tag-pill")).toHaveText(["0.00%", "7.25%", "0.00%", "-12.50%"]);
  await expect(page.locator(".ts-report-row > .tag-pill").first()).toHaveClass(/value-up/);
  await expect(page.locator(".ts-report-row > .tag-pill").last()).toHaveClass(/value-down/);
  await expect(page.locator(".ts-symbol-card .ts-tag-row .tag-pill")).toHaveText(["S08.HK", "S07.HK", "S06.HK", "S05.HK", "S04.HK", "S03.HK"]);
  await expect(page.getByRole("link", { name: "查看全部使用记录 →" })).toHaveAttribute("href", "/reports?strategy=grid&interval=15m");
  await page.locator(".ts-library-card").hover();
  await page.getByRole("button", { name: "删除模板", exact: true }).click();
  const preview = page.locator(".ant-popconfirm");
  await expect(preview).toContainText("#8 S08.HK、#7 报告 7、#6 报告 6、#5 报告 5、#4 报告 4 等 8 份");
  await preview.getByRole("button", { name: /^取\s*消$/ }).click();
  expect(mocks.counts()).toEqual({ contextRequests: 1, fullRequests: 0 });
});

test("上下文失败保留模板工作台，不回退读取完整报告", async ({ page }) => {
  const mocks = await setup(page, { fail: true });
  await expect(page.getByText("模板实验报告读取异常", { exact: true })).toBeVisible();
  await expect(page.getByText("模板使用报告读取失败：上下文读取失败", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: /新模板/ }).click();
  await expect(page.getByLabel("模板编辑舞台")).toBeVisible();
  expect(mocks.counts()).toEqual({ contextRequests: 1, fullRequests: 0 });
});

test("迟到的上下文不会覆盖编辑草稿或重复请求", async ({ page }) => {
  const mocks = await setup(page, { hold: true });
  await page.getByRole("button", { name: /新模板/ }).click();
  await page.getByLabel("模板名称", { exact: true }).fill("保留输入草稿");
  mocks.release();
  await expect(page.locator(".page-hero")).toContainText("高频 1 份");
  await expect(page.getByLabel("模板名称", { exact: true })).toHaveValue("保留输入草稿");
  await expect.poll(mocks.counts).toEqual({ contextRequests: 1, fullRequests: 0 });
});
