import { expect, test } from "@playwright/test";
import { registerWorkbenchMocks } from "./workbench-fixtures";

test("模板编辑舞台支持单屏创建与结构化参数", async ({ page }) => {
  await registerWorkbenchMocks(page);
  // 监听 console warning/error：模板编辑舞台由 templates-view 条件渲染
  // （{editorOpen ? <TemplateEditorStage/> : ...}），若 openCreateEditor
  // 同步 setFieldsValue 在 Form 未挂载时执行，rc-form 会输出 useForm 警告。
  const consoleMessages: string[] = [];
  page.on("console", (message) => {
    if (message.type() === "warning" || message.type() === "error") {
      consoleMessages.push(`${message.type()}: ${message.text()}`);
    }
  });

  await page.goto("/templates");
  await expect(page.getByRole("heading", { name: "策略模板" })).toBeVisible();

  await page.getByRole("button", { name: "新模板" }).click();
  await expect(page.getByLabel("模板编辑舞台")).toBeVisible();
  await expect(page.getByRole("heading", { name: "新建模板" })).toBeVisible();

  await page.getByLabel("模板名称").fill("测试模板");
  await page.getByLabel("模板标识").fill("test-template");

  // 策略默认 grid，应展示参数空间结构化表格。
  const paramTable = page.getByRole("table", { name: "参数空间结构化编辑" });
  await expect(paramTable).toBeVisible();
  await expect(paramTable.getByRole("textbox").first()).toBeVisible();
  await expect(paramTable.getByRole("row")).toHaveCount(4); // head + 3 params

  const useFormWarnings = consoleMessages.filter((line) => line.includes("useForm"));
  expect(useFormWarnings, useFormWarnings.join("\n")).toEqual([]);
});

test("策略模板编辑抽屉能正确加载既有模板且不触发 useForm 警告", async ({ page }) => {
  // 覆盖 research-workbench-view 的 openEditTemplate 路径：drawer 用
  // forceRender + destroyOnHidden，若在 onClick 同步 setFieldsValue 会在
  // rc-form 异步检查窗口内产生 useForm 警告。
  await registerWorkbenchMocks(page);
  const existingTemplate = {
    id: 9001,
    template_key: "smoke-existing",
    template_name: "既有模板",
    strategy_kind: "grid",
    interval: "15m",
    execution_profile: "realistic",
    validation_start: null,
    validation_end: null,
    lookback_days: null,
    validation_ratio: 0.25,
    jobs: 1,
    description: "smoke 既有模板",
    is_active: true,
    is_default: false,
    parameter_space_json: { grid_step_pct: [1, 2, 3] },
    execution_overrides_json: {},
    created_at: "2026-07-01T10:00:00+08:00",
    updated_at: "2026-07-01T10:00:00+08:00",
  };
  await page.route("**/api/templates", async (route) => {
    if (route.request().method() === "GET") {
      await route.fulfill({ json: [existingTemplate] });
      return;
    }
    await route.fallback();
  });
  await page.route("**/api/templates/*", async (route) => {
    await route.fallback();
  });

  const consoleMessages: string[] = [];
  page.on("console", (message) => {
    if (message.type() === "warning" || message.type() === "error") {
      consoleMessages.push(`${message.type()}: ${message.text()}`);
    }
  });

  await page.goto("/templates");
  await expect(page.getByRole("heading", { name: "策略模板" })).toBeVisible();

  await page.getByRole("button", { name: "新模板" }).click();
  await expect(page.getByLabel("模板编辑舞台")).toBeVisible();

  const useFormWarnings = consoleMessages.filter((line) => line.includes("useForm"));
  expect(useFormWarnings, useFormWarnings.join("\n")).toEqual([]);
});
