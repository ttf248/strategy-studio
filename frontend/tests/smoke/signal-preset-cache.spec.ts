import { expect, test, type Page } from "@playwright/test";
import { mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import type { SignalSegmentFilterPreset } from "../../src/lib/api-types/signals";
import { registerWorkbenchMocks } from "./workbench-fixtures";

function preset(name = "已有方案", days = 60): SignalSegmentFilterPreset {
  return { id: 41, name, scope: "global", payload: { signal_key: "merla_trend_sma_6_13", days },
    created_at: "2026-01-01 00:00:00", updated_at: "2026-01-01 00:00:00" };
}

async function setup(page: Page, initial: SignalSegmentFilterPreset[] = [], holdInitial = false) {
  await registerWorkbenchMocks(page);
  let presets = initial;
  let optionsCount = 0;
  let searchCount = 0;
  let curveCount = 0;
  let failNextOptions = false;
  let failWrite = false;
  let deleteResult = true;
  let nextGate: Promise<void> | null = null;
  let releaseInitial!: () => void;
  const initialGate = new Promise<void>(resolve => { releaseInitial = resolve; });
  const writes: Array<{ method: string; payload?: unknown }> = [];
  await page.route("**/api/signals/segments/options", async route => {
    optionsCount += 1;
    const gate = nextGate;
    nextGate = null;
    const payload = { signal_options: [{ key: "merla_trend_sma_6_13", label: "Merla SMA6/SMA13 趋势" }],
      market_options: [{ key: "US", label: "美股" }], symbol_pool_options: [],
      event_type_options: [{ key: "golden_cross", label: "金叉" }], presets: structuredClone(presets), data_version: 1 };
    if (holdInitial && optionsCount === 1) await initialGate;
    if (gate) await gate;
    if (failNextOptions) {
      failNextOptions = false;
      await route.fulfill({ status: 422, json: { detail: "方案目录暂时不可读" } });
    } else await route.fulfill({ json: payload });
  });
  await page.route("**/api/signals/segments/search", async route => { searchCount += 1; await route.fallback(); });
  await page.route("**/api/signals/segments/equity-curve/query", async route => { curveCount += 1; await route.fallback(); });
  await page.route("**/api/signals/segments/presets**", async route => {
    const request = route.request();
    writes.push({ method: request.method(), payload: request.method() === "POST" ? request.postDataJSON() : undefined });
    if (failWrite) {
      await route.fulfill({ status: 422, json: { detail: "方案写入失败" } });
      return;
    }
    if (request.method() === "POST") {
      const name = new URL(request.url()).searchParams.get("name")!;
      const previous = presets.find(item => item.name === name);
      const saved = { ...preset(name), id: previous?.id ?? Math.max(41, ...presets.map(item => item.id)) + 1, payload: request.postDataJSON() };
      presets = [...presets.filter(item => item.id !== saved.id), saved];
      await route.fulfill({ json: { ...saved, overwritten: Boolean(previous) } });
    } else {
      const id = Number(new URL(request.url()).pathname.split("/").at(-1));
      presets = presets.filter(item => item.id !== id);
      await route.fulfill({ json: { id, deleted: deleteResult } });
    }
  });
  await page.goto("/signals");
  await expect(page.getByRole("table", { name: "闭环信号交易列表", exact: true })).toBeVisible();
  await expect.poll(() => searchCount).toBe(1);
  await expect.poll(() => curveCount).toBe(1);
  if (!holdInitial) {
    await expect.poll(() => optionsCount).toBe(1);
    await expect(page.getByLabel("应用已保存的筛选方案")).toBeVisible();
  }
  return {
    counts: () => ({ options: optionsCount, search: searchCount, curve: curveCount }), writes,
    failOptions: () => { failNextOptions = true; },
    failWrite: () => { failWrite = true; },
    alreadyDeleted: () => { deleteResult = false; },
    releaseInitial,
    holdNextOptions: () => {
      let release!: () => void;
      nextGate = new Promise<void>(resolve => { release = resolve; });
      return release;
    },
  };
}

async function save(page: Page, name: string) {
  await page.getByRole("button", { name: /保存为方案/ }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByPlaceholder("方案名称").fill(name);
  await dialog.getByRole("button", { name: /^保\s*存$/ }).click();
}

async function select(page: Page, name: string) {
  await page.getByLabel("应用已保存的筛选方案").click();
  await page.getByRole("option", { name, exact: true }).click();
}

async function remove(page: Page) {
  await page.getByRole("button", { name: /删除方案/ }).click();
  await page.getByRole("dialog").getByRole("button", { name: /^删\s*除$/ }).click();
}

async function capture(page: Page, name: string, counts: unknown, writes: unknown) {
  const directory = process.env.SIGNAL_PRESET_OUTPUT;
  if (!directory) return;
  mkdirSync(directory, { recursive: true });
  await page.mouse.move(0, 0);
  await page.evaluate(() => document.fonts.ready);
  const table = page.getByRole("table", { name: "闭环信号交易列表", exact: true });
  const state = await table.evaluate(node => ({ text: (node as HTMLElement).innerText,
    cells: Array.from(node.querySelectorAll(".signal-table-row > span")).map(cell => {
      const { x, y, width, height } = cell.getBoundingClientRect();
      return { text: (cell as HTMLElement).innerText, x, y, width, height };
    }), links: Array.from(node.querySelectorAll("a")).map(link => [link.innerText, link.getAttribute("href")]) }));
  // 表格的最小宽度可能超过主栏；采集实际可见的滚动容器，避免把相邻方案区拍进来。
  await page.locator(".signal-table-wrap").screenshot({ path: join(directory, `0-${name}.png`), animations: "disabled" });
  expect(state.cells.length).toBeGreaterThan(20);
  writeFileSync(join(directory, `${name}.json`), JSON.stringify({ state, counts, writes }, null, 2));
}

for (const width of [390, 1600]) {
  test(`保存方案更新下拉且不重新查询信号和曲线 ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 1000 });
    const mocks = await setup(page);
    await capture(page, `${width}-loaded`, mocks.counts(), mocks.writes);
    await save(page, "新增方案");
    await expect(page.getByRole("dialog")).not.toBeVisible();
    await capture(page, `${width}-saved`, mocks.counts(), mocks.writes);
    expect(mocks.writes).toEqual([{ method: "POST", payload: { days: 60, signal_key: "merla_trend_sma_6_13",
      direction: "all", sort_by: "direction_return", sort_order: "desc", capital_limits: {} } }]);
    await expect(page.locator(".signal-toolbar-preset")).toContainText("新增方案");
    await expect.poll(mocks.counts).toEqual({ options: 2, search: 1, curve: 1 });
  });
}

test("覆盖同名方案后再次应用使用新条件，写入不触发结果重查", async ({ page }) => {
  const mocks = await setup(page, [preset("已有方案", 20)]);
  await save(page, "已有方案");
  await expect(page.getByRole("dialog")).not.toBeVisible();
  await expect.poll(mocks.counts).toEqual({ options: 2, search: 1, curve: 1 });
  await select(page, "已有方案");
  await expect(page.locator(".signal-toolbar .ant-select").filter({ has: page.getByLabel("选择最近信号时间范围") })).toContainText("60天");
  expect(mocks.writes[0].payload).toMatchObject({ days: 60 });
  await expect(page.locator(".signal-toolbar-preset")).toContainText("已有方案");
  // 覆盖后仍只有一个同名选项。
  await page.getByLabel("应用已保存的筛选方案").click();
  await expect(page.getByRole("option", { name: "已有方案", exact: true })).toHaveCount(1);
});

for (const deleted of [true, false]) {
  test(`删除方案刷新真实目录，服务端 deleted=${deleted} 不重新查询结果`, async ({ page }) => {
    const mocks = await setup(page, [preset()]);
    if (!deleted) mocks.alreadyDeleted();
    await select(page, "已有方案");
    await expect(page.getByRole("button", { name: /删除方案/ })).toBeVisible();
    await remove(page);
    await expect(page.getByRole("dialog")).not.toBeVisible();
    await expect(page.getByRole("button", { name: /删除方案/ })).not.toBeVisible();
    await page.getByLabel("应用已保存的筛选方案").click();
    await expect(page.getByRole("option", { name: "已有方案", exact: true })).toHaveCount(0);
    await expect.poll(mocks.counts).toEqual({ options: 2, search: 1, curve: 1 });
  });
}

test("目录首次响应迟到时，保存成功后仍读取写入后的目录", async ({ page }) => {
  const mocks = await setup(page, [], true);
  await save(page, "迟到期间保存");
  await expect(page.getByRole("dialog")).not.toBeVisible();
  mocks.releaseInitial();
  await expect(page.locator(".signal-toolbar-preset")).toContainText("迟到期间保存");
  await expect.poll(mocks.counts).toEqual({ options: 2, search: 1, curve: 1 });
});

test("目录刷新失败显示重试入口，重试只更新目录", async ({ page }) => {
  const mocks = await setup(page);
  mocks.failOptions();
  await save(page, "重试后可用");
  await expect(page.locator(".signal-workbench-sidebar .inline-error-banner")).toContainText("方案目录暂时不可读");
  await page.getByRole("button", { name: "重新读取筛选目录", exact: true }).click();
  await expect(page.locator(".signal-toolbar-preset")).toContainText("重试后可用");
  await expect(page.locator(".signal-workbench-sidebar .inline-error-banner")).not.toBeVisible();
  await expect.poll(mocks.counts).toEqual({ options: 3, search: 1, curve: 1 });
});

test("保存失败保留原目录且不触发任何重查", async ({ page }) => {
  const mocks = await setup(page, [preset()]);
  mocks.failWrite();
  await save(page, "失败方案");
  await expect(page.getByText("方案写入失败", { exact: true })).toBeVisible();
  expect(mocks.counts()).toEqual({ options: 1, search: 1, curve: 1 });
  await page.getByRole("dialog").getByRole("button", { name: /^取\s*消$/ }).click();
  await select(page, "已有方案");
  await expect(page.locator(".signal-toolbar-preset")).toContainText("已有方案");
});

test("删除失败保留已选方案且不触发任何重查", async ({ page }) => {
  const mocks = await setup(page, [preset()]);
  await select(page, "已有方案");
  mocks.failWrite();
  await remove(page);
  await expect(page.getByText("方案写入失败", { exact: true })).toBeVisible();
  expect(mocks.counts()).toEqual({ options: 1, search: 1, curve: 1 });
  await expect(page.locator(".signal-toolbar-preset")).toContainText("已有方案");
});

test("失效前目录请求迟到的失败不阻止重新读取", async ({ page }) => {
  const mocks = await setup(page, [], true);
  mocks.failOptions();
  await save(page, "旧请求失败后可用");
  await expect(page.getByRole("dialog")).not.toBeVisible();
  mocks.releaseInitial();
  await expect(page.locator(".signal-toolbar-preset")).toContainText("旧请求失败后可用");
  await expect(page.locator(".signal-workbench-sidebar .inline-error-banner")).not.toBeVisible();
  await expect.poll(mocks.counts).toEqual({ options: 2, search: 1, curve: 1 });
});

test("在途目录期间再次保存，合并读取且保留两份方案", async ({ page }) => {
  const mocks = await setup(page);
  const release = mocks.holdNextOptions();
  await save(page, "第一方案");
  await expect(page.getByRole("dialog")).not.toBeVisible();
  await expect.poll(() => mocks.counts().options).toBe(2);
  await save(page, "第二方案");
  await expect(page.getByRole("dialog")).not.toBeVisible();
  release();
  await expect(page.locator(".signal-toolbar-preset")).toContainText("第二方案");
  await page.getByLabel("应用已保存的筛选方案").click();
  await expect(page.getByRole("option", { name: "第一方案", exact: true })).toBeVisible();
  await expect(page.getByRole("option", { name: "第二方案", exact: true })).toBeVisible();
  await expect.poll(mocks.counts).toEqual({ options: 3, search: 1, curve: 1 });
});
