import { test, expect, type Page } from "@playwright/test";
import { registerWorkbenchMocks } from "./workbench-fixtures";
import { DEFAULT_DCA_PARAMETERS } from "../../src/components/market-data/dca-settings-form";
import { poolHistoryDetail } from "./dca-pool-detail-fixture";

async function setup(page: Page, jobStatus = "succeeded", rowOverrides: Record<string, unknown> = {}) {
  await registerWorkbenchMocks(page);
  const writes: Record<string, unknown>[] = [];
  const jobs: Record<string, unknown>[] = [];
  await page.route("**/api/symbol-pools", route => route.fulfill({ json: { items: [
    { key: "tech", label: "科技股票池" }, { key: "global_indices", label: "全球指数合集" },
  ] } }));
  await page.route("**/api/dca-pools/jobs**", async route => {
    const url = new URL(route.request().url());
    if (route.request().method() === "POST") {
      if (url.pathname.endsWith("/jobs")) {
        const body = route.request().postDataJSON();
        writes.push(body);
        const count = writes.filter(write => write.mode === body.mode).length;
        const job = { id: `job-${body.mode}${count > 1 ? `-${count}` : ""}`, mode: body.mode, pool_key: body.pool_key, pool_name: "科技股票池", status: jobStatus,
          parameters: { ...DEFAULT_DCA_PARAMETERS, ...body }, created_at: 1793145600 + writes.length, updated_at: 1793145600,
          total: 2, completed: 2, counts: { succeeded: 1, insufficient: 1 }, progress_pct: 100 };
        jobs.push(job);
        await route.fulfill({ json: job });
      } else {
        const job = jobs.find(job => url.pathname.includes(`/${job.id}/`))!;
        if (url.pathname.endsWith("/cancel")) job.status = "cancelled";
        await route.fulfill({ json: job });
      }
      return;
    }
    if (route.request().method() === "DELETE") {
      const index = jobs.findIndex(job => url.pathname.endsWith(`/${job.id}`));
      if (index < 0) return route.fulfill({ status: 404, json: { detail: "定投任务不存在。" } });
      const [job] = jobs.splice(index, 1);
      return route.fulfill({ json: { id: job.id, deleted: true, deleted_items: 2 } });
    }
    if (url.pathname.endsWith("/jobs")) {
      await route.fulfill({ json: { items: jobs.filter(job => job.mode === url.searchParams.get("mode")).reverse() } });
    } else if (url.pathname.endsWith("/results")) {
      await route.fulfill({ json: { items: [{ symbol: "AAA", name: "测试股票", currency: "USD", status: "succeeded", reason: null,
        progress: 100, data_start_date: "2024-01-02", data_end_date: "2026-10-27", return_pct: url.searchParams.get("strategy") === "alipay" ? 18 : 15, profit: 1500, invested_amount: 10000,
        final_value: 11500, buy_count: 10, win_rate_pct: 70, sample_count: 30, median_return_pct: 12, best_return_pct: 42, worst_return_pct: -18,
        xirr_pct: 8.25, supplemental_contributions: 321.25, max_drawdown: 4.5,
        base_contributions: 9678.75, market_value: 11000, cash_balance: 500, purchase_amount: 9500, fees: 12.5, dividend_income: 40,
        units: 123.456789, position_pct: 95.65, average_cost: 76.95, break_even_price: 77,
        average_invested_amount: 5100, funding_days: 99, max_single_contribution: 2000, max_monthly_contribution: 9000,
        longest_loss_days: 20, current_loss_days: 0, max_loss_amount: 200, max_loss_pct: 5,
        has_loss: true, first_recovery_days: 12, first_recovery_date: "2024-06-15", sustained_recovery_date: "2024-09-12",
        excess_return_pp: 0, excess_profit: 0, net_contribution_vs_fixed: 0, return_retreat_pp: 7, contribution_count: 11, skip_count: 1,
        eligible_count: 32, unavailable_count: 2, paired_sample_count: 28, paired_outperform_rate_pct: 25, paired_median_return_gap_pp: -1.25,
        drawdown_p50: 5, drawdown_p90: 15, drawdown_maximum: 30, loss_days_p50: 25, loss_days_p90: 120, unrecovered_rate_pct: 33.33,
        mean_profit_time_pct: 65, mean_time_breakdown: { observed_days: 100, profit_days: 65.25, flat_days: 5, loss_days: 29.75, profit_time_pct: 65, flat_time_pct: 5, loss_time_pct: 30 },
        highest_return: 22, highest_return_point: { return_pct: 22, profit: 2200, date: "2025-06-03", invested_amount: 10000 },
        lowest_return: -5, lowest_return_point: { return_pct: -5, profit: -200, date: "2024-06-03", invested_amount: 4000 },
        time_breakdown: { observed_days: 100, profit_days: 70, flat_days: 5, loss_days: 25, profit_time_pct: 70, flat_time_pct: 5, loss_time_pct: 25 },
        win_count: 21, flat_count: 2, loss_count: 7, first_90_months: 36, first_all_win_months: 48, sustained_all_win_months: 60, ...rowOverrides },
        { symbol: "NEW", name: "历史不足", currency: "USD", status: "insufficient", reason: "没有持满 24 个月的有效样本。", progress: 100 }],
        total: 2, currencies: ["USD"], counts: { succeeded: 1, insufficient: 1 } } });
    } else if (url.pathname.includes("/items/")) {
      if (url.pathname.includes("job-rolling")) return route.fulfill({ json: { symbol: "AAA", currency: "USD", data_start_date: "2024-01-02", data_end_date: "2026-10-27", duration_rows: [], strategies: [] } });
      await route.fulfill({ json: { symbol: "AAA", currency: "USD", data_start_date: "2024-01-02", valuation_date: "2026-10-27",
        parameters: DEFAULT_DCA_PARAMETERS, result: { status: "empty", reason: "测试执行记录", performance_summary: null }, equity_curve: [], transactions: [] } });
    } else {
      const job = jobs.find(job => url.pathname.endsWith(String(job.id)));
      await route.fulfill(job ? { json: job } : { status: 404, json: { detail: "定投任务不存在。" } });
    }
  });
  await page.goto("/dca-pools");
  return writes;
}

async function openSettings(page: Page) {
  if (!await page.getByRole("dialog", { name: "新任务设置" }).isVisible()) {
    await page.getByRole("button", { name: "新建计算", exact: true }).click();
  }
  await expect(page.getByRole("dialog", { name: "新任务设置" })).toBeInViewport({ ratio: 1 });
}

async function closeSettings(page: Page) {
  const drawer = page.getByRole("dialog", { name: "新任务设置" });
  await drawer.getByRole("button", { name: "Close", exact: true }).click();
  await expect(drawer).not.toBeVisible();
}

