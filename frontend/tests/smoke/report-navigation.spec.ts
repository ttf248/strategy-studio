import { expect, test } from "@playwright/test";
import { registerWorkbenchMocks } from "./workbench-fixtures";

test("报告列表首次按下到松开之间不插入次要区块，详情跳转不会丢失", async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 1000 });
  await registerWorkbenchMocks(page);
  await page.clock.install({ time: new Date("2026-10-25T00:00:00Z") });
  await page.clock.pauseAt(new Date("2026-10-25T00:00:00.100Z"));
  await page.goto("/reports");
  // 只推进首屏请求的零延迟任务，不触发 1500ms 的自动次要数据加载。
  await page.clock.runFor(100);
  const link = page.getByRole("link", { name: "查看详情", exact: true });
  await expect(link).toBeVisible();
  await expect(page.locator(".rp-batch-strip")).toHaveCount(0);
  await link.evaluate(element => element.scrollIntoView({ block: "center" }));
  const before = (await link.boundingBox())!;
  await page.mouse.move(before.x + before.width / 2, before.y + before.height / 2);
  await page.mouse.down();
  await page.clock.runFor(100);
  // 在手势完成前校验真实布局，不能通过重试 click 掩盖一次点击丢失。
  await expect(page.locator(".rp-batch-strip")).toHaveCount(0);
  const held = (await link.boundingBox())!;
  expect(held.y).toBe(before.y);
  await page.mouse.up();
  await page.clock.resume();
  await expect(page).toHaveURL(/\/reports\/7$/);
  await expect(page.getByRole("region", { name: "报告详情正文", exact: true })).toBeVisible();
});

test("报告列表的详情链接保留键盘 Enter 激活", async ({ page }) => {
  await registerWorkbenchMocks(page);
  await page.goto("/reports");
  const link = page.getByRole("link", { name: "查看详情", exact: true });
  await expect(link).toBeVisible();
  await link.focus();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/reports\/7$/);
  await expect(page.getByRole("region", { name: "报告详情正文", exact: true })).toBeVisible();
});
