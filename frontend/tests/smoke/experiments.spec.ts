import { expect, test } from "@playwright/test";
import { registerWorkbenchMocks } from "./workbench-fixtures";

test("新建实验批次抽屉可以打开且不触发 useForm 警告", async ({ page }) => {
  // experiments-view 的「新建实验批次」Drawer 使用 forceRender +
  // destroyOnHidden；openCreateDrawer 必须在 setCreateOpen(true) 之后
  // 才执行 setFieldsValue，否则 rc-form 的 warningUnhooked 会在
  // 异步检查窗口输出 useForm 警告。本用例负责拦截回归。
  await registerWorkbenchMocks(page);
  await page.route("**/api/experiments?limit=50", async (route) => {
    await route.fulfill({ json: [] });
  });

  const consoleMessages: string[] = [];
  page.on("console", (message) => {
    if (message.type() === "warning" || message.type() === "error") {
      consoleMessages.push(`${message.type()}: ${message.text()}`);
    }
  });

  await page.goto("/experiments");
  await expect(page.getByRole("heading", { name: "实验批次" })).toBeVisible();
  // experiments-view 的 Drawer 使用 forceRender + destroyOnHidden，
  // 在 Next.js 16 + Turbopack 下会触发一次 hydration 警告并要求 React
  // 重新生成子树；点击按钮必须等 React 完成 hydration 才会真正打开抽屉。
  await page.waitForLoadState("networkidle");

  await page.getByRole("button", { name: "新建实验批次" }).click();
  // 实验批次表单的「实验名称」输入框只在 Drawer 打开后挂载，等待它可见
  // 即可同时验证抽屉已打开 + Form 已挂载，且无需担心 antd 标题/按钮
  // 同名导致的 selector strict mode 冲突。
  await expect(page.getByLabel("实验名称")).toBeVisible();

  const useFormWarnings = consoleMessages.filter((line) => line.includes("useForm"));
  expect(useFormWarnings, useFormWarnings.join("\n")).toEqual([]);
});