async function start(page: Page) {
  await openSettings(page);
  await page.getByLabel("股票池", { exact: true }).filter({ visible: true }).click();
  await page.locator(".ant-select-dropdown:visible .ant-select-item-option-content").filter({ hasText: "科技股票池" }).click();
  await page.getByRole("button", { name: "开始计算", exact: true }).click();
  await expect(page.getByRole("dialog", { name: "新任务设置" })).not.toBeVisible();
  await expect(page.getByRole("link", { name: /AAA/ }).filter({ visible: true })).toBeVisible();
}

test("两个页签默认选择全球指数合集，进入页面不自动创建任务", async ({ page }) => {
  const writes = await setup(page);
  for (const tab of ["历史定投", "滚动回测"]) {
    await page.getByRole("tab", { name: tab, exact: true }).click();
    await openSettings(page);
    await expect(page.getByText("全球指数合集", { exact: true }).filter({ visible: true })).toBeVisible();
    await expect(page.getByRole("button", { name: "开始计算", exact: true })).toBeEnabled();
    await closeSettings(page);
  }
  expect(writes).toHaveLength(0);
  await openSettings(page);
  await page.getByRole("button", { name: "开始计算", exact: true }).click();
  await expect(page.getByRole("dialog", { name: "新任务设置" })).not.toBeVisible();
  await expect(page.getByRole("link", { name: /AAA/ }).filter({ visible: true })).toBeVisible();
  expect(writes[0]).toMatchObject({ pool_key: "global_indices", mode: "rolling" });
});

test("新任务草稿独立于历史结果，创建失败保留输入且成功后关闭抽屉", async ({ page }) => {
  const writes = await setup(page);
  await start(page);
  await openSettings(page);
  await page.getByLabel("每期基准金额", { exact: true }).fill("2500");
  await start(page);
  await expect(page.locator(".dca-pools-main:visible .dca-pools-snapshot-meta")).toContainText("2,500");
  await openSettings(page);
  await page.getByLabel("每期基准金额", { exact: true }).fill("7777");
  await page.getByLabel("起始日期", { exact: true }).filter({ visible: true }).fill("2020-01-02");
  await closeSettings(page);
  await page.getByLabel("历史任务", { exact: true }).filter({ visible: true }).click();
  await page.locator(".ant-select-dropdown:visible .ant-select-item-option").last().click();
  await expect(page.locator(".dca-pools-main:visible .dca-pools-snapshot-meta")).toContainText("1,000");
  await openSettings(page);
  await expect(page.getByLabel("每期基准金额", { exact: true })).toHaveValue("7777");
  await expect(page.getByLabel("起始日期", { exact: true }).filter({ visible: true })).toHaveValue("2020-01-02");
  let failed = false;
  await page.route("**/api/dca-pools/jobs", route => {
    if (route.request().method() === "POST" && !failed) {
      failed = true;
      return route.fulfill({ status: 500, json: { detail: "创建暂时失败，请重试。" } });
    }
    return route.fallback();
  });
  await page.getByRole("button", { name: "开始计算", exact: true }).click();
  const drawer = page.getByRole("dialog", { name: "新任务设置" });
  await expect(drawer.getByRole("alert")).toContainText("创建暂时失败");
  await expect(page.getByLabel("每期基准金额", { exact: true })).toHaveValue("7777");
  expect(await page.evaluate(() => localStorage.getItem("dca-pools:history"))).toBe("job-history");
  expect(writes).toHaveLength(2);
  await page.getByRole("button", { name: "开始计算", exact: true }).click();
  await expect(drawer).not.toBeVisible();
  await expect(page.locator(".dca-pools-main:visible .dca-pools-snapshot-meta")).toContainText("7,777");
  expect(writes[2]).toMatchObject({ base_amount: 7777, start_date: "2020-01-02" });
  expect(await page.evaluate(() => localStorage.getItem("dca-pools:history"))).toBe("job-history-3");
});

for (const theme of ["cool-blue", "classic-warm"]) {
  test(`表头与标的列在长表滚动时保持可见 ${theme}`, async ({ page }, info) => {
    await page.setViewportSize({ width: 1200, height: 900 });
    await page.addInitScript(theme => localStorage.setItem("strategy-studio.theme.v1", theme), theme);
    await setup(page);
    await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
    await page.route("**/api/dca-pools/jobs/*/results?**", route => route.fulfill({ json: {
      items: Array.from({ length: 20 }, (_, index) => ({ symbol: index === 0 ? "AAA" : `AAA${index}`, name: "名称很长的测试股票（完整名称应通过键盘聚焦查看）", currency: "USD", status: "succeeded", progress: 100,
        data_start_date: "2024-01-02", data_end_date: "2026-10-27", return_pct: 15, profit: 1500, invested_amount: 10000,
        final_value: 11500, supplemental_contributions: 0, xirr_pct: 8.25, max_drawdown: 4.5, buy_count: 10 })),
      total: 20, currencies: ["USD"], counts: { succeeded: 20 },
    } }));
    // 此测试有多个 AAA 前缀，明确等待第一只合约。
    await openSettings(page);
    await page.getByRole("button", { name: "开始计算", exact: true }).click();
    await expect(page.getByRole("dialog", { name: "新任务设置" })).not.toBeVisible();
    const main = page.locator(".dca-pools-main:visible");
    await main.getByText("完整", { exact: true }).click();
    const first = main.locator('tr[data-row-key="AAA"]');
    await expect(first).toBeVisible();
    await first.getByRole("link").focus();
    await expect(page.getByRole("tooltip")).toContainText("完整名称应通过键盘聚焦查看");
    await main.getByLabel("搜索股票").focus();
    const body = main.locator(".ant-table-body");
    const x = (await first.getByRole("link").boundingBox())!.x;
    await body.evaluate(node => { node.scrollLeft = node.scrollWidth; });
    await expect.poll(async () => (await first.getByRole("link").boundingBox())!.x).toBe(x);
    await expect.poll(() => main.locator(".ant-table-header").evaluate(node => node.scrollLeft)).toBeGreaterThan(0);
    await first.getByRole("button", { name: /区间差异/ }).focus();
    await expect(page.getByRole("tooltip")).toContainText("估值早于所选截止日");
    await page.keyboard.press("Tab");
    await main.locator(".ant-table-sticky-holder").evaluate(holder => window.scrollBy(0, holder.getBoundingClientRect().top + 20));
    await expect.poll(async () => (await main.locator(".ant-table-sticky-holder").boundingBox())!.y).toBe(0);
    await expect(main.getByRole("columnheader", { name: "标的", exact: true })).toBeInViewport();
    await expect(main.getByRole("columnheader", { name: "明细", exact: true })).toBeInViewport();
    await expect(main.locator(".ant-table-sticky-scroll")).toBeInViewport();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(1200);
    await page.screenshot({ path: info.outputPath(`sticky-${theme}.png`) });
  });
}

test("手动创建任务、切换页签保留结果，刷新恢复任务且不自动重算", async ({ page }) => {
  const writes = await setup(page);
  expect(writes).toHaveLength(0);
  const trigger = page.getByRole("button", { name: "展开主导航" });
  await expect(trigger).toHaveAttribute("aria-expanded", "false");
  await expect(page.locator(".topbar-v2")).toHaveCount(0);
  await expect(page.getByRole("navigation", { name: "主导航" })).not.toBeVisible();
  await trigger.click();
  const drawer = page.getByRole("dialog", { name: "导航与搜索" });
  await expect(drawer).toBeVisible();
  await expect(drawer.locator("a.is-active")).toHaveText("股票池定投");
  const nav = await page.locator(".topbar-v2-nav-link").allTextContents();
  expect(nav.findIndex(text => text.includes("股票池定投"))).toBe(nav.findIndex(text => text.includes("信号预览")) + 1);
  await page.keyboard.press("Escape");
  await expect(drawer).not.toBeVisible();
  await expect(trigger).toBeFocused();
  await page.keyboard.press("Control+k");
  await expect(drawer).toBeVisible();
  await expect(drawer.getByRole("textbox", { name: "全局搜索" })).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(drawer).not.toBeVisible();
  await start(page);
  expect(writes[0]).toMatchObject({ base_amount: 1000, investment_mode: "amount", mode: "history" });
  await page.getByRole("tab", { name: "滚动回测", exact: true }).click();
  await start(page);
  expect(writes[1]).toMatchObject({ mode: "rolling" });
  expect(writes[1]).not.toHaveProperty("start_date");
  await page.getByRole("tab", { name: "历史定投", exact: true }).click();
  await expect(page.getByRole("link", { name: /AAA/ }).filter({ visible: true })).toBeVisible();
  await page.reload();
  await expect(page.getByRole("link", { name: /AAA/ }).filter({ visible: true })).toBeVisible();
  expect(writes).toHaveLength(2);
});

for (const [mode, label, width] of [["history", "历史定投", 1440], ["rolling", "滚动回测", 390]] as const) {
  test(`删除 ${label} 需确认，清理当前结果与恢复记录并保留其他任务 ${width}px`, async ({ page }, info) => {
    await page.setViewportSize({ width, height: 1100 });
    const writes = await setup(page);
    const deletes: string[] = [];
    page.on("request", request => { if (request.method() === "DELETE") deletes.push(request.url()); });
    await start(page);
    await page.getByRole("tab", { name: "滚动回测", exact: true }).click();
    await start(page);
    await page.getByRole("tab", { name: label, exact: true }).click();
    await start(page);
    const storageKey = `dca-pools:${mode}`;
    const otherMode = mode === "history" ? "rolling" : "history";
    await expect.poll(() => page.evaluate(key => localStorage.getItem(key), storageKey)).toBe(`job-${mode}-2`);
    await page.getByRole("button", { name: "删除任务", exact: true }).click();
    const confirm = page.locator(".ant-popconfirm:visible");
    await expect(confirm).toContainText("全部逐股结果及任务行情快照");
    await expect(confirm).toContainText("原始行情与股票池会保留");
    const box = (await confirm.boundingBox())!;
    expect(box.x).toBeGreaterThanOrEqual(0);
    expect(box.x + box.width).toBeLessThanOrEqual(width);
    await page.screenshot({ path: info.outputPath(`delete-confirm-${mode}.png`) });
    await confirm.getByRole("button", { name: /取\s*消/ }).click();
    expect(deletes).toHaveLength(0);
    await expect(page.getByRole("link", { name: /AAA/ }).filter({ visible: true })).toBeVisible();
    await page.getByRole("button", { name: "删除任务", exact: true }).click();
    await confirm.getByRole("button", { name: "确认删除", exact: true }).click();
    await expect(page.getByRole("button", { name: "删除任务", exact: true })).not.toBeVisible();
    await expect(page.getByRole("link", { name: /AAA/ }).filter({ visible: true })).toHaveCount(0);
    await expect.poll(() => page.evaluate(key => localStorage.getItem(key), storageKey)).toBeNull();
    expect(deletes).toEqual([new URL(`/api/dca-pools/jobs/job-${mode}-2`, page.url()).href]);
    expect(await page.evaluate(key => localStorage.getItem(key), `dca-pools:${otherMode}`)).toBe(`job-${otherMode}`);
    // 剩余同模式任务仍可选择；删除最后一项后刷新不再恢复已删 ID。
    await page.getByLabel("历史任务", { exact: true }).filter({ visible: true }).click();
    const options = page.locator(".ant-select-dropdown:visible .ant-select-item-option");
    await expect(options).toHaveCount(1);
    await options.first().click();
    await expect(page.getByRole("link", { name: /AAA/ }).filter({ visible: true })).toBeVisible();
    await page.getByRole("button", { name: "删除任务", exact: true }).click();
    await confirm.getByRole("button", { name: "确认删除", exact: true }).click();
    await expect.poll(() => page.evaluate(key => localStorage.getItem(key), storageKey)).toBeNull();
    await page.reload();
    await page.getByRole("tab", { name: label, exact: true }).click();
    await expect(page.getByRole("link", { name: /AAA/ }).filter({ visible: true })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "删除任务", exact: true })).not.toBeVisible();
    expect(writes).toHaveLength(3);
    expect(deletes).toHaveLength(2);
  });
}

for (const code of [409, 500]) {
  test(`删除失败保留任务和结果，提示原因后可重试 ${code}`, async ({ page }) => {
    const writes = await setup(page);
    await start(page);
    let failed = false;
    await page.route("**/api/dca-pools/jobs/job-history", route => {
      if (route.request().method() === "DELETE" && !failed) {
        failed = true;
        return route.fulfill({ status: code, json: { detail: "任务暂时不能删除，请稍后重试。" } });
      }
      return route.fallback();
    });
    await page.getByRole("button", { name: "删除任务", exact: true }).click();
    await page.getByRole("button", { name: "确认删除", exact: true }).click();
    await expect(page.locator(".dca-pools-taskbar:visible").getByRole("alert")).toContainText("任务暂时不能删除");
    await expect(page.getByRole("link", { name: /AAA/ }).filter({ visible: true })).toBeVisible();
    expect(await page.evaluate(() => localStorage.getItem("dca-pools:history"))).toBe("job-history");
    await page.getByRole("button", { name: "删除任务", exact: true }).click();
    await page.getByRole("button", { name: "确认删除", exact: true }).click();
    await expect(page.locator(".dca-pools-taskbar:visible").getByRole("alert")).toHaveCount(0);
    await expect(page.getByRole("link", { name: /AAA/ }).filter({ visible: true })).toHaveCount(0);
    expect(writes).toHaveLength(1);
  });
}

for (const status of ["queued", "running", "cancelling"]) {
  test(`未结束任务禁止删除 ${status}`, async ({ page }) => {
    await setup(page, status);
    await start(page);
    await expect(page.getByRole("button", { name: "删除任务", exact: true })).toBeDisabled();
    await expect(page.getByText(/后台计算会在离开页面后继续，结束后可删除/).filter({ visible: true })).toBeVisible();
    if (status !== "cancelling") {
      await page.getByRole("button", { name: "取消任务", exact: true }).click();
      await expect(page.getByRole("button", { name: "删除任务", exact: true })).toBeEnabled();
    }
  });
}

for (const width of [1440, 390]) {
  test(`定投快捷范围回填日期、允许自定义且仅手动创建任务 ${width}px`, async ({ page }, info) => {
    await page.setViewportSize({ width, height: 1100 });
    await page.clock.setFixedTime(new Date("2026-10-29T12:00:00+08:00"));
    const writes = await setup(page);
    await openSettings(page);
    const range = page.getByRole("dialog", { name: "新任务设置" }).getByLabel("定投时间快捷范围", { exact: true });
    const selected = range.locator("button[aria-pressed=true]");
    const startDate = page.getByLabel("起始日期", { exact: true }).filter({ visible: true });
    const endDate = page.getByLabel("截止日期", { exact: true }).filter({ visible: true });
    async function choose(label: string) {
      await range.getByRole("button", { name: label, exact: true }).click();
    }
    await expect(selected).toContainText("近3年");
    await expect(startDate).toHaveValue("2023-10-29");
    for (const [label, date] of [["近6月", "2026-04-29"], ["近1年", "2025-10-29"],
      ["近2年", "2024-10-29"], ["近3年", "2023-10-29"], ["近5年", "2021-10-29"], ["近10年", "2016-10-29"]]) {
      await choose(label);
      await expect(startDate).toHaveValue(date);
      await expect(endDate).toHaveValue("2026-10-29");
    }
    await choose("自定义");
    await expect(startDate).toHaveValue("2016-10-29");
    await choose("近1年");
    await startDate.fill("2025-09-01");
    await expect(selected).toContainText("自定义");
    await choose("近2年");
    await endDate.fill("2026-10-01");
    await expect(selected).toContainText("自定义");
    await endDate.fill("2026-10-30");
    await expect(page.getByRole("button", { name: "开始计算", exact: true })).toBeDisabled();
    await choose("近2年");
    await expect(endDate).toHaveValue("2026-10-29");
    expect(writes).toHaveLength(0);
    await start(page);
    expect(writes[0]).toMatchObject({ start_date: "2024-10-29", end_date: "2026-10-29", mode: "history" });
    await openSettings(page);
    await choose("近6月");
    await expect(page.locator(".dca-pools-main:visible .dca-pools-snapshot-meta")).toContainText("2024-10-29 — 2026-10-29");
    await closeSettings(page);
    await page.getByRole("tab", { name: "滚动回测", exact: true }).click();
    await openSettings(page);
    await expect(range).not.toBeVisible();
    await closeSettings(page);
    await page.getByRole("tab", { name: "历史定投", exact: true }).click();
    await openSettings(page);
    await expect(selected).toContainText("近6月");
    await expect(startDate).toHaveValue("2026-04-29");
    expect(writes).toHaveLength(1);
    const group = page.locator(".dca-config-date-range:visible");
    const box = (await group.boundingBox())!;
    expect(box.x + box.width).toBeLessThanOrEqual(width);
    expect(await group.evaluate(node => node.scrollWidth <= node.clientWidth)).toBe(true);
    await group.screenshot({ path: info.outputPath(`date-range-${width}.png`) });
  });
}

for (const width of [2560, 1920, 1536, 1440, 390]) {
  test(`大屏与窄屏布局 ${width}px`, async ({ page }, info) => {
    await page.setViewportSize({ width, height: 1100 });
    const errors: string[] = [];
    page.on("pageerror", error => errors.push(error.message));
    await setup(page);
    await start(page);
    const main = page.locator(".dca-pools-main:visible");
    const a = (await main.boundingBox())!;
    const trigger = (await page.getByRole("button", { name: "展开主导航" }).boundingBox())!;
    const heading = (await page.getByRole("heading", { name: "股票池定投", exact: true }).boundingBox())!;
    const tabs = (await page.getByRole("tablist").boundingBox())!;
    expect(trigger.x + trigger.width + 8).toBeLessThanOrEqual(heading.x);
    if (width > 620) {
      expect(heading.x + heading.width).toBeLessThanOrEqual(tabs.x);
      expect(Math.abs(heading.y + heading.height / 2 - tabs.y - tabs.height / 2)).toBeLessThan(2);
    } else {
      expect(tabs.y).toBeGreaterThanOrEqual(heading.y + heading.height);
      expect(tabs.x + tabs.width).toBeLessThanOrEqual(width);
    }
    if (width > 1100) {
      expect(a.width).toBeGreaterThan(width - 90);
      const insights = (await main.getByRole("region", { name: "全池洞察" }).boundingBox())!;
      expect((await main.locator(".ant-table-thead").filter({ visible: true }).boundingBox())!.y).toBeGreaterThan(insights.y + insights.height);
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    const dataRow = main.locator('tr[data-row-key="AAA"]');
    const compact = width >= 1440;
    expect((await dataRow.boundingBox())!.height).toBeLessThanOrEqual(85);
    // 大数值保持完整，同一单元格的说明和值不能互相重叠。
    const timeRows = dataRow.locator(".dca-pool-time-inline > div");
    await expect(timeRows).toHaveCount(3);
    const overlap = await timeRows.evaluateAll(nodes => nodes.some(node => {
      const [label, value] = Array.from(node.children).map(child => child.getBoundingClientRect());
      return label.right > value.left && label.left < value.right && label.bottom > value.top && label.top < value.bottom;
    }));
    expect(overlap).toBe(false);
    expect(await timeRows.evaluateAll(nodes => Math.max(...nodes.map(node => node.getBoundingClientRect().height)))).toBeLessThanOrEqual(21);
    const timeText = (await dataRow.locator(".dca-pool-time-inline").boundingBox())!;
    expect(timeText.height).toBeLessThanOrEqual(21);
    expect((await dataRow.locator(".dca-pool-time-bar").boundingBox())!.y).toBeGreaterThanOrEqual(timeText.y + timeText.height + 4);
    await page.screenshot({ path: info.outputPath(`pool-${width}.png`), fullPage: true });
    const table = main.locator(".ant-table-body");
    expect(await table.evaluate(node => node.scrollWidth)).toBeGreaterThanOrEqual(await table.evaluate(node => node.clientWidth));
    if (compact) {
      expect(await table.evaluate(node => node.scrollWidth - node.clientWidth)).toBeLessThanOrEqual(1);
      await expect(dataRow.getByRole("button", { name: "查看 AAA 收益明细" })).toBeInViewport({ ratio: 1 });
    }
    await openSettings(page);
    const drawer = page.getByRole("dialog", { name: "新任务设置" });
    const box = (await drawer.boundingBox())!;
    expect(box.x).toBeGreaterThanOrEqual(0);
    expect(box.x + box.width).toBeLessThanOrEqual(width);
    expect(await drawer.evaluate(node => node.scrollWidth <= node.clientWidth)).toBe(true);
    await closeSettings(page);
    await expect(main.getByRole("link", { name: /AAA/ })).toBeVisible();
    expect(errors).toEqual([]);
  });
}

test("普通桌面全部列适配窗口，切换尺寸保留结果与排序", async ({ page }, info) => {
  await page.setViewportSize({ width: 1920, height: 1080 });
  const writes = await setup(page, "succeeded", {
    name: "名称很长的股票池定投测试合约（完整名称通过悬浮或聚焦查看）",
    profit: -1234567890.12, invested_amount: 9876543210.12, units: 1234567.123456,
    average_invested_amount: 4567890123.45, longest_loss_days: 12345,
    sample_count: 123456, paired_median_return_gap_pp: -123.45,
    mean_time_breakdown: { observed_days: 10000, profit_days: 6525.25, flat_days: 0, loss_days: 3474.75,
      profit_time_pct: 65.2525, flat_time_pct: 0, loss_time_pct: 34.7475 },
  });
  for (const [tab, cellCount] of [["历史定投", 12], ["滚动回测", 12]] as const) {
    await page.getByRole("tab", { name: tab, exact: true }).click();
    await start(page);
    const main = page.locator(".dca-pools-main:visible");
    const row = main.locator('tr[data-row-key="AAA"]');
    await main.getByText("完整", { exact: true }).click();
    for (const width of [1920, 1536, 1440, 2560, 1920]) {
      await page.setViewportSize({ width, height: 1080 });
      await expect(main).toHaveClass("dca-pools-main");
      await expect(row.locator("td")).toHaveCount(cellCount);
      // 超长金额在较窄桌面允许换行保留精度，极值与盈亏时间仍使用合并后的行。
      expect((await row.boundingBox())!.height).toBeLessThanOrEqual(width >= 1920 ? 85 : 105);
      const timeLine = row.locator(".dca-pool-time-inline");
      expect((await timeLine.boundingBox())!.height).toBeLessThanOrEqual(21);
      expect((await row.locator(".dca-pool-time-summary").boundingBox())!.width).toBeLessThanOrEqual(200);
      expect(await timeLine.evaluate(node => node.scrollWidth - node.clientWidth)).toBeLessThanOrEqual(1);
      if (tab === "滚动回测") {
        await expect(timeLine.locator(".is-flat dd")).toHaveText("0");
        expect(await row.locator(".dca-pool-time-bar .is-flat").evaluate(node => node.getBoundingClientRect().width)).toBe(0);
      }
      if (tab === "历史定投" && width === 1920) {
        for (const key of ["highest_return", "lowest_return"]) {
          const heading = row.locator(`[data-metric="${key}"] .dca-pool-extreme-heading`);
          expect((await heading.boundingBox())!.height).toBeLessThanOrEqual(21);
          const profit = row.locator(`[data-metric="${key}"] .dca-pool-extreme-profit`);
          expect((await profit.boundingBox())!.height).toBeLessThanOrEqual(20);
        }
      }
      if (width < 2200) {
        await expect.poll(() => main.locator(".ant-table-body").evaluate(node => node.scrollWidth - node.clientWidth)).toBeLessThanOrEqual(1);
        await expect(row.getByRole("button", { name: "查看 AAA 收益明细" })).toBeInViewport({ ratio: 1 });
        // 固定合约列的阴影伪元素会计入 scrollWidth，单独检查其链接内容。
        const clipped = await row.locator("td:not(.ant-table-cell-fix), .dca-pools-symbol").evaluateAll(cells => cells.filter(cell => cell.scrollWidth > cell.clientWidth + 1).map(cell => cell.textContent));
        expect(clipped).toEqual([]);
      }
      const header = main.getByRole("columnheader").filter({ hasText: tab === "历史定投" ? "累计收益率" : "胜率" });
      await expect(header).toHaveAttribute("aria-sort", "descending");
      await page.screenshot({ path: info.outputPath(`${tab}-${width}.png`) });
    }
  }
  expect(writes).toHaveLength(2);
});


test("主表突出风险并保留极值和盈亏时间，完整指标保留账务细节且策略比较不与自身比较", async ({ page }, info) => {
  await page.setViewportSize({ width: 1920, height: 1080 });
  const detailRequests: string[] = [];
  page.on("request", request => { if (request.url().includes("/items/")) detailRequests.push(request.url()); });
  const writes = await setup(page);
  await start(page);
  const main = page.locator(".dca-pools-main:visible");
  await main.getByText("完整", { exact: true }).click();
  const row = main.locator('tr[data-row-key="AAA"]');
  await expect(row.locator("td")).toHaveCount(12);
  await expect(row.locator('[data-metric="max_loss_pct"]')).toContainText("5.00%");
  await expect(row.locator('[data-metric="longest_loss_days"]')).toContainText("20 天");
  await expect(row.locator('[data-metric="highest_return"]')).toContainText("22.00%");
  await expect(row.locator('[data-metric="highest_return"]')).toContainText("2,200.00");
  await expect(row.locator('[data-metric="highest_return"]')).toContainText("2025-06-03");
  await expect(row.locator('[data-metric="lowest_return"]')).toContainText("-5.00%");
  await expect(row.locator('[data-metric="lowest_return"]')).toContainText("-200.00");
  await expect(row.locator('[data-metric="profit_time_pct"] .is-profit dd')).toHaveText("70");
  await expect(row.locator('[data-metric="profit_time_pct"] dt').nth(1)).toHaveText("持平");
  await expect(row.locator(".dca-pool-time-bar")).toHaveAttribute("aria-label", "盈利时间 70.00%，持平时间 5.00%，亏损时间 25.00%");
  const timeSummary = row.getByRole("group", { name: "盈亏时间自然日统计" });
  await timeSummary.focus();
  await expect(page.getByRole("tooltip")).toContainText("亏损 25 天 · 25.00%");
  await timeSummary.blur();
  await expect(page.getByRole("tooltip")).not.toBeVisible();
  await expect(row).not.toContainText("较常规");
  await expect(row.locator('[data-metric="cash_balance"]')).toHaveCount(0);
  expect(detailRequests).toHaveLength(0);
  await main.getByRole("button", { name: "口径说明" }).click();
  await expect(page.locator(".dca-pools-result-note:visible")).toContainText("最低费用 0 原币");
  await expect(page.locator(".dca-pools-result-note:visible")).toContainText("0 表示模拟未计入对应成本");
  await main.getByRole("button", { name: "口径说明" }).click();
  const link = row.getByRole("link", { name: /AAA/ });
  await expect(link).toHaveAttribute("href", "/market-data/kline?symbol=AAA&interval=1d");
  await row.getByRole("button", { name: "查看 AAA 收益明细" }).click();
  const drawer = page.getByRole("dialog");
  await drawer.getByRole("tab", { name: "完整指标" }).click();
  const metrics = drawer.locator(".dca-pool-all-metrics");
  await expect(metrics.locator('[data-metric="cash_balance"]')).toContainText("500.00");
  await expect(metrics.locator('[data-metric="units"]')).toContainText("123.456789");
  await expect(metrics.locator('[data-metric="fees"]')).toContainText("12.50");
  await expect(metrics.locator('[data-metric="excess_return_pp"]')).toHaveCount(0);
  await expect(metrics).toContainText("2025-06-03");
  await page.screenshot({ path: info.outputPath("complete-history.png") });
  await drawer.getByRole("button", { name: "Close", exact: true }).click();
  await expect(drawer).not.toBeVisible();
  await main.getByLabel("对比策略", { exact: true }).getByText("支付宝均线", { exact: true }).click();
  await expect(row).toContainText("18.00%");
  await row.getByRole("button", { name: "查看 AAA 收益明细" }).click();
  await drawer.getByRole("tab", { name: "完整指标" }).click();
  await expect(metrics.locator('[data-metric="excess_return_pp"]')).toContainText("0.00 pp");
  await drawer.getByRole("button", { name: "Close", exact: true }).click();
  await expect(drawer).not.toBeVisible();
  await main.getByRole("button", { name: "查看 NEW 收益明细" }).click();
  await drawer.getByRole("tab", { name: "完整指标" }).click();
  await expect(metrics.locator('[data-metric="cash_balance"]')).toContainText("未保存");
  await drawer.getByRole("button", { name: "Close", exact: true }).click();
  await expect(drawer).not.toBeVisible();
  await page.getByRole("tab", { name: "滚动回测", exact: true }).click();
  await start(page);
  await main.getByText("完整", { exact: true }).click();
  await expect(row.locator("td")).toHaveCount(12);
  await expect(row.locator('[data-metric="unrecovered_rate_pct"]')).toContainText("仅曾发生本金亏损的窗口");
  await expect(row.locator('[data-metric="best_return_pct"]')).toContainText("42.00%");
  await expect(row.locator('[data-metric="worst_return_pct"]')).toContainText("-18.00%");
  await expect(row.locator('[data-metric="mean_profit_time_pct"] .is-profit dd')).toHaveText("65.25");
  await expect(row.locator('[data-metric="mean_profit_time_pct"] .is-loss dd')).toHaveText("29.75");
  await expect(row.getByLabel("各窗口平均盈亏时间", { exact: true })).toBeVisible();
  await row.getByRole("button", { name: "查看 AAA 收益明细" }).click();
  await drawer.getByRole("tab", { name: "完整指标" }).click();
  await expect(metrics.locator('[data-metric="sustained_all_win_months"]')).toContainText("历史持续全盈利起始期限");
  await expect(metrics.locator('[data-metric="paired_outperform_rate_pct"]')).toHaveCount(0);
  expect(writes).toHaveLength(2);
});

test("曲线读取失败不阻断保存摘要，重试响应不抢走完整指标页签", async ({ page }) => {
  const writes = await setup(page);
  let reads = 0;
  let fail = true;
  let release!: () => void;
  const delayed = new Promise<void>(resolve => { release = resolve; });
  await page.route("**/api/dca-pools/jobs/*/items/AAA?**", async route => {
    reads++;
    if (fail) return route.fulfill({ status: 500, json: { detail: "曲线暂时不可读取" } });
    await delayed;
    return route.fulfill({ json: poolHistoryDetail() });
  });
  await start(page);
  await page.getByRole("button", { name: "查看 AAA 收益明细" }).click();
  const drawer = page.getByRole("dialog");
  await expect(drawer.getByRole("alert")).toContainText("曲线暂时不可读取");
  await drawer.getByRole("tab", { name: "完整指标" }).click();
  await expect(drawer.locator('[data-metric="cash_balance"]')).toContainText("500.00");
  await drawer.getByRole("tab", { name: "收益研究" }).click();
  const initialReads = reads;
  fail = false;
  await drawer.getByRole("button", { name: /^重\s*试$/ }).click();
  await drawer.getByRole("tab", { name: "完整指标" }).click();
  release();
  await expect(drawer.getByRole("tab", { name: "收益概览" })).toBeVisible();
  await expect(drawer.getByRole("tab", { name: "完整指标" })).toHaveAttribute("aria-selected", "true");
  expect(reads).toBe(initialReads + 1);
  expect(writes).toHaveLength(1);
});

test("持有期限切换后完整指标使用新窗口摘要，未完成项不读取曲线", async ({ page }) => {
  const writes = await setup(page);
  const details: string[] = [];
  page.on("request", request => { if (request.url().includes("/items/")) details.push(request.url()); });
  await page.route("**/api/dca-pools/jobs/*/results?**", route => {
    const months = Number(new URL(route.request().url()).searchParams.get("months"));
    return route.fulfill({ json: { items: [{ symbol: "AAA", name: "测试股票", currency: "USD", status: "pending", sample_count: months,
      win_rate_pct: months, reason: "等待计算", progress: 0 }], total: 1, currencies: ["USD"], counts: { pending: 1 } } });
  });
  await page.getByRole("tab", { name: "滚动回测", exact: true }).click();
  await start(page);
  const drawer = page.getByRole("dialog");
  for (const months of [24, 36]) {
    await page.getByLabel("持有月数", { exact: true }).fill(String(months));
    await expect(page.locator('.dca-pools-main:visible [data-metric="win_rate_pct"]')).toContainText(`${months}.00%`);
    await page.getByRole("button", { name: "查看 AAA 收益明细" }).click();
    await drawer.getByRole("tab", { name: "完整指标" }).click();
    await expect(drawer.locator('[data-metric="sample_count"]')).toContainText(String(months));
    await drawer.getByRole("button", { name: "Close", exact: true }).click();
    await expect(drawer).not.toBeVisible();
  }
  expect(details).toEqual([]);
  expect(writes).toHaveLength(1);
});

for (const width of [1600, 390]) {
  test(`收益明细分区、图表及记录状态在页签切换后保留 ${width}px`, async ({ page }, info) => {
    await page.setViewportSize({ width, height: 1000 });
    const errors: string[] = [];
    page.on("pageerror", error => errors.push(error.message));
    const writes = await setup(page);
    let reads = 0;
    await page.route("**/api/dca-pools/jobs/*/items/AAA?**", route => {
      reads++;
      return route.fulfill({ json: poolHistoryDetail() });
    });
    await start(page);
    await page.getByRole("button", { name: "查看 AAA 收益明细" }).click();
    const drawer = page.getByRole("dialog");
    await expect(drawer.getByRole("tab", { name: "收益概览" })).toHaveAttribute("aria-selected", "true");
    await expect(drawer.getByLabel("期末表现")).toContainText("18.00%");
    await expect(drawer.getByLabel("期末表现")).toContainText("27,140.00");
    const chart = drawer.getByRole("region", { name: "定投收益曲线", exact: true });
    await expect(chart.locator("canvas")).toBeVisible();
    expect((await chart.boundingBox())!.y).toBeLessThan(width > 620 ? 450 : 620);
    await chart.getByText("资金与资产", { exact: true }).click();
    const detailReads = reads;
    await page.screenshot({ path: info.outputPath(`detail-overview-${width}.png`) });
    await drawer.getByRole("tab", { name: "区间极值" }).click();
    const extrema = drawer.getByRole("region", { name: "区间关键时刻" });
    await expect(extrema.getByRole("article", { name: "最高累计收益率" })).toContainText("18.00%");
    await expect(extrema.getByRole("article", { name: "最低累计收益金额" })).toContainText("-60.00");
    const drawdown = extrema.getByRole("article", { name: "最大净值回撤过程" });
    await expect(drawdown).toContainText("2026-01-08");
    expect(Math.abs((await drawdown.boundingBox())!.width - (await extrema.boundingBox())!.width)).toBeLessThan(2);
    await drawer.getByRole("tab", { name: "执行记录", exact: true }).click();
    const records = drawer.getByRole("region", { name: "定投执行记录" });
    await records.getByText("模拟买入 23", { exact: true }).click();
    await records.locator('.ant-pagination-item[title="2"]').click();
    const row = records.locator('tr[data-row-key="14"]');
    await row.locator(".ant-table-row-expand-icon").click();
    await expect(records.getByText("第 14 期 · 这次买入说明")).toBeVisible();
    await drawer.getByRole("tab", { name: "收益概览" }).click();
    await expect(chart.getByRole("radio", { name: "资金与资产" })).toBeChecked();
    await expect(chart.locator("canvas")).toBeVisible();
    await drawer.getByRole("tab", { name: "执行记录", exact: true }).click();
    await expect(records.getByRole("radio", { name: "模拟买入 23" })).toBeChecked();
    await expect(records.locator(".ant-pagination-item-active")).toHaveAttribute("title", "2");
    await expect(records.getByText("第 14 期 · 这次买入说明")).toBeVisible();
    await records.getByText("跳过买入 1", { exact: true }).click();
    await expect(records.locator('tr[data-row-key="1"]')).toContainText("当前没有可用参考数据");
    const body = await drawer.locator(".ant-drawer-body").evaluate(node => ({ scroll: node.scrollWidth, client: node.clientWidth }));
    expect(body.scroll).toBeLessThanOrEqual(body.client);
    await page.screenshot({ path: info.outputPath(`detail-records-${width}.png`) });
    expect(reads).toBe(detailReads);
    expect(writes).toHaveLength(1);
    await drawer.getByRole("button", { name: "Close", exact: true }).click();
    await expect(drawer).not.toBeVisible();
    expect(errors).toEqual([]);
  });
}

test("胜率明细可切换走势与极值，并保留窗口选择", async ({ page }) => {
  const writes = await setup(page);
  const high = poolHistoryDetail().result.performance_summary.highest_return;
  const extreme = { value: 18, point: high, window: { start_date: "2024-01-24", end_date: "2026-01-24", return_pct: 18, profit: 4140, invested_amount: 23000, buy_count: 23 } };
  await page.route("**/api/dca-pools/jobs/*/items/AAA?**", route => route.fulfill({ json: {
    symbol: "AAA", currency: "USD", data_start_date: "2024-01-02", data_end_date: "2026-10-27",
    duration_rows: [{ months: 24, strategies: [{ strategy: "fixed", sample_count: 30, win_rate_pct: 70,
      extrema: { terminal: { highest_return: extreme }, path: {} } }] }],
  } }));
  await page.getByRole("tab", { name: "滚动回测", exact: true }).click();
  await start(page);
  await page.getByRole("button", { name: "查看 AAA 收益明细" }).click();
  const drawer = page.getByRole("dialog");
  await expect(drawer.getByRole("tab", { name: "回本与胜率" })).toHaveAttribute("aria-selected", "true");
  await expect(drawer.locator("canvas").first()).toBeVisible();
  await expect(drawer.getByRole("tab", { name: "执行记录" })).toHaveCount(0);
  await drawer.getByRole("tab", { name: "区间极值" }).click();
  await drawer.getByRole("button", { name: "查看期末最高收益率窗口明细" }).click();
  await expect(drawer.getByRole("alert")).toContainText("期末最高收益率：2024-01-24 — 2026-01-24");
  await expect(drawer.getByRole("alert")).toContainText("期末收益率 18.00%；投入 23,000.00 USD");
  await drawer.getByRole("tab", { name: "回本与胜率" }).click();
  await drawer.getByRole("tab", { name: "区间极值" }).click();
  await expect(drawer.getByRole("alert")).toContainText("期末最高收益率");
  expect(writes).toHaveLength(1);
});

test("全列服务端排序可反复切换，重置分页且币种筛选不重置金额排序", async ({ page }) => {
  await page.setViewportSize({ width: 2560, height: 1100 });
  const writes = await setup(page);
  // 只模拟返回分页数据；排序与页码必须由控件传给服务端，不在浏览器本地排序。
  await page.route("**/api/dca-pools/jobs/*/results?**", route => route.fulfill({ json: {
    items: [{ symbol: "AAA", name: "测试股票", currency: "USD", status: "succeeded", progress: 100,
      data_start_date: "2024-01-02", data_end_date: "2026-10-27", profit: 1500, invested_amount: 10000,
      final_value: 11500, supplemental_contributions: 0, return_pct: 15, win_rate_pct: 70, sample_count: 30 }],
    total: 41, currencies: ["HKD", "USD"], counts: { succeeded: 41 },
  } }));
  await start(page);
  const main = page.locator(".dca-pools-main:visible");
  await main.getByText("完整", { exact: true }).click();
  const waitResults = (params: Record<string, string>) => page.waitForRequest(request => {
    const url = new URL(request.url());
    return url.pathname.endsWith("/results") && Object.entries(params).every(([key, value]) => url.searchParams.get(key) === value);
  });
  async function sortColumn(title: string, key: string, descending: boolean) {
    const header = main.getByRole("columnheader").filter({ hasText: title });
    if (!await header.count()) {
      const request = waitResults({ sort: key, page: "1" });
      await main.getByLabel("更多指标排序", { exact: true }).fill(title);
      await page.locator(".ant-select-dropdown:visible").getByText(title, { exact: true }).click();
      await request;
    }
    if (await header.getAttribute("aria-sort") !== (descending ? "descending" : "ascending")) {
      const request = waitResults({ sort: key, descending: String(descending), page: "1" });
      await header.click();
      await request;
    }
    await expect(header).toHaveAttribute("aria-sort", descending ? "descending" : "ascending");
  }
  const secondPage = waitResults({ page: "2" });
  await main.locator(".ant-pagination-item-2").click();
  await secondPage;
  await sortColumn("累计收益率", "return_pct", false);
  await expect(main.locator(".ant-pagination-item-1")).toHaveClass(/ant-pagination-item-active/);
  for (const [title, key] of [["累计投入", "invested_amount"], ["额外补资", "supplemental_contributions"],
    ["期末总资产", "final_value"], ["期末盈亏", "profit"]]) {
    await sortColumn(title, key, true);
  }
  for (const descending of [false, true, false]) await sortColumn("期末盈亏", "profit", descending);
  await expect(main.getByRole("note")).toContainText("按原币数值排序 · 未换汇");
  for (const [label, currency] of [["USD", "USD"], ["全部币种", ""]]) {
    const request = waitResults({ currency, sort: "profit", descending: "false" });
    await main.getByLabel("结果币种", { exact: true }).click();
    await page.locator(".ant-select-dropdown:visible").getByText(label, { exact: true }).click();
    await request;
    if (currency) await expect(main.getByRole("note")).toHaveCount(0);
    else await expect(main.getByRole("note")).toBeVisible();
  }
  for (const [title, key] of [["有效区间", "data_start_date"], ["明细", "status"],
    ["最高收益率", "highest_return"], ["最低收益率", "lowest_return"], ["盈亏时间（天） · 自然日", "profit_time_pct"]]) {
    await sortColumn(title, key, true);
    await sortColumn(title, key, false);
  }
  await page.getByRole("tab", { name: "滚动回测", exact: true }).click();
  await start(page);
  await main.getByText("完整", { exact: true }).click();
  await sortColumn("胜率", "win_rate_pct", false);
  for (const [title, key] of [["历史起始日期", "data_start_date"], ["明细", "status"], ["历史首次全盈利期限", "first_all_win_months"],
    ["最好到期收益率", "best_return_pct"], ["最差到期收益率", "worst_return_pct"], ["盈亏时间（天） · 窗口均值", "mean_profit_time_pct"]]) {
    await sortColumn(title, key, true);
    await sortColumn(title, key, false);
  }
  expect(writes).toHaveLength(2);
});

test("任务栏数量随当前持有期限更新，保留全池统计口径", async ({ page }) => {
  const writes = await setup(page);
  await page.getByRole("tab", { name: "滚动回测", exact: true }).click();
  await start(page);
  const counts = page.getByRole("group", { name: "当前口径的结果统计" });
  await expect(counts).toContainText("已完成 1");
  await page.route("**/api/dca-pools/jobs/*/results?**", route => {
    if (new URL(route.request().url()).searchParams.get("months") !== "36") return route.fallback();
    return route.fulfill({ json: {
      items: ["AAA", "NEW"].map(symbol => ({ symbol, name: "历史不足", currency: "USD", status: "insufficient", reason: "没有持满 36 个月的有效样本。", progress: 100 })),
      total: 2, currencies: ["USD"], counts: { succeeded: 0, insufficient: 2 },
    } });
  });
  await page.getByLabel("持有月数", { exact: true }).fill("36");
  await expect(counts).toContainText("已完成 0");
  await expect(counts).toContainText("数据不足 2");
  await expect(page.locator('.dca-pools-main:visible tr[data-row-key="AAA"]')).toContainText("数据不足");
  expect(writes).toHaveLength(1);
});

test("新增资金与风险指标可搜索排序、反向排序且不触发重算", async ({ page }) => {
  const writes = await setup(page);
  await start(page);
  const main = page.locator(".dca-pools-main:visible");
  const waitSort = (sort: string, descending: boolean) => page.waitForRequest(request => {
    const url = new URL(request.url());
    return url.pathname.endsWith("/results") && url.searchParams.get("sort") === sort && url.searchParams.get("descending") === String(descending);
  });
  async function choose(label: string, key: string, descending: boolean) {
    const request = waitSort(key, descending);
    const select = main.getByLabel("更多指标排序", { exact: true });
    await select.fill(label);
    await page.locator(".ant-select-dropdown:visible").getByText(label, { exact: true }).click();
    await request;
  }
  await choose("现金余额", "cash_balance", true);
  await expect(main.getByRole("note")).toContainText("按原币数值排序");
  await expect(main.locator('tr[data-row-key="AAA"] td')).toHaveCount(8);
  const ascending = waitSort("cash_balance", false);
  await main.getByRole("button", { name: "切换为升序" }).click();
  await ascending;
  await expect(main.getByRole("columnheader", { name: "现金余额", exact: true })).toHaveAttribute("aria-sort", "ascending");
  await choose("首亏后回本", "first_recovery_days", false);
  await expect(main.getByRole("note")).toHaveCount(0);
  await page.getByRole("tab", { name: "滚动回测", exact: true }).click();
  await start(page);
  await choose("净值回撤 P90", "drawdown_p90", true);
  await expect(main.getByRole("columnheader", { name: "净值回撤 P90", exact: true })).toHaveAttribute("aria-sort", "descending");
  await choose("平均盈利时间", "mean_profit_time_pct", true);
  await expect(main.getByRole("columnheader", { name: "盈亏时间（天） · 窗口均值", exact: true })).toHaveAttribute("aria-sort", "descending");
  await main.getByLabel("对比策略", { exact: true }).getByText("支付宝均线", { exact: true }).click();
  await choose("跑赢常规", "paired_outperform_rate_pct", true);
  await expect(main.locator('tr[data-row-key="AAA"] td')).toHaveCount(8);
  const pairedAscending = waitSort("paired_outperform_rate_pct", false);
  await main.getByRole("button", { name: "切换为升序" }).click();
  await pairedAscending;
  const resetSort = waitSort("win_rate_pct", true);
  await main.getByLabel("对比策略", { exact: true }).getByText("常规定投", { exact: true }).click();
  await resetSort;
  await expect(main.locator('tr[data-row-key="AAA"] td')).toHaveCount(7);
  await expect(main.getByRole("columnheader", { name: "历史到期胜率", exact: true })).toHaveAttribute("aria-sort", "descending");
  expect(writes).toHaveLength(2);
});
