import { expect, test, type Page, type Locator } from "@playwright/test";
import { registerWorkbenchMocks } from "./workbench-fixtures";
import { registerRollingMocks, rollingFixture } from "./dca-rolling-fixtures";
import { DEFAULT_DCA_PARAMETERS } from "../../src/components/market-data/dca-settings-form";
import type { DcaPerformanceSummary, DcaTransaction } from "../../src/lib/api-types/dca";
import type { ScenarioContext, ScenarioRequest, ScenarioResponse } from "../../src/lib/dca-scenarios";

type KlineDataMockOptions = {
  longHistory?: boolean;
  withMinuteBars?: boolean;
};

test("大屏标题单击与跨面板切换保留展开状态，双击才收回", async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 1000 });
  await registerWorkbenchMocks(page);
  await registerKlineDataMocks(page, { longHistory: true });
  await registerScenarioMocks(page);
  await registerRollingMocks(page, { cached: true });
  await page.goto("/market-data/kline?symbol=510300.SS&benchmark_symbol=510300.SS&interval=1d&signal_key=ema_cross_20_100");
  const tabs = page.getByRole("tablist", { name: "研究面板", exact: true });
  const drawerMotions: string[] = [];
  await page.exposeFunction("recordReadingDrawerMotion", (event: string) => drawerMotions.push(event));
  await page.evaluate(() => {
    for (const type of ["animationstart", "transitionrun"]) {
      document.addEventListener(type, event => {
        if (event.target instanceof Element && event.target.matches(".kline-data-drawer.is-reading .ant-drawer-content-wrapper, .kline-data-drawer.is-reading .ant-drawer-mask")) {
          void (window as unknown as { recordReadingDrawerMotion: (type: string) => Promise<void> }).recordReadingDrawerMotion(type);
        }
      }, true);
    }
  });
  await tabs.getByRole("tab", { name: "研究数据", exact: true }).dblclick();
  for (const label of ["研究数据", "历史定投", "定投胜率", "持仓模拟", "研究数据", "持仓模拟", "历史定投", "研究数据"]) {
    await tabs.getByRole("tab", { name: label, exact: true }).click();
    await expect(tabs.getByRole("tab", { selected: true })).toHaveText(label);
    const panel = label === "研究数据" ? page.getByRole("dialog", { name: label, exact: true }) : page.locator(".dca-research-panel");
    await expect(panel).toBeVisible();
    await expect.poll(async () => (await panel.boundingBox())!.width).toBeGreaterThan(1100);
  }
  await tabs.getByRole("tab", { selected: true }).dblclick();
  await expect.poll(async () => (await page.getByLabel("信号数据面板", { exact: true }).boundingBox())!.width).toBe(520);
  expect(drawerMotions).toEqual([]);
});

for (const width of [1600, 390]) {
  test(`定投卡片区分期末金额与历史高低点 ${width}px`, async ({ page }, testInfo) => {
    await page.setViewportSize({ width, height: 1000 });
    await registerWorkbenchMocks(page);
    await registerKlineDataMocks(page, { longHistory: true });
    await page.route("**/api/market-data/dca-comparison", async route => {
      const data = dcaResponse(route.request().postDataJSON());
      await route.fulfill({ json: { ...data, strategies: data.strategies.map(row => ({ ...row,
        profit: row.strategy === "fixed" ? 7561.82 : -9197.03, invested_amount: 107565,
        return_pct: row.strategy === "fixed" ? 7.03 : -8.55, xirr_pct: row.strategy === "fixed" ? 4.56 : -5.72,
        performance_summary: { highest_return: { date: "2026-06-22", return_pct: 32.01, profit: 30452.20, invested_amount: 95133.4 },
          lowest_return: { date: "2024-09-13", return_pct: -6.76, profit: -2184.30, invested_amount: 32312.13 },
          highest_profit: { date: "2026-06-22", return_pct: 32.01, profit: 30452.20, invested_amount: 95133.4 },
          lowest_profit: { date: "2024-09-13", return_pct: -6.76, profit: -2184.30, invested_amount: 32312.13 }, max_drawdown: null },
      })) } });
    });
    await page.goto("/market-data/kline?symbol=1810.HK&interval=1d");
    await openSummaryOnCompactScreen(page);
    const summary = page.getByRole("region", { name: "定投收益对比", exact: true });
    await expect(summary.getByRole("group", { name: "常规定投期末盈亏", exact: true })).toContainText("+7,561.82");
    await expect(summary.getByRole("group", { name: "支付宝均线期末盈亏", exact: true })).toContainText("-9,197.03");
    await expect(summary.getByRole("group", { name: "常规定投累计投入本金", exact: true })).toContainText("107,565.00");
    const extrema = summary.getByLabel("区间收益率极值");
    await expect(extrema.first()).not.toContainText("当时本金");
    await expect(extrema.first()).toContainText("当时盈亏 30,452.20");
    await expect(extrema.first()).toContainText("-2,184.30");
    await expect(extrema.first()).toContainText("2026-06-22");
    await expect(extrema.first()).toBeVisible();
    await expect(summary.locator("details")).toHaveCount(0);
    await summary.screenshot({ path: testInfo.outputPath(`comparison-${width}.png`) });
    if (width > 1180) {
      await page.getByRole("tablist", { name: "研究面板", exact: true }).getByRole("tab", { selected: true }).dblclick();
      await expect(extrema.first()).toContainText("当时本金 95,133.40");
      await expect(summary.getByRole("button", { name: /展开|收起/ })).toHaveCount(0);
      await summary.screenshot({ path: testInfo.outputPath("comparison-expanded.png") });
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
  });
}

for (const width of [1600, 390]) {
  test(`四面板精简文案保留数据并按需展开说明 ${width}px`, async ({ page }, testInfo) => {
    await page.setViewportSize({ width, height: 1000 });
    await registerWorkbenchMocks(page);
    await registerKlineDataMocks(page, { longHistory: true });
    await registerRollingMocks(page, { cached: true });
    await registerScenarioMocks(page);
    const errors: string[] = [];
    page.on("pageerror", error => errors.push(error.message));
    const disclosure = async (scope: Locator, text: string, title = "计算说明") => {
      const block = scope.locator("details:visible").filter({ has: page.locator("summary").getByText(title, { exact: true }), hasText: text }).first();
      const explanation = block.locator("p").filter({ hasText: text }).first();
      await expect(block).toBeVisible();
      await expect(block).not.toHaveAttribute("open");
      await expect(explanation).toBeHidden();
      await block.locator("summary").focus();
      await page.keyboard.press("Enter");
      await expect(explanation).toBeVisible();
      await page.keyboard.press("Space");
      await expect(explanation).toBeHidden();
    };
    const capture = async (name: string) => {
      await page.locator(".dca-research-body:visible").evaluateAll(nodes => nodes.forEach(node => { node.scrollTop = 0; }));
      await page.mouse.move(0, 0);
      await page.screenshot({ path: testInfo.outputPath(`copy-${name}-${width}.png`), animations: "disabled" });
    };
    await page.goto("/market-data/kline?symbol=1810.HK&interval=1d");
    await openSummaryOnCompactScreen(page);
    const summary = page.getByRole("region", { name: "定投收益对比", exact: true });
    await expect(summary.getByLabel("定投数量口径")).toContainText("本金因策略而异");
    await expect(summary.locator(".kline-dca-summary > div")).toHaveCount(4);
    await capture("data");
    await summary.getByRole("button", { name: "打开定投分析", exact: true }).click();
    const panel = page.locator(".dca-research-panel");
    const navigation = panel.locator(".dca-research-navigation");
    const tab = async (name: string) => { await navigation.getByRole("tab", { name, exact: true }).click(); };
    const interval = panel.getByRole("region", { name: "当前区间盈亏时间", exact: true });
    await expect(interval.getByRole("heading", { name: "区间盈亏时间", exact: true })).toBeVisible();
    await expect(interval.getByRole("img")).toHaveCount(4);
    await disclosure(interval, "休市沿用");
    await capture("history");
    await tab("资金与亏损");
    await disclosure(panel.getByLabel("资金需求与亏损经历"), "平均资金占用＝");
    await tab("三模式对照");
    await disclosure(panel.getByLabel("三模式同屏对照"), "同一行情");
    await tab("执行记录");
    await expect(panel.getByRole("tabpanel", { name: "执行记录", exact: true })).toContainText("模拟买入");
    await disclosure(panel.getByRole("tabpanel", { name: "执行记录", exact: true }), "自动补足资金");
    await tab("每日资产");
    await disclosure(panel.getByRole("region", { name: "定投收益曲线", exact: true }), "含现金的总资产");
    await tab("投入与规则");
    await disclosure(panel.getByRole("region", { name: "金额与成交规则", exact: true }), "每期按策略建议");
    await tab("参数设置");
    const form = panel.getByRole("form", { name: "定投参数设置", exact: true });
    await disclosure(form, "费用＝max");
    await form.getByLabel("基准金额方式", { exact: true }).selectOption("custom");
    await form.getByLabel("每期基准金额", { exact: true }).fill("0");
    await expect(form.getByRole("alert")).toContainText("基准金额须为");
    await form.getByLabel("每期基准金额", { exact: true }).fill("700");
    await capture("settings");
    await tab("收益概览");
    await expect(panel.getByRole("alert")).toContainText("参数未应用，显示上次结果");
    await openMode(page, "定投胜率");
    const study = page.getByTestId("dca-rolling-study");
    await expect(study.locator(".dca-rolling-cards article")).toHaveCount(4);
    await expect(study).toContainText("历史胜率不代表未来表现");
    await disclosure(study, "跑赢比例按同起点", "计算说明与参数");
    await disclosure(study.getByLabel("持有过程中的盈亏时间", { exact: true }), "按自然日统计");
    await study.locator(".dca-rolling-duration").scrollIntoViewIfNeeded();
    await capture("rolling");
    if (width > 1180) {
      await panel.locator(".kline-panel-tabs").getByRole("tab", { selected: true }).dblclick();
      await expect(panel).toHaveClass(/is-expanded/);
      await capture("rolling-expanded");
      await panel.locator(".kline-panel-tabs").getByRole("tab", { selected: true }).dblclick();
    }
    await openMode(page, "持仓模拟");
    await panel.getByLabel("当前持仓总成本（含已付买入费用）", { exact: true }).fill("120000");
    await panel.getByLabel("当前持股数量", { exact: true }).fill("1000");
    await disclosure(panel.locator(".dca-scenario-settings"), "持仓成本只用于", "模型与计算说明");
    await panel.getByRole("button", { name: "开始情景模拟", exact: true }).click();
    await expect(panel.getByRole("heading", { name: "当前路径收益 · HKD", exact: true })).toBeVisible();
    await expect(panel.getByLabel("所选路径期末收益")).toBeVisible();
    await capture("scenario");
    await tab("每日资产");
    await disclosure(panel.getByRole("tabpanel", { name: "每日资产", exact: true }), "未来收益率分母");
    await tab("投入与规则");
    await disclosure(panel.getByRole("tabpanel", { name: "投入与规则", exact: true }), "期末资产 E", "模型与计算说明");
    await tab("情景分布");
    await expect(panel.getByText("模拟比例不代表市场概率", { exact: true })).toBeVisible();
    await disclosure(panel.getByRole("tabpanel", { name: "情景分布", exact: true }), "差额逐路径配对");
    await panel.locator(".dca-scenario-cards").scrollIntoViewIfNeeded();
    await capture("distribution");
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    expect(errors).toEqual([]);
  });
}

for (const width of [1600, 390]) {
  test(`定投胜率三年期末与过程极值可追溯并保留阅读状态 ${width}px`, async ({ page }, testInfo) => {
    await page.setViewportSize({ width, height: 1000 });
    await registerWorkbenchMocks(page);
    await registerKlineDataMocks(page, { longHistory: true });
    const rolling = await registerRollingMocks(page, { cached: true });
    const reads: Record<string, unknown>[] = [];
    await page.route("**/api/market-data/dca-details", async route => {
      const body = route.request().postDataJSON();
      reads.push(body);
      const data = dcaDetailsResponse(body);
      const high = { date: body.start_date, return_pct: 40, profit: 4000, invested_amount: 10000 };
      const low = { date: body.end_date, return_pct: -10, profit: -2000, invested_amount: 20000 };
      await route.fulfill({ json: { ...data, result: { ...data.result, performance_summary: {
        highest_return: high, lowest_return: low, highest_profit: high, lowest_profit: low,
        max_drawdown: { drawdown_pct: 50, peak_date: body.start_date, trough_date: body.end_date, recovery_date: null },
      } } } });
    });
    await page.goto("/market-data/kline?symbol=1810.HK&interval=1d");
    await openMode(page, "定投胜率");
    const panel = page.locator(".dca-research-panel");
    const study = page.getByTestId("dca-rolling-study");
    await expect(study.locator(".dca-rolling-cards article")).toHaveCount(4);
    await expect(study.getByRole("region", { name: "当前区间盈亏时间", exact: true })).toHaveCount(0);
    await study.getByRole("combobox", { name: "定投胜率持有期限" }).fill("36个月");
    await page.locator(".ant-select-item-option-content").getByText("3年（36个月）", { exact: true }).click();
    const extrema = study.getByRole("region", { name: "所选期限关键时刻", exact: true });
    await expect(extrema).toContainText("持有3年 · 关键时刻");
    await expect(extrema.getByRole("article", { name: "期末最高收益率", exact: true })).toContainText("32.00%");
    await expect(extrema.getByRole("article", { name: "途中最高收益率", exact: true })).toContainText("63.00%");
    await expect(extrema.getByRole("article", { name: "期末最高收益金额", exact: true })).toContainText("5,000.00");
    await expect(extrema.getByRole("article", { name: "途中最高收益金额", exact: true })).toContainText("9,000.00");
    await extrema.getByRole("article", { name: "期末最高收益率", exact: true }).scrollIntoViewIfNeeded();
    await page.screenshot({ path: testInfo.outputPath(`rolling-extrema-terminal-${width}.png`), animations: "disabled" });
    const card = extrema.getByRole("article", { name: "途中最高收益率", exact: true });
    await card.scrollIntoViewIfNeeded();
    const before = await panel.locator(".dca-research-body").evaluate(node => node.scrollTop);
    await card.getByRole("button", { name: "查看途中最高收益率窗口明细", exact: true }).click();
    await expect(study.getByRole("region", { name: "胜率窗口明细", exact: true })).toContainText("途中最高收益率");
    await expect(study.getByRole("region", { name: "区间关键时刻", exact: true })).toContainText("40.00%");
    expect(reads.at(-1)).toMatchObject({ start_date: "2015-01-02", end_date: "2018-01-02", strategy: "fixed" });
    await expect.poll(() => panel.locator(".dca-research-body").evaluate(node => node.scrollTop)).toBe(0);
    await study.getByRole("button", { name: "返回胜率结果", exact: true }).click();
    await expect(extrema).toContainText("持有3年 · 关键时刻");
    await expect.poll(async () => Math.abs(await panel.locator(".dca-research-body").evaluate(node => node.scrollTop) - before)).toBeLessThanOrEqual(2);
    await extrema.locator("summary").getByText("四算法极值对照 · 3年", { exact: true }).click();
    await expect(extrema.locator("tbody tr")).toHaveCount(4);
    await study.locator(".dca-rolling-cards").getByRole("button", { name: "支付宝均线", exact: true }).click();
    await expect(extrema.getByRole("article", { name: "途中最高收益率", exact: true })).toContainText("64.00%");
    await extrema.getByRole("article", { name: "途中最高收益率", exact: true }).scrollIntoViewIfNeeded();
    await page.screenshot({ path: testInfo.outputPath(`rolling-extrema-path-${width}.png`), animations: "disabled" });
    if (width > 1180) {
      await panel.locator(".kline-panel-tabs").getByRole("tab", { selected: true }).dblclick();
      await expect(extrema.locator(".dca-performance-grid").first()).toHaveCSS("grid-template-columns", /\d.* \d.* \d.* \d/);
      await extrema.getByRole("article", { name: "期末最高收益率", exact: true }).scrollIntoViewIfNeeded();
      await page.screenshot({ path: testInfo.outputPath("rolling-extrema-expanded.png"), animations: "disabled" });
    }
    expect(rolling.runs).toHaveLength(0);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
  });
}

for (const width of [1600, 390]) {
  test(`研究二级导航直接切换内容并保留阅读与草稿 ${width}px`, async ({ page }, testInfo) => {
    await page.setViewportSize({ width, height: 1000 });
    await registerWorkbenchMocks(page);
    await registerKlineDataMocks(page, { longHistory: true });
    await registerScenarioMocks(page);
    await registerRollingMocks(page, { cached: true });
    await page.goto("/market-data/kline?symbol=1810.HK&interval=1d");
    const panel = page.locator(".dca-research-panel");
    const navigation = panel.locator(".dca-research-navigation");
    const capture = async (mode: string) => {
      await page.mouse.move(0, 0);
      await expect(page.getByRole("tooltip")).toBeHidden();
      await expect(navigation).not.toContainText("1810.HK");
      await expect(navigation.getByRole("tab", { selected: true })).toHaveCount(1);
      await expect(panel.getByRole("radio", { name: "查看数据", exact: true })).toHaveCount(0);
      await expect(panel.locator(".ant-tabs-nav")).toHaveCount(0);
      for (const tab of await navigation.getByRole("tab").all()) await expect(tab).toBeInViewport();
      expect((await navigation.boundingBox())!.height).toBeLessThanOrEqual(width > 1180 ? 38 : 68);
      await page.screenshot({ path: testInfo.outputPath(`content-navigation-${mode}-${width}.png`), animations: "disabled" });
    };
    await openMode(page, "历史定投");
    await expect(panel.getByLabel("常规定投收益汇总")).toContainText("12.50%");
    await expect(navigation.getByRole("tab")).toHaveText(["收益概览", "资金与亏损", "三模式对照", "执行记录", "每日资产", "投入与规则", "参数设置"]);
    await capture("history");
    await navigation.getByRole("tab", { name: "执行记录", exact: true }).click();
    await expect(panel.getByRole("tabpanel", { name: "执行记录", exact: true })).toContainText("模拟买入");
    await researchView(panel, "参数设置").click();
    await panel.getByLabel("定投方式", { exact: true }).selectOption("quantity");
    await panel.getByLabel("基准数量方式", { exact: true }).selectOption("custom");
    await panel.getByLabel("每期基准股数（股／份）", { exact: true }).fill("43210");
    await researchView(panel, "查看数据").click();
    await expect(navigation.getByRole("tab", { name: "执行记录", exact: true })).toHaveAttribute("aria-selected", "true");
    await researchView(panel, "参数设置").click();
    await expect(panel.getByLabel("每期基准股数（股／份）", { exact: true })).toHaveValue("43210");
    await openMode(page, "定投胜率");
    await expect(panel.locator(".dca-rolling-cards article")).toHaveCount(4);
    await expect(navigation.getByRole("tab")).toHaveText(["胜率概览", "参数设置"]);
    await capture("rolling");
    await researchView(panel, "参数设置").click();
    await expect(panel.getByRole("region", { name: "当前K线选区的定投体验", exact: true })).toBeHidden();
    await navigation.getByRole("tab", { name: "胜率概览", exact: true }).click();
    await expect(panel.locator(".dca-rolling-cards article")).toHaveCount(4);
    await openMode(page, "持仓模拟");
    await expect(navigation.getByRole("tab")).toHaveText(["收益概览", "执行记录", "每日资产", "投入与规则", "情景分布", "参数设置"]);
    await expect(navigation.getByRole("tab", { name: "情景分布", exact: true })).toBeDisabled();
    await panel.getByLabel("当前持仓总成本（含已付买入费用）", { exact: true }).fill("120000");
    await panel.getByLabel("当前持股数量", { exact: true }).fill("1000");
    await capture("scenario-settings");
    await panel.getByRole("button", { name: "开始情景模拟", exact: true }).click();
    await expect(navigation.getByRole("tab", { name: "收益概览", exact: true })).toHaveAttribute("aria-selected", "true");
    await navigation.getByRole("tab", { name: "情景分布", exact: true }).click();
    await expect(panel.locator(".dca-scenario-cards button")).toHaveCount(4);
    await capture("scenario-results");
    await navigation.getByRole("tab", { name: "情景分布", exact: true }).focus();
    await page.keyboard.press("End");
    await expect(researchView(panel, "参数设置")).toHaveAttribute("aria-selected", "true");
    await researchView(panel, "查看数据").click();
    await expect(navigation.getByRole("tab", { name: "情景分布", exact: true })).toHaveAttribute("aria-selected", "true");
    if (width > 1180) {
      await panel.locator(".kline-panel-tabs").getByRole("tab", { selected: true }).dblclick();
      await capture("scenario-expanded");
    }
  });
}

for (const width of [1600, 390]) {
  test(`四面板顶部标题与双击阅读 ${width}px`, async ({ page }, testInfo) => {
    await page.setViewportSize({ width, height: 1000 });
    await registerWorkbenchMocks(page);
    await registerKlineDataMocks(page, { longHistory: true });
    await registerScenarioMocks(page);
    await registerRollingMocks(page, { cached: true });
    await page.goto("/market-data/kline?symbol=1810.HK&interval=1d&signal_key=ema_cross_20_100");
    await openSummaryOnCompactScreen(page);
    for (const [key, label] of [["data", "研究数据"], ["history", "历史定投"], ["rolling", "定投胜率"], ["scenario", "持仓模拟"]]) {
      if (key === "history" && width <= 1180) {
        await page.getByRole("region", { name: "定投收益对比", exact: true }).getByRole("button", { name: "打开定投分析", exact: true }).click();
      } else await selectPanel(page, label);
      if (key === "data") await expect(page.getByLabel("可视区间表现", { exact: true })).toContainText("+10.00%");
      if (key === "history") await expect(page.getByLabel("常规定投收益汇总")).toContainText("12.50%");
      if (key === "rolling") await expect(page.locator(".dca-rolling-cards article")).toHaveCount(4);
      if (key === "scenario") await expect(page.locator(".dca-scenario-settings")).toContainText("估值 2026-10-21");
      const tabs = page.getByRole("tablist", { name: "研究面板", exact: true });
      await expect(tabs).toHaveCount(1);
      const active = tabs.getByRole("tab", { selected: true });
      await expect(active).toHaveText(label);
      await expect(page.getByRole("button", { name: "大屏阅读", exact: true })).toHaveCount(0);
      const boxes = await tabs.getByRole("tab").evaluateAll(nodes => nodes.map(node => {
        const box = node.getBoundingClientRect(); return { x: box.x, y: box.y, right: box.right };
      }));
      expect(Math.max(...boxes.map(box => box.y)) - Math.min(...boxes.map(box => box.y))).toBeLessThanOrEqual(1);
      expect(boxes[0].x).toBeGreaterThanOrEqual(0);
      expect(boxes[3].right).toBeLessThanOrEqual(width);
      await page.screenshot({ path: testInfo.outputPath(`header-${key}-${width}.png`), animations: "disabled" });
      if (width > 1180) {
        await active.hover();
        await expect(page.getByRole("tooltip")).toContainText(`${label} · 双击标题栏放大阅读`);
        await active.dblclick();
        const enlarged = key === "data" ? page.getByRole("dialog", { name: "研究数据", exact: true }) : page.locator(".dca-research-panel");
        await expect.poll(async () => (await enlarged.boundingBox())!.width).toBeGreaterThan(1100);
        if (key === "data") {
          const sections = await enlarged.evaluate(node => {
            const overview = node.querySelector(".kline-side-panel-signal-overview")!.getBoundingClientRect();
            const comparison = node.querySelector(".kline-side-panel-dca")!.getBoundingClientRect();
            return { stacked: overview.bottom <= comparison.y, aligned: Math.abs(overview.x - comparison.x) <= 1, sameWidth: Math.abs(overview.width - comparison.width) <= 1 };
          });
          expect(sections).toEqual({ stacked: true, aligned: true, sameWidth: true });
          await expect(enlarged.getByLabel("可视区间表现", { exact: true })).toContainText("+10.00%");
        }
        await page.mouse.move(0, 0);
        await expect(page.getByRole("tooltip")).toBeHidden();
        await page.screenshot({ path: testInfo.outputPath(`header-${key}-expanded.png`), animations: "disabled" });
        await tabs.getByRole("tab", { selected: true }).dblclick();
        const side = key === "data" ? page.getByLabel("信号数据面板", { exact: true }) : page.locator(".dca-research-panel");
        await expect.poll(async () => (await side.boundingBox())!.width).toBe(520);
        await tabs.getByRole("tab", { selected: true }).focus();
        await page.keyboard.press("Alt+Enter");
        await expect.poll(async () => (await enlarged.boundingBox())!.width).toBeGreaterThan(1100);
        await tabs.getByRole("tab", { selected: true }).dblclick();
      } else {
        await expect(active).not.toHaveAttribute("aria-keyshortcuts", "Alt+Enter");
        const close = key === "data" ? page.getByRole("button", { name: "Close", exact: true }) : page.getByRole("button", { name: "返回图表", exact: true });
        await expect(close).toBeInViewport();
      }
    }
  });
}

for (const width of [1600, 390]) {
  test(`持仓模拟参数面板卡片留白与表单对齐 ${width}px`, async ({ page }, testInfo) => {
    await page.setViewportSize({ width, height: 1000 });
    await registerWorkbenchMocks(page);
    await registerKlineDataMocks(page, { longHistory: true });
    await registerScenarioMocks(page);
    await page.goto("/market-data/kline?symbol=1810.HK&interval=1d");
    await openSummaryOnCompactScreen(page);
    await page.getByRole("region", { name: "定投收益对比", exact: true }).getByRole("button", { name: "打开定投分析", exact: true }).click();
    await openMode(page, "持仓模拟");
    const panel = page.locator(".dca-research-panel");
    const settings = panel.locator(".dca-scenario-settings");
    await expect(settings).toBeVisible();
    const first = settings.locator(".dca-scenario-inputs > section").first();
    const second = settings.locator(".dca-scenario-inputs > section").last();
    const cost = panel.getByLabel("当前持仓总成本（含已付买入费用）", { exact: true });
    const units = panel.getByLabel("当前持股数量", { exact: true });
    await expect(cost).toBeVisible();
    const layout = await first.evaluate(node => ({ padding: parseFloat(getComputedStyle(node).paddingLeft),
      gap: parseFloat(getComputedStyle(node.parentElement!).rowGap) }));
    expect(layout.padding).toBeGreaterThanOrEqual(8);
    expect(layout.gap).toBeGreaterThanOrEqual(8);
    const firstBox = (await first.boundingBox())!;
    const secondBox = (await second.boundingBox())!;
    expect(secondBox.y - firstBox.y - firstBox.height).toBeGreaterThanOrEqual(8);
    const costBox = (await cost.boundingBox())!;
    const unitsBox = (await units.boundingBox())!;
    if (width > 1180) expect(Math.abs(costBox.y - unitsBox.y)).toBeLessThanOrEqual(1);
    expect(costBox.x - firstBox.x).toBeGreaterThanOrEqual(8);
    expect(unitsBox.x + unitsBox.width).toBeLessThanOrEqual(firstBox.x + firstBox.width - 8);
    await cost.fill("120000");
    await units.fill("1000");
    await expect(settings.getByRole("button", { name: "开始情景模拟", exact: true })).toBeEnabled();
    await testInfo.attach("持仓模拟参数侧栏", { body: await page.screenshot(), contentType: "image/png" });
    await page.screenshot({ path: testInfo.outputPath(`scenario-settings-${width}.png`) });
    if (width > 1180) {
      await panel.locator(".kline-panel-tabs").getByRole("tab", { selected: true }).dblclick();
      await expect(panel).toHaveClass(/is-expanded/);
      await expect(settings.locator(".dca-scenario-inputs")).toHaveCSS("grid-template-columns", /\d.* \d/);
      await page.screenshot({ path: testInfo.outputPath("scenario-settings-expanded.png") });
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
  });
}

for (const width of [1600, 390]) {
  test(`四个面板在侧栏和大屏使用统一紧凑布局 ${width}px`, async ({ page }, testInfo) => {
    await page.setViewportSize({ width, height: 1000 });
    await registerWorkbenchMocks(page);
    await registerKlineDataMocks(page, { longHistory: true });
    await registerScenarioMocks(page);
    await registerRollingMocks(page, { cached: true });
    await page.goto("/market-data/kline?symbol=1810.HK&interval=1d&signal_key=ema_cross_20_100");
    const panel = page.locator(".dca-research-panel");
    const columns = (selector: string) => panel.locator(selector).first().evaluate(node => getComputedStyle(node).gridTemplateColumns.split(" ").length);
    const capture = async (name: string) => {
      await page.mouse.move(0, 0);
      await page.screenshot({ path: testInfo.outputPath(`${name}-${width}.png`), animations: "disabled" });
    };
    await openSummaryOnCompactScreen(page);
    const summary = page.getByRole("region", { name: "定投收益对比", exact: true });
    await expect(page.getByTestId("kline-primary-chart").locator("canvas").first()).toBeVisible();
    await expect(summary).toContainText("12.50%");
    await expect(summary.locator(".kline-dca-summary > div")).toHaveCount(4);
    await expect(summary.locator(".kline-dca-body")).toHaveCSS("padding", "0px");
    await expect(summary.locator(".dca-time-breakdown dl > div").first()).toHaveCSS("display", "flex");
    await capture("data-density");
    await summary.getByRole("button", { name: "打开定投分析", exact: true }).click();
    await expect(panel.getByLabel("常规定投收益汇总")).toContainText("12.50%");
    await expect(panel.getByLabel("常规定投收益汇总").locator("dd").first()).toHaveCSS("font-size", "16px");
    expect(await columns(".dca-time-cards")).toBe(2);
    await capture("history-density");
    if (width > 1180) {
      await panel.locator(".kline-panel-tabs").getByRole("tab", { selected: true }).dblclick();
      await expect.poll(() => columns(".dca-time-cards")).toBe(4);
      await capture("history-density-expanded");
    }
    await panel.getByRole("tab", { name: "资金与亏损", exact: true }).click();
    const risk = panel.getByRole("region", { name: "资金需求与亏损经历", exact: true });
    await expect(risk.locator(".kline-dca-detail-metrics dd").first()).toHaveCSS("font-size", "13px");
    const metric = risk.locator(".kline-dca-detail-metrics > div").first();
    const labelBox = (await metric.locator("dt").boundingBox())!;
    const valueBox = (await metric.locator("dd").boundingBox())!;
    expect(valueBox.x).toBeGreaterThan(labelBox.x + labelBox.width);
    expect(Math.abs(valueBox.y - labelBox.y)).toBeLessThan(6);
    await capture("funding-density");
    await panel.getByRole("tab", { name: "执行记录", exact: true }).click();
    const record = panel.getByRole("tabpanel", { name: "执行记录", exact: true });
    const row = record.locator("tbody tr.ant-table-row").first();
    await expect(row).toBeVisible();
    // 窄屏允许单元格内容换行，桌面保持紧凑单行。
    expect((await row.boundingBox())!.height).toBeLessThanOrEqual(width <= 1180 ? 48 : 36);
    if (width > 1180) await panel.locator(".kline-panel-tabs").getByRole("tab", { selected: true }).dblclick();

    await openMode(page, "持仓模拟");
    await panel.getByLabel("当前持仓总成本（含已付买入费用）", { exact: true }).fill("120000");
    await panel.getByLabel("当前持股数量", { exact: true }).fill("1000");
    await panel.getByRole("button", { name: "开始情景模拟", exact: true }).click();
    await expect(panel.getByText("四种算法 · 同一价格路径", { exact: true })).toBeVisible();
    await expect(panel.locator(".kline-scenario-metric-value").first()).toHaveCSS("font-size", "16px");
    const overview = panel.getByRole("tabpanel", { name: "收益概览", exact: true });
    await expect(overview.locator(".kline-dca-detail-metrics > div")).toHaveCount(8);
    await expect(overview.locator(".kline-dca-detail-metrics dt").getByText("未来期间盈亏", { exact: true })).toHaveCount(0);
    await expect(overview.locator("dt").getByText("累计总盈亏", { exact: true })).toHaveCount(1);
    await expect(overview).toContainText("追加本金");
    await expect(panel.getByLabel("所选路径期末收益")).toContainText("累计总盈亏");
    await capture("scenario-overview-density");
    await panel.getByRole("tab", { name: "情景分布", exact: true }).click();
    await expect(panel.locator(".dca-scenario-cards > button")).toHaveCount(4);
    expect(await columns(".dca-scenario-cards")).toBe(2);
    await capture("scenario-density");
    if (width > 1180) {
      await panel.locator(".kline-panel-tabs").getByRole("tab", { selected: true }).dblclick();
      await expect.poll(() => columns(".dca-scenario-cards")).toBe(4);
      const summaryWidth = (await panel.locator(".kline-scenario-workbench").boundingBox())!.width;
      const metricsWidth = (await panel.getByLabel("所选路径期末收益").boundingBox())!.width;
      expect(Math.abs(summaryWidth - metricsWidth)).toBeLessThanOrEqual(1);
      await capture("scenario-density-expanded");
      await panel.locator(".kline-panel-tabs").getByRole("tab", { selected: true }).dblclick();
    }

    await openMode(page, "定投胜率");
    const cards = panel.locator(".dca-rolling-cards");
    await expect(cards.locator("article")).toHaveCount(4);
    await expect(cards.locator("header > strong").first()).toHaveCSS("font-size", "18px");
    expect(await columns(".dca-rolling-cards")).toBe(2);
    await cards.scrollIntoViewIfNeeded();
    await capture("rolling-density");
    if (width > 1180) {
      await panel.locator(".kline-panel-tabs").getByRole("tab", { selected: true }).dblclick();
      await expect.poll(() => columns(".dca-rolling-cards")).toBe(4);
      await capture("rolling-density-expanded");
    }
    const exposure = panel.getByRole("region", { name: "持有过程中的盈亏时间", exact: true });
    await expect(exposure.locator(".dca-time-cards")).toBeVisible();
    expect(await exposure.locator(".dca-time-cards").evaluate(node => getComputedStyle(node).gridTemplateColumns.split(" ").length)).toBe(width > 1180 ? 4 : 2);
    await expect(exposure).toContainText("平均 432.00 天");
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
  });
}

for (const width of [1280, 1600, 1920]) {
  test(`桌面研究侧栏跨面板保持固定宽度 ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 1000 });
    await registerWorkbenchMocks(page);
    await registerKlineDataMocks(page, { longHistory: true });
    await registerScenarioMocks(page);
    await registerRollingMocks(page);
    await page.goto("/market-data/kline?symbol=1810.HK&interval=1d");
    const sidebar = page.locator("#kline-data-panel");
    const chart = page.getByTestId("kline-primary-chart");
    await expect(sidebar).toBeVisible();
    await expect(sidebar).toHaveCSS("width", "520px");
    const originalChart = (await chart.boundingBox())!;
    for (const mode of ["历史定投", "持仓模拟", "定投胜率"] as const) {
      await openMode(page, mode);
      const panel = page.locator(".dca-research-panel");
      await expect(panel).toBeVisible();
      await expect(panel).toHaveCSS("width", "520px");
      await expect.poll(async () => Math.abs((await chart.boundingBox())!.width - originalChart.width)).toBeLessThanOrEqual(1);
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    }
    await closeDcaPanel(page);
    await selectPanel(page, "研究数据");
    await expect(sidebar).toHaveCSS("width", "520px");
  });
}

for (const width of [1600, 390]) {
  test(`定投区间关键时刻在摘要、侧栏和大屏一致展示 ${width}px`, async ({ page }, testInfo) => {
    await page.setViewportSize({ width, height: 1000 });
    await registerWorkbenchMocks(page);
    await registerKlineDataMocks(page, { longHistory: true });
    let revision = 0;
    const comparisons: Record<string, unknown>[] = [];
    const snapshot = (body: Record<string, unknown>, strategy: string): DcaPerformanceSummary => {
      const rate = (strategy === "fixed" ? 20 : 30) + revision;
      const peak = { date: String(body.start_date), return_pct: rate, profit: rate * 100, invested_amount: 10000 };
      const low = { date: String(body.end_date), return_pct: -5, profit: -1000, invested_amount: 20000 };
      return { highest_return: peak, lowest_return: low,
        highest_profit: { ...peak, date: String(body.end_date), return_pct: rate / 2, profit: rate * 200, invested_amount: 40000 },
        lowest_profit: low, max_drawdown: { drawdown_pct: 25, peak_date: peak.date, trough_date: low.date, recovery_date: null } };
    };
    await page.route("**/api/market-data/dca-comparison", async route => {
      const body = route.request().postDataJSON();
      comparisons.push(body);
      const data = dcaResponse(body);
      await route.fulfill({ json: { ...data, strategies: data.strategies.map(row => ({ ...row, performance_summary: snapshot(body, row.strategy) })) } });
    });
    await page.route("**/api/market-data/dca-details", async route => {
      const body = route.request().postDataJSON();
      const data = dcaDetailsResponse(body);
      await route.fulfill({ json: { ...data, result: { ...data.result, performance_summary: snapshot(body, body.strategy) } } });
    });
    await page.goto("/market-data/kline?symbol=1810.HK&interval=1d");
    await openSummaryOnCompactScreen(page);
    const comparison = page.getByRole("region", { name: "定投收益对比", exact: true });
    const compact = comparison.getByLabel("区间收益率极值");
    await expect(compact).toHaveCount(4);
    await expect(compact.first()).toContainText("20.00%");
    await expect(compact.first()).toContainText("当时盈亏 2,000.00");
    await expect(compact.first()).toBeVisible();
    expect(comparisons.every(body => !body.include_curves)).toBe(true);
    await comparison.getByRole("button", { name: "查看常规定投收益与执行明细" }).click();
    const panel = page.locator(".dca-research-panel");
    const moments = panel.getByRole("region", { name: "区间关键时刻", exact: true });
    await expect(moments.getByLabel("最高累计收益率", { exact: true })).toContainText("20.00%");
    await expect(moments.getByLabel("最高累计收益金额", { exact: true })).toContainText("4,000.00");
    await expect(moments).toContainText("截至估值日尚未修复");
    await expect(moments).toContainText("期末较最高点回落 7.50 个百分点");
    const highCard = moments.getByLabel("最高累计收益率", { exact: true });
    const lowCard = moments.getByLabel("最低累计收益率", { exact: true });
    const highBox = (await highCard.boundingBox())!;
    const lowBox = (await lowCard.boundingBox())!;
    expect(Math.abs(highBox.y - lowBox.y)).toBeLessThanOrEqual(1);
    expect(lowBox.x).toBeGreaterThan(highBox.x);
    expect(highBox.height).toBeLessThanOrEqual(140);
    await moments.scrollIntoViewIfNeeded();
    await page.screenshot({ path: testInfo.outputPath(`performance-summary-${width}.png`) });
    const content = await moments.textContent();
    if (width > 1180) {
      await panel.locator(".kline-panel-tabs").getByRole("tab", { selected: true }).dblclick();
      await expect(panel).toHaveClass(/is-expanded/);
      await expect(moments).toHaveText(content!);
      const amountBox = (await moments.getByLabel("最高累计收益金额", { exact: true }).boundingBox())!;
      const expandedHigh = (await highCard.boundingBox())!;
      expect(Math.abs(expandedHigh.y - amountBox.y)).toBeLessThanOrEqual(1);
      await moments.scrollIntoViewIfNeeded();
      await page.screenshot({ path: testInfo.outputPath("performance-summary-expanded.png") });
    }
    await moments.scrollIntoViewIfNeeded();
    await testInfo.attach("区间关键时刻", { body: await page.screenshot(), contentType: "image/png" });
    await panel.getByRole("radio", { name: "支付宝均线", exact: true }).locator("xpath=ancestor::label").click();
    await expect(moments.getByLabel("最高累计收益率", { exact: true })).toContainText("30.00%");
    await expect(moments).toContainText("期末较最高点回落 17.50 个百分点");
    const priorStart = comparisons.at(-1)?.start_date;
    revision = 1;
    if (width > 1180) await panel.locator(".kline-panel-tabs").getByRole("tab", { selected: true }).dblclick();
    await closeDcaPanel(page);
    // 大屏模式已恢复后，从图表缩放改变研究区间，再检查新摘要和明细。
    if (width <= 1180) await page.keyboard.press("Escape");
    // 多档缩放，避免收回侧栏后的宽度增加恰好抵消一档缩放。
    for (let step = 0; step < 3; step++) await page.getByRole("button", { name: "放大", exact: true }).click();
    await selectPanel(page, "研究数据");
    await expect.poll(() => comparisons.at(-1)?.start_date).not.toBe(priorStart);
    await expect(compact.first()).toContainText("21.00%");
    await comparison.getByRole("button", { name: "查看常规定投收益与执行明细" }).click();
    await expect(moments.getByLabel("最高累计收益率", { exact: true })).toContainText("21.00%");
    await expect(moments.getByLabel("最高累计收益率", { exact: true })).toContainText(String(comparisons.at(-1)?.start_date));
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
  });
}


async function showResearchData(page: Page) {
  await selectPanel(page, "研究数据");
}

async function selectQuantityMode(page: Page) {
  await openSummaryOnCompactScreen(page);
  await page.getByRole("region", { name: "定投收益对比", exact: true }).getByRole("button", { name: "定投设置", exact: true }).click();
  const panel = page.locator(".dca-research-panel");
  await panel.getByLabel("定投方式", { exact: true }).selectOption("quantity");
  await panel.getByRole("button", { name: "应用并重新计算", exact: true }).click();
  await showResearchData(page);
  const follow = page.getByRole("region", { name: "定投收益对比", exact: true }).getByRole("button", { name: "跟随可视区间", exact: true });
  if (await follow.isVisible()) await follow.click();
  if ((page.viewportSize()?.width ?? 1920) <= 1180) {
    await page.keyboard.press("Escape");
    await expect(page.getByRole("dialog", { name: "研究数据", exact: true })).toBeHidden();
  }
  await setHistoryDcaMarkers(page, false);
}

async function setHistoryDcaMarkers(page: Page, visible: boolean) {
  const toggle = page.getByRole("button", { name: "显示定投买入点", exact: true });
  if ((await toggle.getAttribute("aria-pressed")) !== String(visible)) await toggle.click();
}

async function closeDcaPanel(page: Page) {
  const panel = page.locator(".dca-research-panel");
  if ((page.viewportSize()?.width ?? 1920) <= 1180) await panel.getByRole("button", { name: "返回图表", exact: true }).click();
  else await page.getByRole("button", { name: "收起定投面板", exact: true }).click();
  await expect(panel).toBeHidden();
}

async function selectHistoryStrategy(page: Page, strategy: string) {
  const workspace = page.getByRole("region", { name: "定投工作区", exact: true });
  if (await workspace.getAttribute("data-dca-mode") !== "history") await openMode(page, "历史定投");
  const panel = page.locator(".dca-research-panel");
  if (await panel.isVisible()) {
    if ((page.viewportSize()?.width ?? 1920) <= 1180) await panel.getByRole("button", { name: "返回图表", exact: true }).click();
    else await page.getByRole("button", { name: "收起定投面板", exact: true }).click();
  }
  await page.getByLabel("定投算法", { exact: true }).selectOption(strategy);
}

async function selectHistoryDcaChart(page: Page, strategy: string) {
  await selectHistoryStrategy(page, strategy);
  await setHistoryDcaMarkers(page, true);
}

function dcaResponse(body: Record<string, unknown>, returnPct = 12.5) {
  const estimatedFee = Math.round(Math.max(20000 * Number(body.fee_rate_bps ?? 0) / 10000, Number(body.minimum_fee ?? 0)) * 100) / 100;
  const quantity = Number(body.base_quantity ?? 200);
  const amount = quantity * 100;
  const invested = amount * 20;
  const exitQuote = (date: string) => ({ date, invested_amount: invested, estimated_exit_value: invested * (1 + returnPct / 100),
    estimated_sell_fee: 0, estimated_slippage_cost: 0, net_profit: invested * returnPct / 100, net_return_pct: returnPct, gross_profit: invested * returnPct / 100 });
  return {
    symbol: body.symbol, currency: "HKD", currency_source: "行情元数据", reference_rule: body.reference_symbol === "510300.SS" ? "historical" : "custom", reference_symbol: String(body.reference_symbol || "510300.SS"), price_basis: "unadjusted_close",
    order_rule: { market: "HK", minimum_quantity: 200, quantity_step: 200, maximum_quantity: 600000, source: "港股每手 200 股", source_url: "https://www.hkex.com.hk/" },
    quantity_reference: { price_date: new Date(new Date(`${body.start_date}T00:00:00Z`).getTime() - 86400000).toISOString().slice(0, 10),
      price: 100, base_quantity: quantity, estimated_amount: amount, estimated_fee: estimatedFee, calibration_only: false },
    parameters: { ...body, base_quantity: quantity, base_amount: Number(body.base_amount ?? 20000) }, data_start_date: body.start_date, valuation_date: body.end_date,
    curves: body.include_curves ? ["fixed", "alipay", "alipay_change", "danjuan"].map((strategy) => ({ strategy, points: [
      { date: body.start_date, profit: 0, return_pct: 0, unit_nav: 1, drawdown_pct: 0, position_pct: 100 },
      { date: body.end_date, base_contributions: invested, supplemental_contributions: 0, budget_cash: 0, profit: invested * returnPct / 100, return_pct: returnPct, unit_nav: 1 + returnPct / 100, drawdown_pct: 0, position_pct: 100 },
    ] })) : [],
    strategies: ["alipay", "alipay_change", "danjuan", "fixed"].map((strategy) => ({
      exit_analysis: { first_profitable_exit: returnPct > 0 ? exitQuote(String(body.start_date)) : null,
        first_rebound_exit: returnPct > 0 ? exitQuote(String(body.start_date)) : null, best_exit: exitQuote(String(body.end_date)), latest_exit: exitQuote(String(body.end_date)),
        profitable_window_count: returnPct > 0 ? 1 : 0, rebound_window_count: returnPct > 0 ? 1 : 0,
        profitable_exit_days: returnPct > 0 ? 50 : 0, longest_profitable_window_days: returnPct > 0 ? 40 : 0, ended_in_loss_after_profit: false },
      net_contribution_vs_fixed: 0,
      account_metrics: { observed_days: 81, profit_days: 50, flat_days: 1, loss_days: 30,
        profit_time_pct: 50/81*100, flat_time_pct: 1/81*100, loss_time_pct: 30/81*100, longest_profit_days: 40, average_cost: 100, break_even_price: 100, max_single_contribution: amount, max_monthly_contribution: amount * 8,
        saved_contributions: 500, capital_days: invested * 40, funding_days: 80, average_invested_amount: invested / 2,
        max_loss_amount: 1000, max_loss_pct: 10, has_loss: true, current_loss_days: 0, longest_loss_days: 30,
        recovery_count: 1, first_loss_date: "2025-09-01", first_recovery_date: "2025-10-01", first_recovery_days: 30,
        sustained_recovery_date: "2025-10-01", ongoing_loss_start: null },
      strategy, status: "ok", reason: null as string | null, invested_amount: invested, final_value: invested * (1 + returnPct / 100),
      base_contributions: invested, supplemental_contributions: 0, budget_cash: 0, profit: invested * returnPct / 100, return_pct: returnPct, xirr_pct: 8.25, xirr_reason: null,
      contribution_count: 20, first_contribution_date: body.start_date, last_contribution_date: body.end_date,
      market_value: invested * (1 + returnPct / 100), cash_balance: 0, purchase_amount: invested, fees: 0,
      dividend_income: 0, buy_count: 20, skip_count: 0, planned_units: quantity * 20, filled_units: quantity * 20, pending_units: 0, unfilled_units: 0, units: quantity * 20, execution_reasons: {}, position_pct: 100, unit_nav: 1.125, max_drawdown_pct: 5, excess_profit: 0, excess_return_pp: 0,
    })),
  };
}

function dcaDetailsResponse(body: Record<string, unknown>, returnPct = 12.5) {
  const summary = dcaResponse(body, returnPct);
  const amount = summary.parameters.base_quantity * 100;
  const start = new Date(`${body.start_date}T00:00:00Z`).getTime();
  const end = new Date(`${body.end_date}T00:00:00Z`).getTime();
  const dates = Array.from({ length: 20 }, (_, index) => new Date(start + (end - start) * index / 19).toISOString().slice(0, 10));
  return {
    symbol: summary.symbol, currency: summary.currency, reference_symbol: summary.reference_symbol,
    price_basis: summary.price_basis, order_rule: summary.order_rule, parameters: summary.parameters, quantity_reference: summary.quantity_reference,
    data_start_date: summary.data_start_date, valuation_date: summary.valuation_date,
    account_history: { monthly_contributions: [{ month: "2025-09", contribution: amount * 8, base_contribution: amount * 8, supplemental_contribution: 0, saved_contribution: 500 }],
      exit_windows: returnPct > 0 ? [{ start_date: dates[0], end_date: dates.at(-1)!, last_profitable_date: dates.at(-1)!, closed_on: null as string | null, ongoing: true,
        days: 50, after_loss: true, entry: summary.strategies[0].exit_analysis.first_profitable_exit!, peak: summary.strategies[0].exit_analysis.best_exit,
        last: summary.strategies[0].exit_analysis.latest_exit }] : [],
      loss_periods: [{ start_date: "2025-09-01", recovery_date: "2025-10-01", days: 30, ongoing: false }] },
    result: summary.strategies.find((result) => result.strategy === body.strategy),
    transactions: dates.map((day, index) => ({
      sequence: index + 1, trade_date: day, amount, price: 100,
      units: amount / 100, total_units: (index + 1) * amount / 100, invested_amount: (index + 1) * amount,
      status: "filled", reason: null as string | null, contribution: amount, planned_amount: amount, base_contribution: amount, supplemental_contribution: 0, prior_budget_cash: 0, budget_cash: 0, planned_units: amount / 100, prior_pending_units: 0, pending_units: 0, unfilled_units: 0,
      fee: 0, cash_balance: 0, execution_price: 100 as number | null, price_limit: null, requested_units: amount / 100, partial_fill: false, reason_code: null as DcaTransaction["reason_code"],
      decision: body.strategy === "fixed" ? { pricing_date: null, reference_price: null, multiplier: 1 } : body.strategy === "alipay"
        ? { pricing_date: "2025-01-01", reference_price: 100, ma_value: 100, deviation_pct: 0, amplitude_pct: 0, multiplier: .9 }
        : body.strategy === "alipay_change" ? { pricing_date: index ? "2025-01-01" : null, reference_price: index ? 100 : null, average_cost: index ? 100 : null, prior_invested_amount: index * amount, prior_units: index * amount / 100, deviation_pct: index ? 0 : null, multiplier: 1 }
        : { pricing_date: index ? "2025-01-01" : null, reference_price: index ? 100 : null, target_value: (index + 1) * amount, position_value: index * amount, pending_budget: 0, raw_amount: amount, lower_amount: 1, upper_amount: amount * 5, anchor_price: 100, pending_units: 0, raw_units: amount / 100, lower_units: 0, upper_units: amount / 20 },
    })),
    equity_curve: dates.map((day, index) => ({
      exit_estimate: { date: day, invested_amount: (index + 1) * amount, estimated_exit_value: (index + 1) * amount * (1 + returnPct / 100),
        estimated_sell_fee: 0, estimated_slippage_cost: 0, net_profit: (index + 1) * amount * returnPct / 100, net_return_pct: returnPct, gross_profit: (index + 1) * amount * returnPct / 100 },
      date: day, price: 100, contribution: amount, invested_amount: (index + 1) * amount, units: (index + 1) * amount / 100,
      market_value: (index + 1) * amount * (1 + returnPct / 100), profit: (index + 1) * amount * returnPct / 100, return_pct: returnPct as number | null,
      cash_balance: 0, total_assets: (index + 1) * amount * (1 + returnPct / 100), purchase_amount: amount, fee: 0, dividend_income: 0,
      daily_profit: amount * returnPct / 100, daily_return_pct: index ? 1.25 : null, unit_nav: 1 + returnPct / 100, drawdown_pct: 0, position_pct: 100,
    })),
  };
}

function benchmarkResponse(url: string, returnPct = 6.25) {
  const query = new URL(url).searchParams;
  const leg = {
    price_basis: "adj_close", first_bar_date: query.get("start_date"), last_bar_date: query.get("end_date"),
    start_price: 100, end_price: 100 + returnPct, return_pct: returnPct, status: "ok", reason: null,
  };
  return {
    symbol: query.get("symbol"), benchmark_symbol: query.get("benchmark_symbol") ?? "510300.SS",
    start_date: query.get("start_date"), end_date: query.get("end_date"),
    asset: { ...leg, symbol: query.get("symbol"), return_pct: 10, end_price: 110 },
    benchmark: { ...leg, symbol: query.get("benchmark_symbol") ?? "510300.SS" },
    excess_return_pp: 10 - returnPct, reason: null,
  };
}

async function registerScenarioMocks(page: Page, insufficientHistory = false) {
  const context: ScenarioContext = {
    symbol: "1810.HK", currency: "HKD", currency_source: "行情元数据", valuation_date: "2026-10-21", price: 100, age_days: 0,
    fingerprint: "fixture-snapshot", model_version: "dca-scenario-v5",
    order_rule: dcaResponse({ start_date: "2026-10-21" }).order_rule,
    annual_volatility_pct: insufficientHistory ? null : 30, sample_count: insufficientHistory ? 10 : 252,
    reference_error: null, correlation: .6, beta: .5, reference_volatility: .2, reference_price: 4,
    reference_sample_count: 252, assumed_volume: 1000000,
    warnings: ["价格与收益均为条件情景假设，不是未来价格预测或真实盈利概率。"],
  };
  const requests: ScenarioRequest[] = [];
  const details: Array<ScenarioRequest & { scenario: string; strategy: string; path_id: number }> = [];
  await page.route("**/api/market-data/dca-scenario-context", (route) => route.fulfill({ json: context }));
  await page.route("**/api/market-data/dca-scenarios", async (route) => {
    const body = route.request().postDataJSON() as ScenarioRequest;
    requests.push(body);
    const openingProfit = body.units * 100 - body.cost;
    const response: ScenarioResponse = {
      context, seed: body.seed, months: body.months, path_count: 200,
      dates: [context.valuation_date, "2027-04-21", "2027-10-21"], assumptions: body.assumptions,
      opening: { cost: body.cost, units: body.units, market_value: body.units * 100,
        profit: openingProfit, average_cost: body.cost / body.units },
      scenarios: (["fall", "flat", "rise", "volatile"] as const).map((key, index) => ({
        key, label: ["大幅下跌", "低波动横盘", "大幅上涨", "高波动震荡"][index],
        price_curve: { p10: [100, 70, 50], p50: [100, 80, 60], p90: [100, 90, 70] },
        hold_profit_curve: { p10: [0, -30000, -50000], p50: [0, -20000, -40000], p90: [0, -10000, -30000] },
        strategies: (["fixed", "alipay", "alipay_change", "danjuan"] as const).map((strategy) => {
          const metric = (p50: number) => ({ p10: p50 - 100, p50, p90: p50 + 100 });
          const profit = [-30000, 0, 30000, 1000][index];
          return { strategy, status: "ok", metrics: {
            profit: metric(profit), total_profit: metric(profit + openingProfit), return_pct: metric(-10), total_return_pct: metric(-20),
            final_value: metric(270000), market_value: metric(250000), cash_balance: metric(20000), max_drawdown_pct: metric(20),
            pending_units: metric(90), unfilled_units: metric(0), buy_count: metric(10), skip_count: metric(2), units: metric(3000),
            excess_hold: metric(10000), excess_fixed: metric(0), additional_contributions: metric(200000), fees: metric(0), base_contributions: metric(180000), supplemental_contributions: metric(20000), budget_cash: metric(0),
          }, loss_fraction: .7, recovery_fraction: .2, representatives: { p10: 3, p50: 17, p90: 21 },
          profit_curve: { p10: [0, profit / 2 - 100, profit - 100], p50: [0, profit / 2, profit], p90: [0, profit / 2 + 100, profit + 100] } };
        }),
      })),
    };
    await route.fulfill({ contentType: "application/x-ndjson", body: [
      { type: "progress", completed: 0, total: 800, scenario: null, stage: "准备计算" },
      { type: "progress", completed: 400, total: 800, scenario: "flat", stage: "低波动横盘 · 路径 200/200" },
      { type: "result", data: response },
    ].map((event) => JSON.stringify(event)).join("\n") + "\n" });
  });
  await page.route("**/api/market-data/dca-scenario-details", async (route) => {
    const body = route.request().postDataJSON();
    details.push(body);
    const data = dcaDetailsResponse({ ...body.parameters, symbol: body.symbol,
      start_date: "2026-10-22", end_date: "2027-10-21", strategy: body.strategy });
    data.transactions[5] = { ...data.transactions[5], status: "skipped", amount: 0, units: 0, execution_price: null,
      reason_code: "quantity_remainder", reason: "本次可买计划股数不足一手，结转到下次计划。" };
    await route.fulfill({ json: { context, scenario: body.scenario, path_id: body.path_id,
      price_bars: data.equity_curve.map((point) => ({ ...buildDailyBars(false)[0], bar_time: `${point.date} 00:00:00`,
        open: 100, high: 100, low: 100, close: 100, adj_close: 100, source: "dca-scenario" })), details: {
      ...data, result: { ...data.result, total_profit: 30000, total_return_pct: 12, additional_contributions: 200000, units: 3000 },
      equity_curve: data.equity_curve.map((point) => ({ ...point, total_profit: point.profit - 20000, total_return_pct: 12 })),
      opening_position: { valuation_date: context.valuation_date, price: 100, units: body.units, cost: body.cost, cash: body.cash,
        market_value: body.units * 100, profit: body.units * 100 - body.cost },
    } } });
  });
  return { requests, details };
}

function buildDailyBars(longHistory: boolean) {
  if (!longHistory) {
    return [
      { symbol: "1810.HK", interval: "1d", bar_time: "2026-01-29 00:00:00", open: 32, high: 34, low: 31, close: 33, adj_close: 33, volume: 1000000, source: "yahoo" },
      { symbol: "1810.HK", interval: "1d", bar_time: "2026-01-30 00:00:00", open: 33, high: 35, low: 32, close: 34, adj_close: 34, volume: 1200000, source: "yahoo" },
      { symbol: "1810.HK", interval: "1d", bar_time: "2026-02-01 00:00:00", open: 34, high: 36, low: 33, close: 35, adj_close: 35, volume: 1500000, source: "yahoo" },
    ];
  }
  const start = new Date("2025-01-01T00:00:00Z");
  return Array.from({ length: 300 }, (_, index) => {
    const current = new Date(start);
    current.setUTCDate(start.getUTCDate() + index);
    const day = current.toISOString().slice(0, 10);
    const base = 20 + index * 0.12;
    return {
      symbol: "1810.HK",
      interval: "1d",
      bar_time: `${day} 00:00:00`,
      open: Number(base.toFixed(2)),
      high: Number((base + 1.2).toFixed(2)),
      low: Number((base - 0.9).toFixed(2)),
      close: Number((base + 0.45).toFixed(2)),
      adj_close: Number((base + 0.45).toFixed(2)),
      volume: 1000000 + index * 5000,
      source: "yahoo",
    };
  });
}

async function registerDailyResearchMocks(page: Page, items: Array<Record<string, unknown>>) {
  const buildInstrumentProfilePayload = (symbol: string) => {
    const normalized = symbol.toUpperCase();
    const match = items.find((item) => String(item.symbol || "").toUpperCase() === normalized);
    const name = String(match?.name || normalized);
    return {
      symbol: normalized,
      name,
      exchange: "",
      asset_type: "equity",
      profile: {
        display_name: name,
        short_name: name,
        long_name: name,
        quote_type: "EQUITY",
        exchange: "",
        full_exchange_name: "",
        currency: normalized.endsWith(".HK") ? "HKD" : "USD",
        country: "",
        sector: "",
        industry: "",
        website: "",
        business_summary: "",
        fetched_at: "2026-07-02T00:00:00+08:00",
      },
      quote_metrics: null,
      financial_summary: [],
      events: [],
      holders: [],
    };
  };

  await page.route("**/api/principal/portfolio/snapshot", async (route) => {
    await route.fulfill({
      json: {
        principal_key: "smoke",
        source: "default",
        has_data: false,
        focus_report_id: null,
        symbol: "SPY",
        currency: "USD",
        total_capital: null,
        final_equity: null,
        today_pnl: null,
        today_pnl_pct: null,
        holding_pnl: null,
        holding_pnl_pct: null,
        display_message: "暂无真实资金快照",
        generated_at: "2026-06-16T00:00:00+08:00",
      },
    });
  });
  await page.route("**/api/daily-research/today", async (route) => {
    await route.fulfill({ json: { run: null } });
  });
  await page.route("**/api/market-data/instruments/profiles/batch", async (route) => {
    const body = route.request().postDataJSON() as { symbols?: string[] } | null;
    const symbols = Array.isArray(body?.symbols) ? body.symbols : [];
    await route.fulfill({
      json: {
        items: Object.fromEntries(
          symbols.map((symbol) => {
            const normalized = String(symbol || "").toUpperCase();
            return [normalized, buildInstrumentProfilePayload(normalized)];
          }),
        ),
      },
    });
  });
  await page.route("**/api/market-data/instruments/*/profile", async (route) => {
    const encodedSymbol = route.request().url().split("/api/market-data/instruments/")[1]?.split("/profile")[0] ?? "";
    const symbol = decodeURIComponent(encodedSymbol).toUpperCase();
    await route.fulfill({
      json: buildInstrumentProfilePayload(symbol),
    });
  });
  const buildRecentSegmentPayload = (body: Record<string, unknown>) => {
    const requestedSignals = (Array.isArray(body.signal_keys) ? body.signal_keys : [])
      .map(String)
      .map((value) => value.trim())
      .filter(Boolean);
    const requestedSignalSet = new Set(requestedSignals);
    const requestedMarket = String(body.market || "");
    const requestedPool = String(body.symbol_pool || "");
    const requestedClosed = typeof body.closed === "boolean" ? body.closed : null;
    const requestedDays = Number(body.days || 60);
    const sortBy = String(body.sort_by || "direction_return");
    const sortOrder = String(body.sort_order || "desc");
    const filteredItems = items.filter((item) => {
      const signalKey = String(item.signal_key || "");
      const market = String(item.market || "");
      const poolKeys = Array.isArray(item.symbol_pool_keys)
        ? item.symbol_pool_keys.map((value) => String(value))
        : String(item.symbol_pool_key || "").split(",").map((value) => value.trim()).filter(Boolean);
      const signalStatus = Number(item.signal_status ?? 0);
      // 当 signal_key 缺失或只包含旧的默认基线 key 时按"全部不过滤"处理：
      // 历史 fixtures 大多以默认 key 入参，但元素本身是用例分别注入的，
      // 旧 mock 用这条规则避免单元测试被过滤掉。本次新增"多 signal_key"
      // 路径，多 key 走白名单严格匹配，单 key/缺省走 baseline。
      const isBaselineDefault =
        requestedSignalSet.size === 0 ||
        (requestedSignalSet.size === 1 && requestedSignalSet.has("merla_trend_sma_6_13"));
      if (!isBaselineDefault && !requestedSignalSet.has(signalKey)) return false;
      if (requestedMarket && market !== requestedMarket) return false;
      if (requestedPool && !poolKeys.includes(requestedPool)) return false;
      if (requestedClosed !== null && signalStatus !== (requestedClosed ? 0 : 1)) return false;
      return true;
    });
    const segmentItems = filteredItems.map((item, index) => ({
      segment_id: Number(item.segment_id ?? item.event_id ?? index + 1),
      series_id: Number(item.series_id ?? index + 1),
      symbol: String(item.symbol || ""),
      name: String(item.name || ""),
      market: String(item.market || ""),
      market_label: String(item.market_label || item.market || ""),
      interval: "1d",
      signal_key: String(item.signal_key || "merla_trend_sma_6_13"),
      signal_label: String(item.signal_label || "Merla SMA6/SMA13 趋势"),
      parameter_hash: "hash",
      signal: item.direction === "sell" ? 0 : 1,
      direction: String(item.direction || "buy"),
      direction_label: String(item.direction_label || "做多"),
      signal_status: Number(item.signal_status ?? 0),
      status_label: Number(item.signal_status ?? 0) === 1 ? "进行中" : "已闭环",
      start_time: String(item.start_time || item.signal_date || "2025-01-01"),
      end_time: String(item.end_time ?? item.latest_date ?? ""),
      start_price: item.start_price ?? item.event_price ?? null,
      end_price: item.end_price ?? item.latest_close ?? null,
      since_ret: Number(item.return_pct ?? 0) / 100,
      direction_return: Number(item.direction_return ?? item.direction_return_pct ?? item.return_pct ?? 0) / 100,
      is_win: Boolean(item.is_win ?? item.is_direction_win),
      max_gain: Number(item.max_gain ?? item.direction_return_pct ?? item.return_pct ?? 0) / 100,
      max_time: String(item.max_time || item.latest_date || ""),
      max_drawdown: Number(item.max_drawdown ?? 0) / 100,
      max_drawdown_time: String(item.max_drawdown_time || item.signal_date || ""),
      latest_date: String(item.latest_date || ""),
      latest_close: item.latest_close ?? null,
      benchmark: item.benchmark,
      benchmark_return: item.benchmark_return,
      excess_return_pp: item.excess_return_pp,
      holding_days: item.holding_days ?? null,
      calculation_details: {
        price_basis: "Close（原始收盘价）",
        intraday_price_basis: "原始 High/Low",
        direction_multiplier: item.direction === "sell" ? -1 : 1,
        interval_return: {
          start_time: String(item.start_time || item.signal_date || "2025-01-01"),
          end_time: String(item.end_time ?? item.latest_date ?? ""),
          start_price: item.start_price ?? item.event_price ?? null,
          end_price: item.end_price ?? item.latest_close ?? null,
          result: Number(item.direction_return ?? item.direction_return_pct ?? item.return_pct ?? 0) / 100,
        },
        max_gain: {
          start_time: String(item.start_time || item.signal_date || "2025-01-01"),
          extreme_time: String(item.max_time || item.latest_date || ""),
          start_price: item.start_price ?? item.event_price ?? null,
          extreme_price: item.max_gain_price ?? item.latest_close ?? null,
          result: Number(item.max_gain ?? item.direction_return_pct ?? item.return_pct ?? 0) / 100,
        },
        max_drawdown: {
          start_time: String(item.start_time || item.signal_date || "2025-01-01"),
          extreme_time: String(item.max_drawdown_time || item.signal_date || ""),
          start_price: item.start_price ?? item.event_price ?? null,
          extreme_price: item.max_drawdown_price ?? item.start_price ?? item.event_price ?? null,
          result: Number(item.max_drawdown ?? 0) / 100,
        },
      },
      values: {},
    }));
    const sortedItems = [...filteredItems].sort((a, b) => {
      const direction = sortOrder === "asc" ? 1 : -1;
      if (sortBy === "start_time" || sortBy === "end_time") {
        return String(a.signal_date || "").localeCompare(String(b.signal_date || "")) * direction;
      }
      const emptyValue = sortOrder === "asc" ? Number.POSITIVE_INFINITY : Number.NEGATIVE_INFINITY;
      const aValue = Number(a.direction_return_pct ?? a.return_pct ?? emptyValue);
      const bValue = Number(b.direction_return_pct ?? b.return_pct ?? emptyValue);
      return (aValue - bValue) * direction;
    });
    const sortedSegments = sortedItems.map((item) => segmentItems[filteredItems.indexOf(item)]);
    const evaluableItems = sortedSegments.filter((item) => item?.direction_return !== null && item?.direction_return !== undefined);
    const winCount = sortedSegments.filter((item) => Boolean(item?.is_win)).length;
    const signalOptions = [
      { key: "merla_trend_sma_6_13", label: "Merla SMA6/SMA13 趋势" },
      { key: "ema_cross_20_100", label: "EMA20/EMA100 金叉死叉" },
      { key: "macd_cross_12_26_9", label: "MACD 金叉死叉" },
    ];
    const marketOptions = Array.from(
      new Map(
        items
          .filter(
            (item) => requestedSignalSet.size === 0 || requestedSignalSet.has(String(item.signal_key || "")),
          )
          .map((item) => [String(item.market || ""), String(item.market_label || item.market || "")]),
      ),
    )
      .filter(([key]) => Boolean(key))
      .map(([key, label]) => ({ key, label }));
    const poolOptions = Array.from(
      new Map(
        items
          .flatMap((item) => {
            const keys = Array.isArray(item.symbol_pool_keys)
              ? item.symbol_pool_keys.map((value) => String(value))
              : String(item.symbol_pool_key || "").split(",").map((value) => value.trim()).filter(Boolean);
            return keys.map((key) => [key, String(item.symbol_pool_label || key)] as const);
          }),
      ),
    ).map(([key, label]) => ({
      key,
      label,
      symbol_count: items.filter((item) => {
        const keys = Array.isArray(item.symbol_pool_keys)
          ? item.symbol_pool_keys.map((value) => String(value))
          : String(item.symbol_pool_key || "").split(",").map((value) => value.trim()).filter(Boolean);
        return keys.includes(key);
      }).length,
    }));
    return {
      days: requestedDays,
      count: sortedSegments.length,
      items: sortedSegments,
      summary: {
        segment_count: sortedSegments.length,
        closed_count: sortedSegments.filter((item) => Number(item?.signal_status ?? 0) === 0).length,
        open_count: sortedSegments.filter((item) => Number(item?.signal_status ?? 0) === 1).length,
        win_count: winCount,
        win_rate_pct: evaluableItems.length ? Number(((winCount / evaluableItems.length) * 100).toFixed(2)) : null,
        avg_direction_return: evaluableItems.length
          ? evaluableItems.reduce((total, item) => total + Number(item?.direction_return ?? 0), 0) / evaluableItems.length
          : null,
        best_direction_return: evaluableItems.length ? Math.max(...evaluableItems.map((item) => Number(item?.direction_return ?? 0))) : null,
        worst_direction_return: evaluableItems.length ? Math.min(...evaluableItems.map((item) => Number(item?.direction_return ?? 0))) : null,
      },
      sort_by: sortBy,
      sort_order: sortOrder,
      signal_options: signalOptions,
      market_options: marketOptions,
      symbol_pool_options: poolOptions,
    };
  };

  await page.route("**/api/signals/segments/options", async (route) => {
    const payload = buildRecentSegmentPayload({});
    await route.fulfill({ json: {
      signal_options: payload.signal_options,
      market_options: payload.market_options,
      symbol_pool_options: payload.symbol_pool_options,
    } });
  });
  await page.route("**/api/signals/segments/search", async (route) => {
    const body = route.request().postDataJSON() as Record<string, unknown>;
    const payload = buildRecentSegmentPayload(body);
    const pageNumber = Number(body.page || 1);
    const pageSize = Number(body.page_size || 100);
    await route.fulfill({
      json: {
        ...payload,
        items: payload.items.slice((pageNumber - 1) * pageSize, pageNumber * pageSize),
        page: pageNumber,
        page_size: pageSize,
        pages: Math.ceil(payload.items.length / pageSize),
        total: payload.count,
        page_symbol_summaries: {},
      },
    });
  });
  await page.route("**/api/signals/segments/equity-curve/query", async (route) => {
    const payload = buildRecentSegmentPayload(route.request().postDataJSON() as Record<string, unknown>);
    await route.fulfill({
      json: {
        days: payload.days,
        count: payload.count,
        points: [],
      },
    });
  });
  await page.route("**/api/signals/segments/trade-records/query", async (route) => {
    await route.fulfill({
      json: {
        days: 60,
        count: 0,
        total: 0,
        page: 1,
        page_size: 10,
        pages: 0,
        items: [],
      },
    });
  });
}

async function registerKlineDataMocks(page: Page, options: KlineDataMockOptions = {}) {
  await page.route("**/api/market-data/dca-rolling-context", route => route.fulfill({ json: {
    symbol: "1810.HK", fingerprint: "a".repeat(64), data_start_date: "2026-01-01", data_end_date: "2026-10-21",
    bar_count: 200, eligible_starts: 0, estimated_ms: 0, auto_allowed: false, auto_budget_ms: 1000,
    status: "insufficient", reason: "历史不足 13 个月", result: null,
  } }));
  await page.route("**/api/market-data/period-comparison?**", async (route) => {
    await route.fulfill({ json: benchmarkResponse(route.request().url()) });
  });
  await page.route("**/api/market-data/dca-comparison", async (route) => {
    await route.fulfill({ json: dcaResponse(route.request().postDataJSON() as Record<string, unknown>) });
  });
  await page.route("**/api/market-data/dca-details", async (route) => {
    await route.fulfill({ json: dcaDetailsResponse(route.request().postDataJSON() as Record<string, unknown>) });
  });
  const dailyBars = buildDailyBars(Boolean(options.longHistory));
  const focusBar = dailyBars[Math.min(30, dailyBars.length - 1)];
  let indicatorBatchRequestCount = 0;
  let signalBatchRequestCount = 0;
  let macroBatchRequestCount = 0;
  const macroSeries = [
        {
          id: 1,
          series_key: "usd_cny",
          series_code: "USD_CNY",
          series_name: "美元兑人民币",
          region: "CN",
          category: "fx",
          unit: "CNY",
          frequency: "daily",
          source_key: "yahoo",
          source_symbol: "USDCNY=X",
          source_url: "https://finance.yahoo.com",
          is_active: true,
          last_data_date: "2026-02-01 00:00:00",
          last_ingested_at: "2026-06-12 18:40:00+08:00",
          point_count: 500,
          metadata: {},
        },
        {
          id: 2,
          series_key: "us_treasury_10y",
          series_code: "US_10Y_YIELD",
          series_name: "美国10年期国债收益率",
          region: "US",
          category: "yield",
          unit: "%",
          frequency: "daily",
          source_key: "ustreasury",
          source_symbol: "10 Yr",
          source_url: "https://home.treasury.gov",
          is_active: true,
          last_data_date: "2026-02-01 00:00:00",
          last_ingested_at: "2026-06-12 18:40:00+08:00",
          point_count: 500,
          metadata: {},
        },
      ];
  await page.route("**/api/macro-data/series", (route) => route.fulfill({ json: macroSeries }));
  const macroSummary = {
        series_count: 6,
        point_count: 2400,
        fx_series_count: 2,
        yield_series_count: 4,
        latest_data_date: "2026-02-01 00:00:00",
        latest_ingested_at: "2026-06-12 18:40:00+08:00",
        missing_count: 0,
        stale_count: 0,
        status: "ok",
        category_counts: [{ key: "yield", count: 4 }, { key: "fx", count: 2 }],
        source_counts: [{ key: "ustreasury", count: 2 }, { key: "yahoo", count: 2 }, { key: "chinabond", count: 2 }],
        series: [],
      };
  await page.route("**/api/macro-data/chart-summary", (route) => route.fulfill({ json: macroSummary }));
  await page.route("**/api/macro-data/points/batch", async (route) => {
    macroBatchRequestCount += 1;
    const requestBody = JSON.parse(route.request().postData() || "{}") as { series_keys?: string[] };
    const pointsByKey: Record<string, Array<{ data_date: string; value: number }>> = {
      usd_cny: [
        { data_date: "2026-01-29 00:00:00", value: 7.11 },
        { data_date: "2026-01-30 00:00:00", value: 7.12 },
        { data_date: "2026-02-01 00:00:00", value: 7.13 },
      ],
      us_treasury_10y: [
        { data_date: "2026-01-29 00:00:00", value: 4.21 },
        { data_date: "2026-01-30 00:00:00", value: 4.19 },
        { data_date: "2026-02-01 00:00:00", value: 4.18 },
      ],
    };
    await route.fulfill({
      json: {
        series_count: (requestBody.series_keys ?? []).length,
        series: (requestBody.series_keys ?? []).map((seriesKey) => ({
          series_key: seriesKey,
          series_code: seriesKey === "usd_cny" ? "USD_CNY" : "US_10Y_YIELD",
          series_name: seriesKey === "usd_cny" ? "美元兑人民币" : "美国10年期国债收益率",
          category: seriesKey === "usd_cny" ? "fx" : "yield",
          unit: seriesKey === "usd_cny" ? "CNY" : "%",
          points: (pointsByKey[seriesKey] ?? []).map((item) => ({
            series_key: seriesKey,
            series_code: seriesKey === "usd_cny" ? "USD_CNY" : "US_10Y_YIELD",
            series_name: seriesKey === "usd_cny" ? "美元兑人民币" : "美国10年期国债收益率",
            unit: seriesKey === "usd_cny" ? "CNY" : "%",
            data_date: item.data_date,
            value: item.value,
            payload: {},
          })),
        })),
      },
    });
  });
  const indicatorCatalog = [
        { key: "sma", display_name: "SMA", category: "trend", layer: "price_overlay", default_parameters: { window: 20 }, output_fields: ["sma"], warmup_bars: 20, formula_version: "v1", description: "简单移动平均线" },
        { key: "ema", display_name: "EMA", category: "trend", layer: "price_overlay", default_parameters: { span: 20 }, output_fields: ["ema"], warmup_bars: 40, formula_version: "v1", description: "指数移动平均线" },
        { key: "macd", display_name: "MACD", category: "trend", layer: "sub_chart", default_parameters: { fast: 12, slow: 26, signal: 9 }, output_fields: ["dif", "dea", "hist"], warmup_bars: 35, formula_version: "v1", description: "MACD" },
      ];
  await page.route("**/api/market-data/indicators/catalog", (route) => route.fulfill({ json: indicatorCatalog }));
  await page.route("**/api/market-data/indicators/batch", async (route) => {
    indicatorBatchRequestCount += 1;
    const requestBody = route.request().postDataJSON() as { indicators?: Array<{ indicator_key?: string }> };
    const valuesByKey: Record<string, Array<Record<string, number | null>>> = {
      sma: [{ sma: 33 }, { sma: 33.5 }, { sma: 34 }],
      ema: [{ ema: 32.8 }, { ema: 33.4 }, { ema: 34.1 }],
      macd: [{ dif: 0.1, dea: 0.05, hist: 0.05 }, { dif: 0.12, dea: 0.08, hist: 0.04 }, { dif: 0.14, dea: 0.1, hist: 0.04 }],
    };
    const barTimes = ["2026-01-29 00:00:00", "2026-01-30 00:00:00", "2026-02-01 00:00:00"];
    await route.fulfill({
      json: {
        symbol: "1810.HK",
        interval: "1d",
        provider: "yahoo",
        adjustment_kind: "raw",
        series: (requestBody.indicators ?? []).map((item) => {
          const indicatorKey = item.indicator_key ?? "";
          return {
            symbol: "1810.HK",
            interval: "1d",
            series_id: 8,
            indicator_key: indicatorKey,
            parameter_hash: "fixture",
            parameters: {},
            points: barTimes.map((barTime, index) => ({
              series_id: 8,
              indicator_key: indicatorKey,
              parameter_hash: "fixture",
              parameters: {},
              bar_time: barTime,
              values: valuesByKey[indicatorKey]?.[index] ?? {},
            })),
          };
        }),
      },
    });
  });
  const signalEducationFields = {
    logic_summary: "综合信号把趋势作为主线，动量和量能作为确认。",
    algorithm_basis: "按 EMA、MACD、RSI、布林、通道、量能和 ADX 组件评分。",
    usage_notes: "适合先定位需要复盘的日线买卖点。",
    risk_notes: "技术信号不构成交易指令，震荡阶段可能误判。",
    reference_notes: "参考趋势、动量、波动和量能互相确认的常见技术分析口径。",
  };
  const signalCatalog = [
        {
          key: "ema_cross_20_100",
          display_name: "EMA20/EMA100 金叉死叉",
          category: "trend",
          supported_intervals: ["1d"],
          default_parameters: { fast_span: 20, slow_span: 100 },
          output_series: ["ema20", "ema100"],
          event_types: ["golden_cross", "death_cross"],
          description: "EMA20 上穿 EMA100 生成买入信号，下穿生成卖出信号。",
          ...signalEducationFields,
          logic_summary: "短期 EMA 上穿长期 EMA 通常表示近期趋势转强。",
          algorithm_basis: "计算 EMA20 和 EMA100，上穿为金叉，下穿为死叉。",
        },
        {
          key: "merla_trend_sma_6_13",
          display_name: "Merla SMA6/SMA13 趋势",
          category: "trend",
          supported_intervals: ["1d"],
          default_parameters: { fast_window: 6, slow_window: 13 },
          output_series: ["sma6", "sma13"],
          event_types: ["merla_trend_up", "merla_trend_down"],
          description: "按 Merla 递推 SMA 口径计算 SMA6 与 SMA13 的趋势切换。",
          ...signalEducationFields,
          logic_summary: "短递推 SMA 上穿长递推 SMA 表示趋势转强，下穿表示趋势转弱。",
          algorithm_basis: "使用 Merla 递推 SMA6 与 SMA13，比较两条均线相对位置生成趋势事件。",
        },
        {
          key: "macd_cross_12_26_9",
          display_name: "MACD 金叉死叉",
          category: "momentum",
          supported_intervals: ["1d"],
          default_parameters: { fast: 12, slow: 26, signal: 9 },
          output_series: ["dif", "dea", "hist"],
          event_types: ["macd_golden_cross", "macd_death_cross"],
          description: "DIF 上穿 DEA 生成 MACD 买入信号。",
          ...signalEducationFields,
          logic_summary: "MACD 用快慢均线差观察动能变化。",
          algorithm_basis: "DIF 上穿 DEA 为偏多交叉，下穿为偏空交叉。",
        },
        {
          key: "composite_daily_signal",
          display_name: "综合日线信号",
          category: "composite",
          supported_intervals: ["1d"],
          default_parameters: { buy_score: 4, sell_score: -4, volume_ratio: 1.5, adx_window: 14, trend_adx_threshold: 20 },
          output_series: ["score", "trend_score", "momentum_score", "rsi_score", "mean_reversion_score", "breakout_score", "volume_score", "adx"],
          event_types: ["composite_buy", "composite_sell"],
          description: "综合多个日线指标生成统一买卖点。",
          ...signalEducationFields,
        },
      ];
  await page.route("**/api/market-data/signals/catalog", (route) => route.fulfill({ json: signalCatalog }));
  await page.route("**/api/market-data/signals/batch", async (route) => {
    signalBatchRequestCount += 1;
    const requestBody = route.request().postDataJSON() as { signals?: Array<{ signal_key?: string }> };
    const requestedSignals = requestBody.signals?.map((item) => item.signal_key ?? "") ?? [];
    const signalPayloads: Record<string, unknown> = {
      ema_cross_20_100: {
        signal_key: "ema_cross_20_100",
        display_name: "EMA20/EMA100 金叉死叉",
        parameters: { fast_span: 20, slow_span: 100 },
        latest_state: {
          state: "bullish",
          label: "偏多状态：EMA20 在 EMA100 上方",
          bar_time: options.longHistory ? focusBar.bar_time : "2026-02-01 00:00:00",
          values: { ema20: 34.2, ema100: 32.9 },
        },
        series: [
          {
            name: "EMA20",
            field: "ema20",
            points: options.longHistory
              ? [
                  { bar_time: dailyBars[Math.max(0, 28)].bar_time, value: 23.8 },
                  { bar_time: dailyBars[Math.max(0, 29)].bar_time, value: 24.1 },
                  { bar_time: focusBar.bar_time, value: 24.6 },
                ]
              : [
                  { bar_time: "2026-01-29 00:00:00", value: 32.8 },
                  { bar_time: "2026-01-30 00:00:00", value: 33.4 },
                  { bar_time: "2026-02-01 00:00:00", value: 34.2 },
                ],
          },
          {
            name: "EMA100",
            field: "ema100",
            points: options.longHistory
              ? [
                  { bar_time: dailyBars[Math.max(0, 28)].bar_time, value: 24.2 },
                  { bar_time: dailyBars[Math.max(0, 29)].bar_time, value: 24.15 },
                  { bar_time: focusBar.bar_time, value: 24.0 },
                ]
              : [
                  { bar_time: "2026-01-29 00:00:00", value: 33.1 },
                  { bar_time: "2026-01-30 00:00:00", value: 33.2 },
                  { bar_time: "2026-02-01 00:00:00", value: 32.9 },
                ],
          },
        ],
        events: options.longHistory
          ? [
              {
                bar_time: focusBar.bar_time,
                event_type: "golden_cross",
                label: "买入 / 金叉",
                price: focusBar.close,
                values: { ema20: 24.6, ema100: 24.0 },
              },
            ]
          : [
              {
                bar_time: "2026-01-30 00:00:00",
                event_type: "death_cross",
                label: "卖出 / 死叉",
                price: 34,
                values: { ema20: 33.4, ema100: 33.2 },
              },
              {
                bar_time: "2026-02-01 00:00:00",
                event_type: "golden_cross",
                label: "买入 / 金叉",
                price: 35,
                values: { ema20: 34.2, ema100: 32.9 },
              },
        ],
        warnings: [],
      },
      merla_trend_sma_6_13: {
        signal_key: "merla_trend_sma_6_13",
        display_name: "Merla SMA6/SMA13 趋势",
        parameters: { fast_window: 6, slow_window: 13 },
        latest_state: {
          state: "bullish",
          label: "偏多状态：SMA6 在 SMA13 上方",
          bar_time: options.longHistory ? focusBar.bar_time : "2026-02-01 00:00:00",
          values: { sma6: 34.4, sma13: 33.6 },
        },
        series: [
          {
            name: "SMA6",
            field: "sma6",
            points: options.longHistory
              ? [
                  { bar_time: dailyBars[Math.max(0, 28)].bar_time, value: 23.5 },
                  { bar_time: dailyBars[Math.max(0, 29)].bar_time, value: 24.0 },
                  { bar_time: focusBar.bar_time, value: 24.7 },
                ]
              : [
                  { bar_time: "2026-01-29 00:00:00", value: 33.1 },
                  { bar_time: "2026-01-30 00:00:00", value: 33.7 },
                  { bar_time: "2026-02-01 00:00:00", value: 34.4 },
                ],
          },
          {
            name: "SMA13",
            field: "sma13",
            points: options.longHistory
              ? [
                  { bar_time: dailyBars[Math.max(0, 28)].bar_time, value: 23.8 },
                  { bar_time: dailyBars[Math.max(0, 29)].bar_time, value: 23.9 },
                  { bar_time: focusBar.bar_time, value: 24.1 },
                ]
              : [
                  { bar_time: "2026-01-29 00:00:00", value: 33.4 },
                  { bar_time: "2026-01-30 00:00:00", value: 33.5 },
                  { bar_time: "2026-02-01 00:00:00", value: 33.6 },
                ],
          },
        ],
        events: [
          {
            bar_time: options.longHistory ? focusBar.bar_time : "2026-02-01 00:00:00",
            event_type: "merla_trend_up",
            label: "买入 / 趋势转强",
            price: options.longHistory ? focusBar.close : 35,
            values: { sma6: 34.4, sma13: 33.6 },
          },
        ],
        warnings: [],
      },
      macd_cross_12_26_9: {
        signal_key: "macd_cross_12_26_9",
        display_name: "MACD 金叉死叉",
        parameters: { fast: 12, slow: 26, signal: 9 },
        latest_state: {
          state: "bullish",
          label: "偏多状态：DIF 在 DEA 上方",
          bar_time: "2026-02-01 00:00:00",
          values: { dif: 0.14, dea: 0.1, hist: 0.04 },
        },
        series: [
          {
            name: "DIF",
            field: "dif",
            points: [
              { bar_time: "2026-01-29 00:00:00", value: 0.1 },
              { bar_time: "2026-01-30 00:00:00", value: 0.12 },
              { bar_time: "2026-02-01 00:00:00", value: 0.14 },
            ],
          },
        ],
        events: [
          {
            bar_time: "2026-01-30 00:00:00",
            event_type: "macd_golden_cross",
            label: "买入 / MACD 金叉",
            price: 34,
            values: { dif: 0.12, dea: 0.08, hist: 0.04 },
          },
        ],
        warnings: [],
      },
      composite_daily_signal: {
        signal_key: "composite_daily_signal",
        display_name: "综合日线信号",
        parameters: { buy_score: 4, sell_score: -4, volume_ratio: 1.5, adx_window: 14, trend_adx_threshold: 20 },
        latest_state: {
          state: "bullish",
          label: "偏多状态：综合评分达到买入阈值 4",
          bar_time: "2026-02-01 00:00:00",
          values: { score: 4 },
        },
        series: [
          {
            name: "综合评分",
            field: "score",
            points: [
              { bar_time: "2026-01-29 00:00:00", value: 1 },
              { bar_time: "2026-01-30 00:00:00", value: 2 },
              { bar_time: "2026-02-01 00:00:00", value: 4 },
            ],
          },
        ],
        events: [
          {
            bar_time: "2026-02-01 00:00:00",
            event_type: "composite_buy",
            label: "买入 / 综合信号",
            price: 35,
            values: { score: 4 },
          },
        ],
        warnings: [],
      },
    };
    await route.fulfill({
      json: {
        symbol: "1810.HK",
        interval: "1d",
        provider: "yahoo",
        adjustment_kind: "raw",
        series: requestedSignals.map((signalKey) => signalPayloads[signalKey]).filter(Boolean),
      },
    });
  });
  await page.route("**/api/market-data/instruments", async (route) => {
    await route.fulfill({
      json: [
        {
          symbol: "1810.HK",
          name: "Xiaomi",
          exchange: "HK",
          intervals: ["1d", "15m"],
          last_end_time: "2026-02-01 00:00:00",
        },
      ],
    });
  });
  const chartSummary = {
        symbol: "1810.HK",
        instrument_name: "Xiaomi",
        exchange: "HK",
        asset_type: "equity",
        default_interval: "1d",
        intervals: [
          {
            interval: "1d",
            bar_count: dailyBars.length,
            start_time: dailyBars[0]?.bar_time ?? "2021-01-01 00:00:00",
            end_time: dailyBars[dailyBars.length - 1]?.bar_time ?? "2026-02-01 00:00:00",
            last_ingested_at: "2026-06-12 01:00:00+08:00",
            provider_key: "yahoo",
            provider_name: "Yahoo Finance",
            adjustment_kind: "raw",
            series_id: 8,
          },
        ],
        latest_bar_time: dailyBars[dailyBars.length - 1]?.bar_time ?? "2026-02-01 00:00:00",
        latest_ingested_at: "2026-06-12 01:00:00+08:00",
      };
  if (options.withMinuteBars) {
    const minuteBars = dailyBars.slice(-3).map((bar, index) => ({ ...bar, interval: "15m",
      bar_time: ["2026-02-02 09:30:00", "2026-02-02 09:45:00", "2026-02-02 10:00:00"][index] }));
    chartSummary.intervals.push({ ...chartSummary.intervals[0], interval: "15m", bar_count: 3,
      start_time: minuteBars[0].bar_time, end_time: minuteBars[2].bar_time, series_id: 9 });
    await page.route("**/api/market-data/bars?symbol=1810.HK&interval=15m**", (route) => route.fulfill({ json: minuteBars }));
  }
  await page.route("**/api/market-data/chart-summary?symbol=1810.HK", (route) => route.fulfill({ json: chartSummary }));
  await page.route("**/api/market-data/bars?symbol=1810.HK&interval=1d**", async (route) => {
    await route.fulfill({ json: dailyBars });
  });
  await page.route("**/api/market-data/kline-context?**", (route) => route.fulfill({ json: {
    chart_summary: chartSummary,
  } }));
  await page.route("**/api/market-data/research-catalog", (route) => route.fulfill({ json: {
    indicators: indicatorCatalog, signals: signalCatalog,
  } }));
  await page.route("**/api/macro-data/workspace", (route) => route.fulfill({ json: {
    series: macroSeries, summary: macroSummary,
  } }));
  return {
    getIndicatorBatchRequestCount: () => indicatorBatchRequestCount,
    getSignalBatchRequestCount: () => signalBatchRequestCount,
    getMacroBatchRequestCount: () => macroBatchRequestCount,
  };
}

async function selectKlineViewMode(page: Page, label: "价格" | "宏观" | "叠加") {
  await page
    .getByRole("region", { name: "行情研究上下文" })
    .getByRole("button", { name: label, exact: true })
    .click();
}

async function selectKlineChartOption(page: Page, label: "周期" | "图形" | "指标" | "信号", option: string) {
  if (label !== "周期") {
    const more = page.getByRole("button", { name: "更多设置", exact: true });
    if ((page.viewportSize()?.width ?? 1920) <= 767) await expect(more).toBeVisible();
    if (await more.isVisible() && !await page.getByRole("combobox", { name: `${label}选择` }).isVisible()) await more.click();
  }
  await page.getByRole("combobox", { name: `${label}选择` }).click();
  if (label === "信号") {
    await page.getByRole("button", { name: "清空信号", exact: true }).click();
    if (option === "全部信号") await page.getByRole("button", { name: "选择全部", exact: true }).click();
    else if (option !== "无信号") {
      const names: Record<string, string> = { EMA: "EMA20/EMA100 金叉死叉", SMA: "Merla SMA6/SMA13 趋势", MACD: "MACD 金叉死叉", 综合: "综合日线信号" };
      await page.locator(".ant-select-item-option-content").getByText(names[option] ?? option, { exact: true }).click();
    }
    await page.keyboard.press("Escape");
  } else await page.getByRole("option", { name: option, exact: true }).click();
}

async function openSummaryOnCompactScreen(page: Page) {
  if ((page.viewportSize()?.width ?? 1920) > 1180) return;
  await expect(page.getByTestId("kline-primary-chart").locator("canvas").first()).toBeVisible();
  // 等待响应式状态切换为抽屉，避免点击即将卸载的桌面导航。
  await expect(page.locator("aside#kline-data-panel")).toHaveCount(0);
  const summary = page.getByRole("dialog", { name: "研究数据", exact: true });
  if (!await summary.isVisible()) await selectPanel(page, "研究数据");
  await expect(summary).toBeVisible();
  await expect(summary).toBeInViewport({ ratio: 0.99 });
}

async function selectPanel(page: Page, label: string) {
  await expect(page.locator(".kline-panel-toggle")).toBeVisible();
  const navigation = page.locator(".kline-page-shell .kline-panel-tabs:visible, .ant-drawer-open .kline-panel-tabs:visible");
  if (!await navigation.count()) await page.locator(".kline-panel-toggle").click();
  await expect(navigation).toHaveCount(1);
  const target = navigation.getByRole("tab", { name: label, exact: true });
  if (await target.getAttribute("aria-selected") !== "true") await target.click();
  await expect(page.locator(".ant-drawer:not(.ant-drawer-open) .kline-panel-tabs")).toBeHidden();
  await expect(navigation).toHaveCount(1);
  await expect(navigation.getByRole("tab", { name: label, exact: true })).toHaveAttribute("aria-selected", "true");
}

async function openMode(page: Page, label: "历史定投" | "持仓模拟" | "定投胜率") {
  await selectPanel(page, label);
}

function researchView(panel: Locator, view: "参数设置" | "查看数据") {
  const navigation = panel.locator(".dca-research-navigation");
  return view === "参数设置" ? navigation.getByRole("tab", { name: view, exact: true })
    : navigation.locator('[role="tab"][data-last-result="true"]');
}

async function openResearch(page: Page, view: "参数设置" | "查看数据") {
  const mode = await page.getByRole("region", { name: "定投工作区", exact: true }).getAttribute("data-dca-mode");
  const label = mode === "rolling" ? "定投胜率" : mode === "scenario" ? "持仓模拟" : "历史定投";
  await openMode(page, label);
  await researchView(page.locator(".dca-research-panel"), view).click();
}
async function showSignalInfo(page: Page) {
  if (!(await page.getByTestId("kline-signal-layer-status").isVisible())) await page.getByRole("button", { name: "查看信号说明与数量" }).click();
}

function klineChartSelectedOption(page: Page, label: "周期" | "图形" | "指标" | "信号") {
  return page.getByTestId(`kline-chart-${label}-select`);
}

test("工作台样本区行情研究按钮会跳转到行情研究页", async ({ page }) => {
  await registerWorkbenchMocks(page);
  await registerKlineDataMocks(page, { withMinuteBars: true });

  await page.goto("/market-data");
  await page.locator(".ant-segmented-item", { hasText: "单合约同步" }).click();
  await page.getByPlaceholder("输入代码 / 名称，例如 1810.HK、SPY").click();
  await page.getByRole("button", { name: "查看 Xiaomi 的行情研究" }).first().click();

  await expect(page).toHaveURL(url => url.pathname === "/market-data/kline" && url.searchParams.get("symbol") === "1810.HK" && url.searchParams.get("interval") === "15m");
  await expect(page.getByTestId("kline-primary-chart")).toBeVisible();
  await expect(page.getByRole("button", { name: "价格", exact: true })).toBeVisible();
  await expect(page.locator(".kline-instrument-control input")).toHaveValue("1810.HK");
});

test("顶栏搜索命中合约后仍可进入行情研究页", async ({ page }) => {
  await registerWorkbenchMocks(page);
  await registerKlineDataMocks(page);

  await page.goto("/");
  const topSearch = page.getByRole("textbox", { name: "全局搜索" });
  await topSearch.fill("1810");
  const instrumentResult = page
    .locator('[data-popover-group="instrument"]')
    .locator("[data-popover-row]")
    .filter({ hasText: "Xiaomi" })
    .first();
  await expect(instrumentResult).toContainText("价格结构");
  await expect(instrumentResult).toContainText("可联立观察");
  await instrumentResult.click();

  await expect(page).toHaveURL(/\/market-data\/kline\?symbol=1810\.HK&interval=15m/);
  await expect(page.getByTestId("kline-primary-chart")).toBeVisible();
  await expect(page.getByRole("button", { name: "价格", exact: true })).toBeVisible();
});

test("顶栏搜索空查询会突出研究入口，并可直接进入宏观环境", async ({ page }) => {
  await registerWorkbenchMocks(page);
  const mocks = await registerKlineDataMocks(page);

  await page.goto("/");
  const topSearch = page.getByRole("textbox", { name: "全局搜索" });
  await topSearch.click();

  await expect(page.getByText("研究入口", { exact: true })).toBeVisible();
  await expect(page.locator("[data-popover-row]").filter({ hasText: "价格结构" }).first()).toBeVisible();
  await expect(page.locator("[data-popover-row]").filter({ hasText: "宏观环境" }).first()).toBeVisible();
  await expect(page.locator("[data-popover-row]").filter({ hasText: "联立观察" }).first()).toBeVisible();
  await expect(page.locator('[data-popover-group-label="instrument"]')).toBeVisible();
  await expect(page.locator('[data-popover-group-label="macro_series"]')).toBeVisible();

  await page.locator("[data-popover-row]").filter({ hasText: "宏观环境" }).first().click();

  await expect(page).toHaveURL(/\/market-data\/kline\?.*view=macro.*macro=USD_CNY(?:%2C|,)US_10Y_YIELD|\/market-data\/kline\?view=macro.*macro=USD_CNY(?:%2C|,)US_10Y_YIELD/);
  await expect(page.getByRole("combobox", { name: "宏观图层" })).toBeVisible();
  await expect.poll(() => mocks.getMacroBatchRequestCount()).toBeGreaterThan(0);
});

test("行情研究页可以按需切换趋势指标模板", async ({ page }) => {
  await registerWorkbenchMocks(page);
  const mocks = await registerKlineDataMocks(page);
  await page.setViewportSize({ width: 1920, height: 1080 });

  await page.goto("/market-data/kline?symbol=1810.HK&interval=1d");
  await expect(page.getByTestId("kline-primary-chart")).toBeVisible();
  await expect(page.locator(".kline-command-bar .kline-toolbar-label", { hasText: "窗口" })).toHaveCount(0);
  await expect(page.locator(".kline-command-bar .kline-toolbar-label", { hasText: "周期" })).toHaveCount(0);
  await expect(page.locator(".kline-command-bar .kline-toolbar-label", { hasText: "图形" })).toHaveCount(0);
  await expect(page.locator(".kline-command-bar .kline-toolbar-label", { hasText: "指标" })).toHaveCount(0);
  await expect(page.locator(".kline-command-bar .kline-toolbar-label", { hasText: "信号" })).toHaveCount(0);
  const chartFrameBox = await page.locator(".kline-chart-frame-terminal").boundingBox();
  expect(chartFrameBox?.width ?? 0).toBeGreaterThan(1000);
  expect(chartFrameBox?.height ?? 0).toBeGreaterThan(700);
  const chartToolbar = page.getByRole("toolbar", { name: "K线图工具栏" });
  const context = page.getByRole("toolbar", { name: "行情设置" });
  for (const label of ["周期", "图形", "指标", "信号"]) await expect(context.getByRole("combobox", { name: `${label}选择` })).toHaveCount(1);
  await expect(chartToolbar.getByRole("button", { name: "绘图工具" })).toBeVisible();
  await chartToolbar.getByRole("button", { name: "框选", exact: true }).click();
  await expect(chartToolbar.getByRole("button", { name: "框选", exact: true })).toHaveAttribute("aria-pressed", "true");
  await expect(page.locator(".kline-side-panel-signal-overview")).toContainText("未启用");

  await selectKlineChartOption(page, "指标", "趋势");

  await expect(klineChartSelectedOption(page, "指标")).toContainText("趋势");
  await expect.poll(() => mocks.getIndicatorBatchRequestCount()).toBe(1);
  await expect(page.locator(".kline-backend-price-overlay-line")).toHaveCount(2);
  const trendIndicatorLineColors = await page
    .locator(".kline-backend-price-overlay-line")
    .evaluateAll((nodes) => Array.from(new Set(nodes.map((node) => node.getAttribute("stroke")))));
  expect(trendIndicatorLineColors).toEqual(expect.arrayContaining(["var(--series-amber)", "var(--series-blue)"]));
});

for (const priceCase of [
  { label: "普通股票", divisor: 1, expected: "56.33" },
  { label: "三位报价", divisor: 10, expected: "5.633" },
  { label: "低价标的", divisor: 1000000, expected: "0.00005633" },
]) {
  test(`价格轴按${priceCase.label}精度绘制末价，成交量独立缩写`, async ({ page }) => {
    await registerWorkbenchMocks(page);
    await registerKlineDataMocks(page, { longHistory: true });
    const bars = buildDailyBars(true).map(bar => ({ ...bar,
      open: bar.open / priceCase.divisor, high: bar.high / priceCase.divisor,
      low: bar.low / priceCase.divisor, close: bar.close / priceCase.divisor, adj_close: bar.adj_close / priceCase.divisor,
    }));
    await page.route("**/api/market-data/bars?symbol=1810.HK&interval=1d**", route => route.fulfill({ json: bars }));
    await page.addInitScript(() => {
      const target = window as typeof window & { klineCanvasText: string[] };
      target.klineCanvasText = [];
      const fillText = CanvasRenderingContext2D.prototype.fillText;
      CanvasRenderingContext2D.prototype.fillText = function(text, x, y, maxWidth) {
        if (this.canvas.closest('[data-testid="kline-primary-chart"]') && !target.klineCanvasText.includes(text)) target.klineCanvasText.push(text);
        fillText.call(this, text, x, y, maxWidth);
      };
    });
    await page.setViewportSize({ width: 1600, height: 1000 });
    await page.goto("/market-data/kline?symbol=1810.HK&interval=1d");
    await expect(page.getByTestId("kline-primary-chart").locator("canvas").first()).toBeVisible();
    const drawnText = () => page.evaluate(() => (window as typeof window & { klineCanvasText: string[] }).klineCanvasText);
    await expect.poll(drawnText).toContain(priceCase.expected);
    await expect.poll(drawnText).toContain("2.48M");
    await expect.poll(async () => (await drawnText()).some(text => /^\d+(\.\d+)?M$/.test(text))).toBe(true);
    expect((await drawnText()).includes(`${priceCase.expected}0`)).toBe(false);
    await expect(page.locator(".kline-trading-chart-host")).toHaveCSS("background-color", "rgb(255, 255, 255)");
    await selectKlineChartOption(page, "图形", "收盘线");
    await page.getByRole("button", { name: "放大", exact: true }).click();
    await expect(page.getByTestId("kline-primary-chart").locator("canvas").first()).toBeVisible();
  });
}

for (const width of [390, 1600]) {
  test(`副图在 ${width} 像素支持单独关闭、菜单恢复及记住选择`, async ({ page }) => {
    await page.setViewportSize({ width, height: 1000 });
    await registerWorkbenchMocks(page);
    const mocks = await registerKlineDataMocks(page);
    const errors: string[] = [];
    page.on("pageerror", error => errors.push(error.message));
    await page.goto("/market-data/kline?symbol=1810.HK&interval=1d&signal_key=ema_cross_20_100");
    await expect(page.getByTestId("kline-primary-chart").locator("canvas:visible").first()).toBeVisible();
    await selectKlineChartOption(page, "指标", "趋势");
    if (width <= 767) {
      await page.getByRole("button", { name: "更多设置", exact: true }).click();
      await expect(page.getByRole("combobox", { name: "指标选择" })).not.toBeVisible();
    }
    const macd = page.getByRole("region", { name: "MACD副图", exact: true });
    await expect(macd).toBeVisible();
    await expect(page.getByRole("button", { name: "关闭成交量副图", exact: true })).toBeVisible();
    const chart = page.getByTestId("kline-primary-chart");
    const canvas = await chart.locator("canvas:visible").first().elementHandle();
    await page.getByRole("button", { name: "放大", exact: true }).click();
    const range = page.getByRole("region", { name: "可视区间表现", exact: true }).locator("header > span");
    const dates = width > 1180 ? await range.innerText() : null;
    const indicatorReads = mocks.getIndicatorBatchRequestCount();
    const priceLineCount = await page.locator(".kline-backend-price-overlay-line").count();
    await macd.getByRole("button", { name: "关闭MACD副图", exact: true }).click();
    await expect(macd).toHaveCount(0);
    await expect(page.locator(".kline-backend-price-overlay-line")).toHaveCount(priceLineCount);
    await page.getByRole("button", { name: "关闭成交量副图", exact: true }).click();
    await expect(page.getByTestId("kline-volume-pane-controls")).toHaveCount(0);
    await page.getByRole("button", { name: "管理副图", exact: true }).click();
    const manager = page.getByRole("group", { name: "副图管理", exact: true });
    await expect(manager.getByRole("checkbox", { name: "MACD", exact: true })).not.toBeChecked();
    await expect(manager.getByRole("checkbox", { name: "成交量", exact: true })).not.toBeChecked();
    await manager.getByRole("checkbox", { name: "MACD", exact: true }).check();
    await expect(macd).toBeVisible();
    await manager.getByRole("button", { name: "显示全部副图", exact: true }).click();
    await expect(page.getByTestId("kline-volume-pane-controls")).toBeVisible();
    await manager.getByRole("button", { name: "关闭全部副图", exact: true }).click();
    await expect(macd).toHaveCount(0);
    await expect(page.getByTestId("kline-volume-pane-controls")).toHaveCount(0);
    await page.keyboard.press("Escape");
    expect(await canvas!.evaluate(node => node.isConnected)).toBe(true);
    if (dates) await expect(range).toHaveText(dates);
    expect(mocks.getIndicatorBatchRequestCount()).toBe(indicatorReads);
    await page.reload();
    await expect(chart.locator("canvas:visible").first()).toBeVisible();
    await selectKlineChartOption(page, "指标", "趋势");
    if (width <= 767) {
      await page.getByRole("button", { name: "更多设置", exact: true }).click();
      await expect(page.getByRole("combobox", { name: "指标选择" })).not.toBeVisible();
    }
    await expect(page.getByRole("button", { name: "管理副图", exact: true })).toContainText("副图 0");
    await expect(macd).toHaveCount(0);
    await page.getByRole("button", { name: "管理副图", exact: true }).click();
    await manager.getByRole("button", { name: "显示全部副图", exact: true }).click();
    await page.screenshot({ path: test.info().outputPath(`pane-controls-${width}.png`), animations: "disabled" });
    await page.keyboard.press("Escape");
    await expect(macd).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    expect(errors).toEqual([]);
  });
}

test("K 线切换主题保留画布、股票搜索、可视日期与悬浮导航", async ({ page }) => {
  await registerWorkbenchMocks(page);
  await registerKlineDataMocks(page, { longHistory: true });
  await page.setViewportSize({ width: 1600, height: 1000 });
  let barReads = 0;
  page.on("request", request => { if (request.url().includes("/api/market-data/bars?")) barReads += 1; });
  const errors: string[] = [];
  page.on("pageerror", error => errors.push(error.message));
  await page.goto("/market-data/kline?symbol=1810.HK&interval=1d&signal_key=ema_cross_20_100");
  const chart = page.getByTestId("kline-primary-chart");
  await expect(chart.locator("canvas").first()).toBeVisible();
  await page.getByRole("button", { name: "放大", exact: true }).click();
  const range = page.getByRole("region", { name: "可视区间表现", exact: true }).locator("header > span");
  await expect(range).toContainText(" 至 ");
  const visibleDates = await range.innerText();
  const original = await chart.locator("canvas").first().elementHandle();
  const box = (await chart.boundingBox())!;
  const beforeReads = barReads;
  const search = page.getByPlaceholder("搜索合约代码 / 名称");
  await page.getByRole("button", { name: "展开主导航" }).click();
  await page.getByRole("button", { name: "切换主题" }).click();
  await page.getByRole("menuitem", { name: "经典暖白", exact: true }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "classic-warm");
  const drawer = page.getByRole("dialog", { name: "导航与搜索" });
  await expect(drawer).toBeVisible();
  await drawer.getByRole("button", { name: "Close", exact: true }).click();
  await expect(drawer).not.toBeVisible();
  await expect(page.locator(".kline-trading-chart-host")).toHaveCSS("background-color", "rgb(254, 252, 244)");
  await expect(search).toHaveValue("1810.HK");
  expect(await original!.evaluate(node => node.isConnected)).toBe(true);
  expect(await chart.boundingBox()).toEqual(box);
  await expect(range).toHaveText(visibleDates);
  expect(barReads).toBe(beforeReads);
  expect(errors).toEqual([]);
});

test("十字光标提示保留行情与指标值，移出图表后消失", async ({ page }) => {
  await registerWorkbenchMocks(page);
  await registerKlineDataMocks(page, { longHistory: true });
  await page.setViewportSize({ width: 1600, height: 1000 });
  await page.goto("/market-data/kline?symbol=1810.HK&interval=1d&signal_key=ema_cross_20_100&event_date=2025-01-31");
  await selectKlineChartOption(page, "指标", "趋势");
  const anchor = page.locator(".kline-signal-price-anchor").first();
  await expect(anchor).toBeVisible();
  const point = (await anchor.boundingBox())!;
  const chart = (await page.getByTestId("kline-primary-chart").boundingBox())!;
  await page.mouse.move(point.x + point.width / 2, chart.y + chart.height * .65);
  const tooltip = page.getByTestId("kline-hover-tooltip");
  await expect(tooltip).toContainText("2025-01-31");
  await expect(tooltip).toContainText("24.05");
  await expect(tooltip).toContainText("EMA");
  await page.mouse.move(5, 5);
  await expect(tooltip).toHaveCount(0);
});

async function openRollingPanel(page: Page) {
  await openMode(page, "定投胜率");
  await expect(page.locator(".dca-research-panel")).toBeVisible();
  await expect(page.getByTestId("dca-rolling-study")).toBeVisible();
}

for (const width of [1600, 390]) {
  test(`滚动定投在 ${width}px 原研究面板点击计算并保留独立明细`, async ({ page }) => {
    await page.setViewportSize({ width, height: 1000 });
    await registerWorkbenchMocks(page);
    await registerKlineDataMocks(page);
    const mock = await registerRollingMocks(page, { automatic: true });
    const errors: string[] = [];
    page.on("pageerror", error => errors.push(error.message));
    // React 的 DOM 嵌套诊断只写 console.error，不会触发 pageerror。
    page.on("console", message => { if (message.type() === "error") errors.push(message.text()); });
    await page.goto("/market-data/kline?symbol=1810.HK&interval=1d");
    await expect(page.getByTestId("kline-primary-chart").locator("canvas").first()).toBeVisible();
    expect(mock.contexts).toHaveLength(0);
    await openRollingPanel(page);
    const panel = page.locator(".dca-research-panel");
    const study = page.getByTestId("dca-rolling-study");
    const begin = study.getByRole("button", { name: "开始计算定投胜率", exact: true });
    await expect(begin).toBeEnabled();
    expect(mock.runs).toHaveLength(0);
    await begin.click();
    await expect(study.locator(".dca-rolling-cards article")).toHaveCount(4);
    const exposure = study.getByRole("region", { name: "持有过程中的盈亏时间", exact: true });
    await expect(exposure.locator(".dca-time-cards article")).toHaveCount(4);
    await expect(exposure.getByRole("img")).toHaveCount(4);
    await expect(exposure.getByRole("article", { name: "常规定投盈亏时间", exact: true })).toContainText("平均 432.00 天");
    await exposure.scrollIntoViewIfNeeded();
    await page.screenshot({ path: test.info().outputPath(`rolling-time-exposure-${width}.png`), animations: "disabled" });
    await exposure.locator("summary").getByText("累计时间与连续时间的分布", { exact: true }).click();
    await expect(exposure).toContainText("累计亏损天数 P50 / P90");
    await exposure.locator("summary").getByText("累计时间与连续时间的分布", { exact: true }).click();
    const risk = study.getByLabel("相对常规定投与路径风险");
    await expect(risk.locator("tbody tr.ant-table-row")).toHaveCount(8);
    await expect(risk).toContainText("配对 / 排除");
    await expect(study.locator(".dca-rolling-method")).toContainText("首次回本时间仅统计曾亏损且已首次回本的窗口");
    expect(mock.runs).toHaveLength(1);
    expect(mock.runs[0].automatic).toBe(false);
    expect(mock.contexts[0]).not.toHaveProperty("start_date");
    await expect(researchView(panel, "查看数据")).toHaveAttribute("aria-selected", "true");
    await expect(page.locator(".ant-drawer-open")).toHaveCount(0);
    if (width > 1180) {
      await expect(panel).not.toHaveClass(/is-expanded/);
      const chartBox = (await page.getByTestId("kline-primary-chart").boundingBox())!;
      const panelBox = (await panel.boundingBox())!;
      expect(chartBox.x + chartBox.width).toBeLessThanOrEqual(panelBox.x + 1);
    }
    await study.getByRole("combobox", { name: "定投胜率持有期限" }).fill("13个月");
    await page.locator(".ant-select-item-option-content").getByText("1年1个月（13个月）", { exact: true }).click();
    await expect(study.getByRole("heading", { name: "1年1个月的结果分布", exact: true })).toBeVisible();
    await expect(exposure.getByRole("heading", { name: "持有1年1个月 · 盈亏时间", exact: true })).toBeVisible();
    await expect(exposure.getByRole("article", { name: "常规定投盈亏时间", exact: true })).toContainText("平均 234.00 天");
    expect(mock.runs).toHaveLength(1);
    await study.getByRole("button", { name: "查看期末最低收益率窗口明细", exact: true }).click();
    await expect(study.getByRole("region", { name: "胜率窗口明细", exact: true })).toBeVisible();
    await expect(page.getByRole("region", { name: "定投工作区", exact: true })).toHaveAttribute("data-dca-mode", "rolling");
    await study.getByRole("button", { name: "返回胜率结果", exact: true }).click();
    await expect(study.getByRole("heading", { name: "1年1个月的结果分布", exact: true })).toBeVisible();
    await page.screenshot({ path: test.info().outputPath(`rolling-panel-${width}.png`), animations: "disabled" });
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    expect(errors).toEqual([]);
  });
}

test("滚动定投与历史、模拟持仓的参数和数据互不影响", async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 1000 });
  await registerWorkbenchMocks(page);
  await registerKlineDataMocks(page);
  await registerScenarioMocks(page);
  const mock = await registerRollingMocks(page);
  await page.goto("/market-data/kline?symbol=1810.HK&interval=1d");
  await selectPanel(page, "历史定投");
  const panel = page.locator(".dca-research-panel");
  await researchView(panel, "参数设置").click();
  await panel.getByLabel("定投方式", { exact: true }).selectOption("quantity");
  await panel.getByRole("combobox", { name: "基准数量方式", exact: true }).selectOption("custom");
  await panel.getByRole("spinbutton", { name: "每期基准股数（股／份）", exact: true }).fill("1200");
  await panel.getByRole("button", { name: "应用并重新计算", exact: true }).click();
  await researchView(panel, "参数设置").click();
  await openMode(page, "持仓模拟");
  await panel.getByLabel("当前持仓总成本（含已付买入费用）", { exact: true }).fill("456789");
  await openMode(page, "定投胜率");
  const study = page.getByTestId("dca-rolling-study");
  await expect(study.getByRole("button", { name: "修改胜率参数", exact: true })).toBeEnabled();
  await study.getByRole("button", { name: "修改胜率参数", exact: true }).click();
  await study.getByLabel("定投方式", { exact: true }).selectOption("quantity");
  await study.getByRole("combobox", { name: "基准数量方式", exact: true }).selectOption("custom");
  await study.getByRole("spinbutton", { name: "每期基准股数（股／份）", exact: true }).fill("800");
  await openMode(page, "持仓模拟");
  await expect(panel.getByLabel("当前持仓总成本（含已付买入费用）", { exact: true })).toHaveValue("456789");
  await openMode(page, "历史定投");
  await expect(panel.getByRole("spinbutton", { name: "每期基准股数（股／份）", exact: true })).toHaveValue("1200");
  await openMode(page, "定投胜率");
  await expect(study.getByRole("spinbutton", { name: "每期基准股数（股／份）", exact: true })).toHaveValue("800");
  await study.getByRole("button", { name: "保存胜率参数", exact: true }).click();
  await expect(study.getByRole("button", { name: "开始计算定投胜率", exact: true })).toBeEnabled();
  await study.getByRole("button", { name: "开始计算定投胜率", exact: true }).click();
  await expect(study.locator(".dca-rolling-cards article")).toHaveCount(4);
  expect(mock.runs[0].base_quantity).toBe(800);
  await openMode(page, "历史定投");
  await expect(panel.getByRole("spinbutton", { name: "每期基准股数（股／份）", exact: true })).toHaveValue("1200");
  await openMode(page, "定投胜率");
  await expect(study.locator(".dca-rolling-cards article")).toHaveCount(4);
  expect(mock.runs).toHaveLength(1);
});

test("滚动定投后台进度持续更新，切换模式不取消也不抢回结果", async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 1000 });
  await registerWorkbenchMocks(page);
  await registerKlineDataMocks(page);
  await registerRollingMocks(page);
  await page.addInitScript(result => {
    const original = window.fetch.bind(window);
    const encoder = new TextEncoder();
    const state = { runs: 0, progress: (completed: number) => { void completed; }, finish: () => {} };
    Reflect.set(window, "__rollingTest", state);
    window.fetch = async (input, init) => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      if (!url.endsWith("/api/market-data/dca-rolling")) return original(input, init);
      state.runs += 1;
      const stream = new ReadableStream<Uint8Array>({ start(controller) {
        const abort = () => controller.error(new DOMException("cancelled", "AbortError"));
        init?.signal?.addEventListener("abort", abort, { once: true });
        state.progress = completed => controller.enqueue(encoder.encode(JSON.stringify({ type: "progress", completed, total: 2700, elapsed_ms: completed,
          progress_pct: completed ? 50 : 0, remaining_ms: completed ? 12345 : null, stage: completed ? "computing" : "preparing" }) + "\n"));
        state.finish = () => { init?.signal?.removeEventListener("abort", abort); controller.enqueue(encoder.encode(JSON.stringify({ type: "result", data: result }) + "\n")); controller.close(); };
        state.progress(0);
      } });
      return new Response(stream, { headers: { "Content-Type": "application/x-ndjson" } });
    };
  }, rollingFixture(DEFAULT_DCA_PARAMETERS));
  await page.goto("/market-data/kline?symbol=1810.HK&interval=1d");
  await openRollingPanel(page);
  const study = page.getByTestId("dca-rolling-study");
  await expect(study.getByRole("button", { name: "开始计算定投胜率", exact: true })).toBeEnabled();
  await study.getByRole("button", { name: "开始计算定投胜率", exact: true }).click();
  await expect(study.getByRole("status", { name: "滚动定投计算进度" })).toBeVisible();
  await page.evaluate(() => Reflect.get(window, "__rollingTest").progress(600));
  await expect(study).toContainText("600 / 2,700");
  await expect(study.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "50");
  await expect(study).toContainText("预计还需 13 秒");
  await openMode(page, "历史定投");
  await expect(page.getByLabel("定投算法", { exact: true })).toHaveValue("fixed");
  await page.evaluate(() => Reflect.get(window, "__rollingTest").progress(1200));
  await expect(page.getByRole("region", { name: "定投工作区", exact: true })).toContainText("胜率计算 1200/2700");
  await page.evaluate(() => Reflect.get(window, "__rollingTest").finish());
  await expect(page.getByRole("region", { name: "定投工作区", exact: true })).toHaveAttribute("data-dca-mode", "history");
  await openMode(page, "定投胜率");
  await expect(study.locator(".dca-rolling-cards article")).toHaveCount(4);
  expect(await page.evaluate(() => Reflect.get(window, "__rollingTest").runs)).toBe(1);
  await study.getByRole("button", { name: "检查行情并更新", exact: true }).click();
  await expect(study.getByRole("button", { name: "取消胜率计算", exact: true })).toBeVisible();
  await page.evaluate(() => Reflect.get(window, "__rollingTest").progress(400));
  await expect(study).toContainText("400 / 2,700");
  await study.getByRole("button", { name: "取消胜率计算", exact: true }).click();
  await expect(study).toContainText("计算已取消");
  await expect(study.locator(".dca-rolling-cards article")).toHaveCount(0);
});

test("滚动定投结果缓存可直接查看，404 提示更新接口而非裸 Not Found", async ({ page }) => {
  await registerWorkbenchMocks(page);
  await registerKlineDataMocks(page);
  const mock = await registerRollingMocks(page, { cached: true });
  await page.goto("/market-data/kline?symbol=1810.HK&interval=1d");
  await openRollingPanel(page);
  const study = page.getByTestId("dca-rolling-study");
  await expect(study).toContainText("已复用缓存");
  expect(mock.runs).toHaveLength(0);
  await page.route("**/api/market-data/dca-rolling-context", route => route.fulfill({ status: 404, json: { detail: "Not Found" } }));
  await page.reload();
  await openRollingPanel(page);
  await expect(study.getByRole("alert").filter({ hasText: "定投胜率暂不可用" })).toContainText("请重启后端 API 后重试");
  await expect(study.getByRole("button", { name: "重试计算", exact: true })).toBeVisible();
});

test("K 线工具栏时间范围下拉支持半年至十年并同步可视区间", async ({ page }) => {
  await registerWorkbenchMocks(page);
  await registerKlineDataMocks(page, { longHistory: true });
  await page.setViewportSize({ width: 1280, height: 900 });
  const start = Date.parse("2016-01-01T00:00:00Z");
  const end = Date.parse("2026-10-23T00:00:00Z");
  const bars = Array.from({ length: (end - start) / 86400000 + 1 }, (_, index) => ({
    ...buildDailyBars(false)[0], bar_time: `${new Date(start + index * 86400000).toISOString().slice(0, 10)} 00:00:00`,
  }));
  await page.route("**/api/market-data/bars?symbol=1810.HK&interval=1d**", (route) => route.fulfill({ json: bars }));
  const comparisons: URLSearchParams[] = [];
  page.on("request", (request) => {
    if (request.url().includes("/period-comparison?")) comparisons.push(new URL(request.url()).searchParams);
  });
  await page.goto("/market-data/kline?symbol=1810.HK&interval=1d&event_date=2016-02-01");
  await expect(page.getByTestId("kline-primary-chart").locator("canvas").first()).toBeVisible();
  await expect.poll(() => comparisons.length).toBeGreaterThan(0);
  const toolbar = page.getByRole("toolbar", { name: "K线图工具栏" });
  const rangeButton = page.getByTestId("kline-time-range-button");
  await expect(rangeButton).toHaveAccessibleName("时间范围");
  const researchBox = await page.getByRole("button", { name: "显示盈利退出窗口", exact: true }).boundingBox();
  const rangeBox = await rangeButton.boundingBox();
  expect(researchBox).not.toBeNull();
  expect(rangeBox).not.toBeNull();
  expect(rangeBox!.x + rangeBox!.width).toBeLessThanOrEqual(researchBox!.x);
  expect(Math.abs(rangeBox!.y - researchBox!.y)).toBeLessThanOrEqual(2);
  for (const [label, date] of [
    ["最近半年", "2026-04-23"], ["一年", "2025-10-23"], ["两年", "2024-10-23"],
    ["三年", "2023-10-23"], ["五年", "2021-10-23"], ["十年", "2016-10-23"],
  ]) {
    await rangeButton.click();
    await expect(page.getByRole("menuitem")).toHaveCount(6);
    await page.getByRole("menuitem", { name: label, exact: true }).click();
    await expect(rangeButton).toHaveText(`${label} ▾`);
    await expect(rangeButton).toHaveAccessibleName(`时间范围：${label}`);
    await expect.poll(() => {
      const query = comparisons.at(-1);
      return query?.get("end_date") === "2026-10-23"
        && Math.abs(Date.parse(query.get("start_date") ?? "") - Date.parse(date)) <= 86400000;
    }).toBe(true);
  }
  const longRangeStart = comparisons.at(-1)?.get("start_date");
  await rangeButton.click();
  await expect(page.locator(".ant-dropdown-menu-item-selected")).toHaveText("十年");
  await page.keyboard.press("Escape");
  await toolbar.getByRole("button", { name: "放大", exact: true }).click();
  await expect.poll(() => comparisons.at(-1)?.get("start_date")).not.toBe(longRangeStart);
  await expect(rangeButton).toHaveText("时间范围 ▾");
  await page.setViewportSize({ width: 390, height: 900 });
  await rangeButton.click();
  await page.getByRole("menuitem", { name: "一年", exact: true }).click();
  await expect(rangeButton).toHaveText("一年 ▾");
  const chart = (await page.getByTestId("kline-primary-chart").boundingBox())!;
  await page.mouse.move(chart.x + chart.width * .4, chart.y + chart.height * .4);
  await page.mouse.down();
  await page.mouse.move(chart.x + chart.width * .7, chart.y + chart.height * .4, { steps: 8 });
  await page.mouse.up();
  await expect(rangeButton).toHaveText("时间范围 ▾");
});

test("任意定投区间的盈亏时间跟随全部时间菜单、缩放和手动拖动，并保留显式固定", async ({ page }) => {
  await registerWorkbenchMocks(page);
  await registerKlineDataMocks(page, { longHistory: true });
  const rolling = await registerRollingMocks(page);
  await page.setViewportSize({ width: 1600, height: 1000 });
  const first = Date.parse("2016-01-01T00:00:00Z"), last = Date.parse("2026-10-23T00:00:00Z");
  const bars = Array.from({ length: (last - first) / 86400000 + 1 }, (_, index) => ({
    ...buildDailyBars(false)[0], bar_time: `${new Date(first + index * 86400000).toISOString().slice(0, 10)} 00:00:00`,
  }));
  await page.route("**/api/market-data/bars?symbol=1810.HK&interval=1d**", route => route.fulfill({ json: bars }));
  const requests: Record<string, unknown>[] = [], errors: string[] = [];
  page.on("pageerror", error => errors.push(error.message));
  page.on("console", message => { if (message.type() === "error") errors.push(message.text()); });
  const intervalResponse = (body: Record<string, unknown>) => {
    const data = dcaResponse(body);
    const days = Math.round((Date.parse(String(body.end_date)) - Date.parse(String(body.start_date))) / 86400000) + 1;
    data.strategies.forEach((row, index) => {
      const profitable = Math.floor(days * (.4 + index * .1)), losing = days - profitable - 1;
      Object.assign(row.account_metrics, { observed_days: days, profit_days: profitable, flat_days: 1, loss_days: losing,
        profit_time_pct: profitable / days * 100, flat_time_pct: 100 / days, loss_time_pct: losing / days * 100,
        longest_profit_days: profitable, longest_loss_days: losing });
    });
    return data;
  };
  await page.route("**/api/market-data/dca-comparison", async route => {
    const body = route.request().postDataJSON();
    requests.push(body);
    await route.fulfill({ json: intervalResponse(body) });
  });
  await page.route("**/api/market-data/dca-details", async route => {
    const body = route.request().postDataJSON(), data = dcaDetailsResponse(body);
    data.result = intervalResponse(body).strategies.find(row => row.strategy === body.strategy)!;
    await route.fulfill({ json: data });
  });
  await page.goto("/market-data/kline?symbol=1810.HK&interval=1d");
  const summary = page.getByRole("region", { name: "定投收益对比", exact: true });
  await expect(summary.locator(".kline-dca-time-summary .dca-time-bar")).toHaveCount(4);
  await summary.getByRole("button", { name: "打开定投分析", exact: true }).click();
  const panel = page.locator(".dca-research-panel");
  const exposure = panel.getByRole("region", { name: "当前区间盈亏时间", exact: true });
  await expect(exposure.locator("article")).toHaveCount(4);
  await expect(panel.getByRole("button", { name: "固定回测区间", exact: true })).toBeVisible();
  for (const [label, date] of [
    ["最近半年", "2026-04-23"], ["一年", "2025-10-23"], ["两年", "2024-10-23"],
    ["三年", "2023-10-23"], ["五年", "2021-10-23"], ["十年", "2016-10-23"],
  ]) {
    await page.getByTestId("kline-time-range-button").click();
    await page.getByRole("menuitem", { name: label, exact: true }).click();
    await expect.poll(() => requests.at(-1)?.end_date === "2026-10-23"
      && Math.abs(Date.parse(String(requests.at(-1)?.start_date)) - Date.parse(date)) <= 86400000).toBe(true);
    const body = requests.at(-1)!;
    const days = Math.round((Date.parse(String(body.end_date)) - Date.parse(String(body.start_date))) / 86400000) + 1;
    await expect(exposure).toContainText(`${body.start_date} ～ ${body.end_date}`);
    await expect(exposure.locator("article").filter({ hasText: `观察 ${days.toLocaleString()} 天` })).toHaveCount(4);
  }
  const longStart = requests.at(-1)?.start_date;
  await page.getByRole("button", { name: "放大", exact: true }).click();
  await expect.poll(() => requests.at(-1)?.start_date).not.toBe(longStart);
  const beforeDrag = JSON.stringify([requests.at(-1)?.start_date, requests.at(-1)?.end_date]);
  const chart = (await page.getByTestId("kline-primary-chart").boundingBox())!;
  await page.mouse.move(chart.x + chart.width * .45, chart.y + chart.height * .4);
  await page.mouse.down();
  await page.mouse.move(chart.x + chart.width * .65, chart.y + chart.height * .4, { steps: 8 });
  await page.mouse.up();
  await expect.poll(() => JSON.stringify([requests.at(-1)?.start_date, requests.at(-1)?.end_date])).not.toBe(beforeDrag);
  await expect.poll(async () => {
    const latest = requests.at(-1)!;
    return (await exposure.innerText()).includes(`${latest.start_date} ～ ${latest.end_date}`);
  }).toBe(true);
  const dragged = requests.at(-1)!;
  await expect(exposure).toContainText(`${dragged.start_date} ～ ${dragged.end_date}`);
  await exposure.scrollIntoViewIfNeeded();
  await page.screenshot({ path: test.info().outputPath("arbitrary-interval-exposure.png"), animations: "disabled" });
  await panel.getByRole("button", { name: "固定回测区间", exact: true }).click();
  await page.getByRole("button", { name: "放大", exact: true }).click();
  await expect(panel.getByRole("button", { name: "跟随可视区间", exact: true })).toBeVisible();
  await expect(exposure).toContainText(`${dragged.start_date} ～ ${dragged.end_date}`);
  await panel.getByRole("button", { name: "跟随可视区间", exact: true }).click();
  await expect.poll(() => requests.at(-1)?.start_date).not.toBe(dragged.start_date);
  await openRollingPanel(page);
  const rollingInterval = page.getByTestId("dca-rolling-study").getByRole("region", { name: "当前区间盈亏时间", exact: true });
  await expect(rollingInterval).toHaveCount(0);
  await page.getByTestId("kline-time-range-button").click();
  await page.getByRole("menuitem", { name: "最近半年", exact: true }).click();
  await expect(rollingInterval).toHaveCount(0);
  await openMode(page, "历史定投");
  await expect.poll(() => Math.abs(Date.parse(String(requests.at(-1)?.start_date)) - Date.parse("2026-04-23")) <= 86400000).toBe(true);
  await expect(exposure).toContainText(`${requests.at(-1)?.start_date} ～ ${requests.at(-1)?.end_date}`);
  expect(rolling.runs).toHaveLength(0);
  expect(errors).toEqual([]);
});

test("K 线菜单逐层退出并将焦点还给入口，研究面板与全屏保持", async ({ page }) => {
  await registerWorkbenchMocks(page);
  await registerKlineDataMocks(page, { longHistory: true });
  await page.setViewportSize({ width: 1920, height: 1080 });
  await page.goto("/market-data/kline?symbol=1810.HK&interval=1d&signal_key=ema_cross_20_100");
  await expect(page.getByTestId("kline-primary-chart").locator("canvas").first()).toBeVisible();
  await openResearch(page, "参数设置");
  const panel = page.locator(".dca-research-panel");
  const panes = page.getByRole("button", { name: "管理副图" });
  await panes.click();
  await page.getByRole("checkbox", { name: "成交量", exact: true }).focus();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("group", { name: "副图管理" })).toBeHidden();
  await expect(panel).toBeVisible();
  await expect(panes).toBeFocused();
  const drawing = page.getByRole("button", { name: "绘图工具" });
  await drawing.click();
  await expect(page.getByRole("menu")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("menu")).toBeHidden();
  await expect(panel).toBeVisible();
  await expect(drawing).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(panel).toBeHidden();

  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole("button", { name: "全屏看图", exact: true }).click();
  const settings = page.getByRole("button", { name: "更多设置", exact: true });
  await settings.click();
  await page.getByRole("button", { name: "查看信号说明与数量" }).click();
  await expect(page.getByTestId("kline-signal-education-popover")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByTestId("kline-signal-education-popover")).toBeHidden();
  await expect(page.getByRole("combobox", { name: "指标选择" })).toBeVisible();
  await page.getByRole("combobox", { name: "指标选择" }).click();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("combobox", { name: "指标选择" })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("combobox", { name: "指标选择" })).toBeHidden();
  await expect(settings).toBeFocused();
  await expect(page.locator(".kline-page-shell")).toHaveClass(/is-workspace-fullscreen/);
  await page.keyboard.press("Escape");
  await expect(page.locator(".kline-page-shell")).not.toHaveClass(/is-workspace-fullscreen/);
});

for (const width of [390, 1920]) {
  test(`统一研究入口与独立盈利窗口状态 ${width}px`, async ({ page }) => {
    await registerWorkbenchMocks(page);
    await registerKlineDataMocks(page, { longHistory: true });
    const rolling = await registerRollingMocks(page);
    const scenario = await registerScenarioMocks(page);
    await page.setViewportSize({ width, height: 900 });
    await page.goto("/market-data/kline?symbol=1810.HK&interval=1d");
    const toolbar = page.getByRole("region", { name: "定投工作区", exact: true });
    const navigation = page.getByRole("tablist", { name: "研究面板", exact: true });
    await expect(toolbar.getByRole("tablist")).toHaveCount(0);
    if (width > 1180) {
      const workspaceBox = (await toolbar.boundingBox())!;
      const toggleBox = (await page.locator(".kline-panel-toggle").boundingBox())!;
      expect(toggleBox.x - (workspaceBox.x + workspaceBox.width)).toBeLessThan(20);
      expect(toggleBox.x).toBeGreaterThanOrEqual(workspaceBox.x + workspaceBox.width);
    }
    const panel = page.locator(".dca-research-panel");
    const close = async () => {
      if (width <= 1180) await panel.getByRole("button", { name: "返回图表", exact: true }).click();
      else await page.getByRole("button", { name: "收起定投面板", exact: true }).click();
      await expect(panel).toBeHidden();
    };
    const exit = toolbar.getByRole("button", { name: "显示盈利退出窗口", exact: true });
    await expect(toolbar.getByRole("radiogroup", { name: "定投模式" })).toHaveCount(0);
    await openMode(page, "历史定投");
    await expect(toolbar).toHaveAttribute("data-dca-mode", "history");
    await expect(exit).toHaveAttribute("aria-pressed", "true");
    await expect(panel.getByRole("radio", { name: "常规定投", exact: true })).toBeChecked();
    const intervalCards = panel.getByRole("region", { name: "当前区间盈亏时间" });
    await intervalCards.getByRole("article", { name: "支付宝涨跌幅区间盈亏时间" }).locator(".dca-time-bar").click();
    await expect(toolbar.getByLabel("定投算法", { exact: true })).toHaveValue("alipay_change");
    await expect(intervalCards.getByRole("button", { name: "支付宝涨跌幅", exact: true })).toHaveAttribute("aria-pressed", "true");
    await panel.getByRole("radio", { name: "蛋卷智能定投", exact: true }).locator("xpath=ancestor::label").click();
    await close();
    await expect(toolbar.getByLabel("定投算法", { exact: true })).toHaveValue("danjuan");
    await toolbar.getByLabel("定投算法", { exact: true }).selectOption("fixed");
    await openMode(page, "历史定投");
    await expect(panel.getByRole("radio", { name: "常规定投", exact: true })).toBeChecked();
    await expect(navigation.getByRole("tab", { name: "历史定投", exact: true })).toHaveAttribute("aria-selected", "true");
    await close();
    await expect(exit).toHaveAttribute("aria-pressed", "false");
    await expect(panel).toBeHidden();
    await expect(navigation).toHaveCount(0);
    await exit.click();
    await expect(exit).toHaveAttribute("aria-pressed", "true");
    await openMode(page, "定投胜率");
    await expect(toolbar).toHaveAttribute("data-dca-mode", "rolling");
    if (width > 1180) {
      await page.getByRole("button", { name: "收起定投面板" }).click();
      await expect(panel).toBeHidden();
      await page.getByRole("button", { name: "展开定投面板" }).click();
      await expect(panel).toBeVisible();
      await expect(toolbar).toHaveAttribute("data-dca-mode", "rolling");
    }
    await close();
    await expect(exit).toHaveAttribute("aria-pressed", "false");
    await exit.click();
    await expect(exit).toHaveAttribute("aria-pressed", "true");
    await selectPanel(page, "研究数据");
    await expect(toolbar).toHaveAttribute("data-dca-mode", "rolling");
    await expect(page.getByRole("region", { name: "定投收益对比", exact: true })).toContainText("历史定投对比");
    await expect(page.getByRole("region", { name: "定投收益对比", exact: true })).toContainText("12.50%");
    await openMode(page, "持仓模拟");
    await expect(toolbar).toHaveAttribute("data-dca-mode", "scenario");
    await expect(researchView(panel, "参数设置")).toHaveAttribute("aria-selected", "true");
    await close();
    await selectPanel(page, "研究数据");
    await expect(toolbar).toHaveAttribute("data-dca-mode", "scenario");
    await expect(page.getByRole("region", { name: "定投收益对比", exact: true })).toContainText("历史定投对比");
    await expect(page.getByRole("region", { name: "定投收益对比", exact: true })).toContainText("12.50%");
    await openMode(page, "历史定投");
    await close();
    await expect(exit).toHaveAttribute("aria-pressed", "true");
    await exit.click();
    await openMode(page, "定投胜率");
    await close();
    await expect(exit).toHaveAttribute("aria-pressed", "true");
    expect(rolling.runs).toHaveLength(0);
    expect(scenario.requests).toHaveLength(0);
  });

  test(`面板入口直达各研究并返回研究数据，保留参数与阅读位置 ${width}px`, async ({ page }, testInfo) => {
    await registerWorkbenchMocks(page);
    await registerKlineDataMocks(page, { longHistory: true });
    const rolling = await registerRollingMocks(page);
    const scenario = await registerScenarioMocks(page);
    await page.setViewportSize({ width, height: 900 });
    await page.goto("/market-data/kline?symbol=1810.HK&interval=1d&signal_key=ema_cross_20_100");
    await expect(page.getByTestId("kline-primary-chart").locator("canvas").first()).toBeVisible();
    const panel = page.locator(".dca-research-panel");
    const navigation = page.getByRole("tablist", { name: "研究面板", exact: true });
    await openSummaryOnCompactScreen(page);
    await expect(navigation.getByRole("tab")).toHaveText(["研究数据", "历史定投", "定投胜率", "持仓模拟"]);
    const jump = async (name: string) => {
      await selectPanel(page, name);
      await expect(navigation.getByRole("tab", { name, exact: true })).toHaveAttribute("aria-selected", "true");
      await expect(navigation.getByRole("tab", { selected: true })).toHaveCount(1);
      const boxes = await navigation.getByRole("tab").evaluateAll(nodes => nodes.map(node => node.getBoundingClientRect().y));
      expect(Math.max(...boxes) - Math.min(...boxes)).toBeLessThanOrEqual(1);
      expect((await navigation.boundingBox())!.height).toBeLessThanOrEqual(38);
      if (name !== "研究数据") expect((await panel.locator(".dca-research-header").boundingBox())!.height).toBeLessThanOrEqual(40);
    };
    await expect(page.getByRole("button", { name: "面板选择", exact: true })).toHaveCount(0);
    await jump("历史定投");
    await expect(panel).toBeVisible();
    await expect(researchView(panel, "查看数据")).toHaveAttribute("aria-selected", "true");
    await researchView(panel, "参数设置").click();
    await panel.getByLabel("定投方式", { exact: true }).selectOption("quantity");
  await panel.getByLabel("基准数量方式", { exact: true }).selectOption("custom");
    await panel.getByLabel("每期基准股数（股／份）", { exact: true }).fill("43210");
    await researchView(panel, "查看数据").click();
    await showResearchData(page);
    await expect(panel).toBeHidden();
    await expect(page.getByLabel("信号数据面板", { exact: true })).toBeVisible();
    if (width <= 1180) await page.getByRole("dialog", { name: "研究数据", exact: true }).getByRole("button", { name: "Close", exact: true }).click();
    await jump("历史定投");
    await expect(researchView(panel, "查看数据")).toHaveAttribute("aria-selected", "true");
    await researchView(panel, "参数设置").click();
    await expect(panel.getByLabel("每期基准股数（股／份）", { exact: true })).toHaveValue("43210");
    await closeDcaPanel(page);
    await jump("持仓模拟");
    await expect(page.getByRole("region", { name: "定投工作区", exact: true })).toHaveAttribute("data-dca-mode", "scenario");
    await expect(researchView(panel, "参数设置")).toHaveAttribute("aria-selected", "true");
    await closeDcaPanel(page);
    await jump("定投胜率");
    await expect(page.getByRole("region", { name: "定投工作区", exact: true })).toHaveAttribute("data-dca-mode", "rolling");
    await expect(researchView(panel, "参数设置")).toHaveAttribute("aria-selected", "true");
    await testInfo.attach("面板导航", { body: await page.screenshot(), contentType: "image/png" });
    await showResearchData(page);
    await expect(page.getByLabel("信号数据面板", { exact: true })).toBeVisible();
    expect(rolling.runs).toHaveLength(0);
    expect(scenario.requests).toHaveLength(0);
    if (width > 1180) {
      await jump("历史定投");
      await page.getByRole("button", { name: "宏观", exact: true }).click();
      await expect(panel).toBeHidden();
      await selectPanel(page, "研究数据");
      await expect(navigation.getByRole("tab")).toHaveCount(4);
      await expect(navigation.getByRole("tab", { name: "历史定投", exact: true })).toBeDisabled();
      await expect(navigation.getByRole("tab", { name: "定投胜率", exact: true })).toBeDisabled();
      await expect(navigation.getByRole("tab", { name: "持仓模拟", exact: true })).toBeDisabled();
      await page.getByRole("button", { name: "价格", exact: true }).click();
      await jump("历史定投");
      await expect(panel.getByLabel("每期基准股数（股／份）", { exact: true })).toHaveValue("43210");
      await panel.locator(".kline-panel-tabs").getByRole("tab", { selected: true }).dblclick();
      await jump("定投胜率");
      await expect(panel).toHaveClass(/is-expanded/);
      await jump("持仓模拟");
      await expect(panel).toHaveClass(/is-expanded/);
      await page.screenshot({ path: testInfo.outputPath("panel-tabs-expanded.png"), animations: "disabled" });
      await navigation.getByRole("tab", { name: "持仓模拟", exact: true }).focus();
      await page.keyboard.press("Home");
      await expect(panel).toBeHidden();
      await expect(navigation).toHaveCount(1);
      await expect(navigation.getByRole("tab", { name: "研究数据", exact: true })).toHaveAttribute("aria-selected", "true");
      await navigation.getByRole("tab", { name: "研究数据", exact: true }).focus();
      await page.keyboard.press("ArrowRight");
      await expect(navigation.getByRole("tab", { name: "历史定投", exact: true })).toHaveAttribute("aria-selected", "true");
      await expect(navigation.getByRole("tab", { name: "历史定投", exact: true })).toBeFocused();
    }
    await page.screenshot({ path: testInfo.outputPath(`panel-tabs-${width}.png`), animations: "disabled" });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  });
}

test("研究数据抽屉切回桌面后可以收起，更多设置跨断点不会残留", async ({ page }) => {
  await registerWorkbenchMocks(page);
  await registerKlineDataMocks(page, { longHistory: true });
  await page.setViewportSize({ width: 390, height: 900 });
  await page.goto("/market-data/kline?symbol=1810.HK&interval=1d");
  await openSummaryOnCompactScreen(page);
  await page.getByRole("button", { name: "查看常规定投收益与执行明细", exact: true }).click();
  const research = page.locator(".dca-research-panel");
  await expect(research).toBeVisible();
  await expect(page.getByRole("dialog", { name: "研究数据", exact: true })).toBeHidden();
  await expect(research).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(research).toBeHidden();
  await expect(page.getByRole("dialog", { name: "研究数据", exact: true })).toBeHidden();
  await selectPanel(page, "研究数据");
  await expect(page.getByRole("dialog", { name: "研究数据", exact: true })).toBeVisible();
  await page.setViewportSize({ width: 1920, height: 1080 });
  const summary = page.getByLabel("信号数据面板", { exact: true });
  await expect(summary).toBeVisible();
  await page.getByRole("button", { name: "收起数据面板", exact: true }).click();
  await expect(summary).toBeHidden();
  await page.setViewportSize({ width: 390, height: 900 });
  await page.getByRole("button", { name: "更多设置", exact: true }).click();
  await expect(page.getByRole("combobox", { name: "图形选择" })).toBeVisible();
  await page.setViewportSize({ width: 1920, height: 1080 });
  await page.setViewportSize({ width: 390, height: 900 });
  await expect(page.getByRole("combobox", { name: "图形选择" })).toBeHidden();
  await page.getByRole("button", { name: "全屏看图", exact: true }).click();
  await selectPanel(page, "研究数据");
  await page.setViewportSize({ width: 1920, height: 1080 });
  await expect(page.getByRole("dialog", { name: "研究数据", exact: true })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog", { name: "研究数据", exact: true })).toBeHidden();
  await expect(page.locator(".kline-page-shell")).toHaveClass(/is-workspace-fullscreen/);
  await page.keyboard.press("Escape");
  await expect(page.locator(".kline-page-shell")).not.toHaveClass(/is-workspace-fullscreen/);
});

test("K 线数据面板可收起扩宽且全屏支持按钮和 Esc 退出", async ({ page }) => {
  await registerWorkbenchMocks(page);
  await registerKlineDataMocks(page, { longHistory: true });
  await page.setViewportSize({ width: 1920, height: 1080 });
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto("/market-data/kline?symbol=1810.HK&interval=1d&signal_key=ema_cross_20_100");
  const frame = page.locator(".kline-chart-frame-terminal");
  const chart = page.getByTestId("kline-primary-chart");
  const panel = page.getByRole("complementary", { name: "信号数据面板", includeHidden: true });
  const toolbar = page.getByRole("toolbar", { name: "图表视图工具栏" });
  await expect(chart.locator("canvas").first()).toBeVisible();
  const originalNode = await chart.elementHandle();
  const originalBox = (await frame.boundingBox())!;
  const originalCanvasWidth = (await chart.boundingBox())!.width;
  const originalOverflow = await page.evaluate(() => document.body.style.overflow);
  await toolbar.getByRole("button", { name: "收起数据面板" }).click();
  await expect(panel).toBeHidden();
  await expect(toolbar.getByRole("button", { name: "展开数据面板" })).toHaveAttribute("aria-expanded", "false");
  await expect.poll(async () => (await chart.boundingBox())!.width).toBeGreaterThan(originalCanvasWidth + 400);
  const gridWidth = (await page.locator(".kline-terminal-grid").boundingBox())!.width;
  await expect.poll(async () => Math.abs((await frame.boundingBox())!.width - gridWidth)).toBeLessThan(2);

  await toolbar.getByRole("button", { name: "全屏看图" }).click();
  await expect(page.locator(".kline-page-shell")).toHaveClass(/is-workspace-fullscreen/);
  await expect.poll(() => page.locator(".kline-page-shell").boundingBox()).toEqual({ x: 0, y: 0, width: 1920, height: 1080 });
  await expect.poll(() => page.evaluate(() => document.body.style.overflow)).toBe("hidden");
  // 下拉菜单在全屏图层上方仍可操作，退出按钮必须实际可点击。
  await selectKlineChartOption(page, "图形", "收盘线");
  await toolbar.getByRole("button", { name: "退出全屏" }).click();
  await expect(page.locator(".kline-page-shell")).not.toHaveClass(/is-workspace-fullscreen/);
  await expect(panel).toBeHidden();
  await expect(klineChartSelectedOption(page, "图形")).toContainText("收盘线");
  await expect.poll(() => page.evaluate(() => document.body.style.overflow)).toBe(originalOverflow);
  await toolbar.getByRole("button", { name: "展开数据面板" }).click();
  await expect(panel).toBeVisible();
  await expect.poll(async () => (await frame.boundingBox())!.width).toBe(originalBox.width);

  await toolbar.getByRole("button", { name: "全屏看图" }).click();
  await expect(panel).toBeHidden();
  await page.keyboard.press("Escape");
  await expect(page.locator(".kline-page-shell")).not.toHaveClass(/is-workspace-fullscreen/);
  await expect(panel).toBeVisible();
  await expect.poll(() => page.evaluate(() => document.body.style.overflow)).toBe(originalOverflow);
  expect(await originalNode!.evaluate((node) => node.isConnected)).toBe(true);
  expect(errors).toEqual([]);
});

test("K 线主图和信号明细随窗口高度伸缩并自动调整分页", async ({ page }) => {
  await registerWorkbenchMocks(page);
  await registerKlineDataMocks(page, { longHistory: true });
  const bars = buildDailyBars(true);
  await registerDailyResearchMocks(page, Array.from({ length: 40 }, (_, index) => ({
    segment_id: index + 1, symbol: "1810.HK", name: "Xiaomi", market: "HK",
    signal_key: "ema_cross_20_100", signal_label: "EMA20/EMA100 金叉死叉",
    start_time: bars[index * 5].bar_time, end_time: bars[index * 5 + 4].bar_time,
    holding_days: 4, direction_return: index + 1, max_gain: index + 2, max_drawdown: -1,
  })));
  await page.setViewportSize({ width: 1920, height: 1100 });
  await page.goto("/market-data/kline?symbol=1810.HK&interval=1d&signal_key=ema_cross_20_100");
  const frame = page.locator(".kline-chart-frame-terminal");
  const drawer = page.locator(".kline-side-bottom-drawer");
  const rows = drawer.locator("tbody tr");
  const scroll = drawer.locator(".kline-segment-table-scroll");
  const dca = page.locator(".kline-side-panel-dca");
  await expect(dca.getByText("12.50%", { exact: true })).toHaveCount(4);
  await expect(rows.first()).toBeVisible();
  await expect.poll(() => scroll.evaluate((node) => node.scrollHeight <= node.clientHeight + 1)).toBe(true);
  const initialRows = await rows.count();
  const initialFrame = (await frame.boundingBox())!;
  const initialDrawer = (await drawer.boundingBox())!;

  await page.setViewportSize({ width: 1920, height: 1640 });
  await expect.poll(async () => (await frame.boundingBox())!.height - initialFrame.height).toBe(540);
  // 较矮窗口的侧栏允许滚动；增高后明细使用剩余高度。
  await expect.poll(async () => (await drawer.boundingBox())!.height).toBeGreaterThan(initialDrawer.height);
  await expect.poll(() => rows.count()).toBeGreaterThan(initialRows);
  await expect.poll(() => scroll.evaluate((node) => node.scrollHeight <= node.clientHeight + 1)).toBe(true);
  const frameBox = (await frame.boundingBox())!;
  const drawerBox = (await drawer.boundingBox())!;
  expect(Math.abs(frameBox.y + frameBox.height - drawerBox.y - drawerBox.height)).toBeLessThan(1);
  expect(frameBox.y + frameBox.height).toBeGreaterThanOrEqual(1624);
  expect(await page.evaluate(() => document.documentElement.scrollHeight)).toBeLessThanOrEqual(1640);
  await expect(drawer.locator(".kline-segment-table-pagination")).toBeInViewport({ ratio: 1 });

  await drawer.locator(".ant-pagination-next").click();
  await expect(drawer.locator(".ant-pagination-item-active")).toHaveText("2");
  await drawer.getByRole("button", { name: "信号收益，点击按正序排序" }).click();
  await expect(drawer.locator(".ant-pagination-item-active")).toHaveText("1");
  await expect(rows.first().locator("td").nth(3)).toHaveText("+1.00%");

  await page.setViewportSize({ width: 1920, height: 1100 });
  await expect.poll(() => rows.count()).toBe(initialRows);
  await dca.getByRole("button", { name: "打开定投分析" }).click();
  await expect(page.locator(".dca-research-panel")).toBeVisible();
  await expect(drawer).toBeHidden();
  expect((await frame.boundingBox())!.height).toBe(initialFrame.height);
  await page.keyboard.press("Escape");
  await selectPanel(page, "研究数据");
  await expect.poll(async () => Math.abs((await drawer.boundingBox())!.height - initialDrawer.height)).toBeLessThan(2);
  await expect.poll(() => rows.count()).toBe(initialRows);
});

test("K 线中屏压缩顶部空白且侧栏内容可内部滚动", async ({ page }) => {
  await registerWorkbenchMocks(page);
  await registerKlineDataMocks(page, { longHistory: true });
  await page.setViewportSize({ width: 1280, height: 720 });
  await page.goto("/market-data/kline?symbol=1810.HK&interval=1d&signal_key=ema_cross_20_100");
  const frame = page.locator(".kline-chart-frame-terminal");
  const dca = page.locator(".kline-side-panel-dca");
  const drawer = page.locator(".kline-side-bottom-drawer");
  await expect(dca.getByText("12.50%", { exact: true })).toHaveCount(4);
  await expect.poll(async () => (await page.locator(".kline-command-card").boundingBox())!.height).toBeLessThan(100);
  for (const width of [1280, 1200]) {
    // 全局导航收起后，中屏工作区仍随窗口宽度分配空间。
    await page.setViewportSize({ width, height: 720 });
    await expect.poll(() => frame.evaluate((node) => node.getBoundingClientRect().bottom)).toBe(708);
    expect(await page.evaluate(() => document.documentElement.scrollHeight)).toBeLessThanOrEqual(720);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
  }
  await dca.getByRole("button", { name: "打开定投分析" }).click();
  const dialog = page.locator(".dca-research-panel");
  await expect(dialog.getByLabel("常规定投收益汇总")).toBeVisible();
  await researchView(dialog, "参数设置").click();
  await expect(dialog.getByLabel("每期基准金额")).toBeVisible();
  expect(await dialog.locator(".dca-research-body").evaluate((node) => node.scrollHeight > node.clientHeight)).toBe(true);
  await page.keyboard.press("Escape");
  await selectPanel(page, "研究数据");
  await drawer.scrollIntoViewIfNeeded();
  await expect(drawer).toBeInViewport({ ratio: 0.99 });
  expect(await page.getByLabel("信号数据面板", { exact: true }).locator(".kline-data-panel-body").evaluate((node) => node.scrollTop)).toBeGreaterThan(0);
  expect(await page.evaluate(() => window.scrollY)).toBe(0);
});

test("K 线窄屏全屏保留工具栏和抽屉且退出入口可见", async ({ page }) => {
  await registerWorkbenchMocks(page); await registerKlineDataMocks(page);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/market-data/kline?symbol=1810.HK&interval=1d");
  await expect(page.getByTestId("kline-primary-chart").locator("canvas").first()).toBeVisible();
  await page.getByRole("button", { name: "全屏看图", exact: true }).click();
  await expect.poll(() => page.locator(".kline-page-shell").boundingBox()).toEqual({ x: 0, y: 0, width: 390, height: 844 });
  await page.getByRole("button", { name: "更多设置", exact: true }).click();
  await expect(page.getByRole("combobox", { name: "信号选择" })).toHaveCount(1);
  await page.keyboard.press("Escape");
  await expect(page.getByRole("button", { name: "退出全屏", exact: true })).toBeVisible();
  await selectPanel(page, "研究数据");
  await expect(page.locator("#kline-data-panel")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.locator("#kline-data-panel")).toBeHidden();
  await page.setViewportSize({ width: 844, height: 390 });
  await expect.poll(() => page.locator(".kline-page-shell").boundingBox()).toEqual({ x: 0, y: 0, width: 844, height: 390 });
  await page.getByRole("button", { name: "退出全屏", exact: true }).click();
  await expect(page.getByRole("button", { name: "全屏看图", exact: true })).toBeVisible();
});

for (const viewport of [{ width: 1920, height: 1080 }, { width: 1440, height: 900 }, { width: 1280, height: 800 }, { width: 390, height: 844 }]) {
  test(`行情工具栏 ${viewport.width} 无溢出且面板入口展开`, async ({ page }, testInfo) => {
    await registerWorkbenchMocks(page); await registerKlineDataMocks(page, { longHistory: true });
    await page.setViewportSize(viewport);
    await page.goto("/market-data/kline?symbol=1810.HK&interval=1d&signal_key=ema_cross_20_100");
    const chart = page.getByTestId("kline-primary-chart");
    await expect(chart.locator("canvas").first()).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(viewport.width);
    await expect.poll(async () => (await page.locator(".kline-command-card").boundingBox())!.height).toBeLessThan(viewport.width <= 1180 ? 140 : 100);
    await expect(page.locator(".kline-chart-view-toolbar, .dca-workspace-range")).toHaveCount(0);
    if (viewport.width >= 1181) {
      expect((await chart.boundingBox())!.height).toBeGreaterThan(viewport.height - 210);
      const controls = page.locator(".kline-context-row");
      expect(await controls.evaluate(el => el.scrollWidth <= el.clientWidth + 1)).toBe(true);
      const originalNode = await chart.elementHandle();
      await selectPanel(page, "历史定投");
      await expect(page.locator(".dca-research-panel")).toBeVisible();
      await page.keyboard.press("Escape");
      await expect(page.locator("#kline-data-panel")).toBeHidden();
      expect(await originalNode!.evaluate(node => node.isConnected)).toBe(true);
    } else {
      await page.getByRole("button", { name: "更多设置", exact: true }).click();
      await expect(page.getByRole("combobox", { name: "信号选择" })).toBeVisible();
      await page.keyboard.press("Escape");
      await selectPanel(page, "研究数据");
      await expect(page.getByRole("dialog", { name: "研究数据" })).toBeVisible();
      await page.keyboard.press("Escape");
    }
    await page.screenshot({ path: testInfo.outputPath(`kline-layout-${viewport.width}.png`) });
  });
}

test("行情研究页可以按需叠加并区分多个日线信号", async ({ page }) => {
  await registerWorkbenchMocks(page);
  const mocks = await registerKlineDataMocks(page);

  await page.goto("/market-data/kline?symbol=1810.HK&interval=1d");
  await expect(page.getByTestId("kline-primary-chart")).toBeVisible();
  await expect(page.getByRole("combobox", { name: "信号选择" })).toBeVisible();

  await selectKlineChartOption(page, "信号", "全部信号");

  await expect(page.locator(".kline-signal-selector")).toContainText("EMA");
  await expect.poll(() => mocks.getSignalBatchRequestCount()).toBe(1);
  await showSignalInfo(page);
  await expect(page.getByTestId("kline-signal-layer-status")).toContainText("全部信号：4 类 / 买 4 / 卖 1");
  await page.keyboard.press("Escape");
  await expect(page.getByTestId("kline-signal-event-overlay").locator(".kline-signal-marker")).toHaveCount(5);
  await expect(page.getByTestId("kline-signal-event-overlay").locator(".kline-signal-marker.is-composite")).toHaveCount(1);
  await expect(page.getByTestId("kline-signal-event-legend")).toContainText("综合");
  await expect(page.getByTestId("kline-signal-event-legend")).toContainText("SMA");
  await expect(page.getByTestId("kline-signal-event-legend")).toContainText("MACD");
  await selectKlineChartOption(page, "信号", "综合");
  await showSignalInfo(page);
  const compositeEducation = page.getByRole("tooltip").filter({ hasText: "ADX" });
  await expect(compositeEducation).toContainText("金融逻辑");
  await expect(compositeEducation).toContainText("算法依据");
  await expect(compositeEducation).toContainText("ADX");

  await page.keyboard.press("Escape");
  await selectKlineChartOption(page, "信号", "EMA");
  await expect(klineChartSelectedOption(page, "信号")).toContainText("EMA");
  await showSignalInfo(page);
  await expect(page.getByTestId("kline-signal-layer-status")).toContainText("当前信号：1 类 / 买 1 / 卖 1");
  await page.keyboard.press("Escape");
  const singleSignalMarkerColors = await page
    .getByTestId("kline-signal-event-overlay")
    .locator(".kline-signal-marker rect")
    .evaluateAll((nodes) => Array.from(new Set(nodes.map((node) => node.getAttribute("fill")))));
  expect(singleSignalMarkerColors).toEqual(expect.arrayContaining(["var(--up)", "var(--down)"]));
  await expect(page.locator(".kline-backend-price-overlay-line")).toHaveCount(2);
  const emaSignalLineColors = await page
    .locator(".kline-backend-price-overlay-line")
    .evaluateAll((nodes) => Array.from(new Set(nodes.map((node) => node.getAttribute("stroke")))));
  expect(emaSignalLineColors).toEqual(expect.arrayContaining(["var(--series-amber)", "var(--series-blue)"]));

  await page.goto("/market-data/kline?symbol=1810.HK&interval=1d&signal_key=merla_trend_sma_6_13");
  await expect(klineChartSelectedOption(page, "信号")).toContainText("SMA");
  await showSignalInfo(page);
  await expect(page.getByTestId("kline-signal-layer-status")).toContainText("当前信号：1 类 / 买 1 / 卖 0");
  await page.keyboard.press("Escape");
  await expect(page.locator(".kline-backend-price-overlay-line")).toHaveCount(2);
  const smaSignalLineColors = await page
    .locator(".kline-backend-price-overlay-line")
    .evaluateAll((nodes) => Array.from(new Set(nodes.map((node) => node.getAttribute("stroke")))));
  expect(smaSignalLineColors).toEqual(expect.arrayContaining(["var(--series-amber)", "var(--series-teal)"]));
});

test("窄幅日 K 按真实信号价定位且隐藏屏幕外标记", async ({ page }) => {
  await registerWorkbenchMocks(page);
  await registerKlineDataMocks(page, { longHistory: true });
  const bars = buildDailyBars(true).map((bar) => ({ ...bar, open: 4, high: 4.05, low: 3.99, close: 4, adj_close: 4 }));
  await page.route("**/api/market-data/bars?symbol=1810.HK&interval=1d**", (route) => route.fulfill({ json: bars }));
  await page.route("**/api/market-data/signals/batch", (route) => route.fulfill({
    json: {
      series: [{
        signal_key: "ema_cross_20_100", display_name: "EMA20/EMA100 金叉死叉", parameters: {},
        latest_state: null, series: [], warnings: [],
        events: [30, 296, 297, 298].map((index) => ({
          bar_time: bars[index].bar_time,
          event_type: index === 297 ? "death_cross" : "golden_cross",
          label: index === 297 ? "卖出 / 死叉" : "买入 / 金叉",
          price: index === 298 ? 4.04 : 4,
          values: {},
        })),
      }],
    },
  }));
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/market-data/kline?symbol=1810.HK&interval=1d&signal_key=ema_cross_20_100");
  const anchors = page.locator(".kline-signal-price-anchor");
  const recentAnchors = page.locator([296, 297, 298].map((index) => (
    `.kline-signal-marker[data-marker-id*="${bars[index].bar_time}"] .kline-signal-price-anchor`
  )).join(", "));
  await expect(anchors).toHaveCount(3);
  await expect(page.locator(`.kline-signal-marker[data-marker-id*="${bars[30].bar_time}"]`)).toHaveCount(0);
  const readAnchorRatio = () => recentAnchors.evaluateAll((nodes) => {
    const ys = nodes.map((node) => Number(node.getAttribute("cy")));
    const height = nodes[0].closest("svg")!.getBoundingClientRect().height;
    return { samePriceGap: Math.abs(ys[0] - ys[1]), higherPriceGap: (ys[0] - ys[2]) / height };
  });
  await expect.poll(async () => (await readAnchorRatio()).samePriceGap).toBe(0);
  // 1% 价差不能占满主图；也不能被压成同一高度。
  await expect.poll(async () => (await readAnchorRatio()).higherPriceGap).toBeLessThan(0.05);
  expect((await readAnchorRatio()).higherPriceGap).toBeGreaterThan(0.02);
  const chartBox = await page.locator(".kline-trading-chart").boundingBox();
  expect(chartBox!.height).toBeLessThan(800);

  await page.getByRole("button", { name: "缩小", exact: true }).click();
  await expect(anchors).toHaveCount(3);
  await expect.poll(async () => (await readAnchorRatio()).samePriceGap).toBe(0);
  await page.setViewportSize({ width: 2560, height: 1440 });
  await expect.poll(async () => (await page.locator(".kline-trading-chart").boundingBox())!.height).toBeGreaterThan(1000);
  const resizedChartBox = (await page.locator(".kline-trading-chart").boundingBox())!;
  expect(resizedChartBox.y + resizedChartBox.height).toBeLessThanOrEqual(1440);
  await expect.poll(async () => (await readAnchorRatio()).higherPriceGap).toBeLessThan(0.05);
  await page.getByRole("button", { name: /全屏看图/ }).click();
  await expect.poll(async () => (await readAnchorRatio()).higherPriceGap).toBeLessThan(0.05);
  await expect.poll(async () => (await readAnchorRatio()).higherPriceGap).toBeGreaterThan(0.02);
  const fullBox = await page.locator(".kline-trading-chart").boundingBox();
  expect(fullBox!.height).toBeGreaterThan(chartBox!.height);
});

test("K 线区间收益卡片随缩放平移定位并支持查看完整指标", async ({ page }) => {
  await registerWorkbenchMocks(page);
  await registerKlineDataMocks(page, { longHistory: true });
  const bars = buildDailyBars(true);
  const segment = (id: number, start: number, end: number, values: Record<string, unknown>) => ({
    segment_id: id, symbol: "1810.HK", name: "Xiaomi", market: "HK",
    signal_key: "ema_cross_20_100", signal_label: "EMA20/EMA100 金叉死叉",
    signal_date: bars[start].bar_time, start_time: bars[start].bar_time, end_time: bars[end].bar_time,
    latest_date: bars[end].bar_time, start_price: 40, end_price: 44, latest_close: 44,
    holding_days: end - start, max_gain: 16, max_drawdown: -4, ...values,
  });
  await registerDailyResearchMocks(page, [
    segment(101, 185, 230, { direction_return: 10 }),
    segment(102, 235, 270, { direction_return: -2 }),
    segment(103, 290, 299, { direction_return: 0, signal_status: 1 }),
  ]);
  await page.setViewportSize({ width: 1920, height: 1440 });
  await page.goto("/market-data/kline?symbol=1810.HK&interval=1d&signal_key=ema_cross_20_100");
  const cards = page.locator(".kline-segment-card");
  const toggle = page.getByRole("button", { name: "区间收益", exact: true });
  await expect(toggle).toHaveAttribute("aria-pressed", "false");
  await expect(cards).toHaveCount(0);
  await toggle.click();
  await expect(cards).toHaveCount(3);
  const profit = page.locator('.kline-segment-card[data-segment-id="101"]');
  const loss = page.locator('.kline-segment-card[data-segment-id="102"]');
  const open = page.locator('.kline-segment-card[data-segment-id="103"]');
  // 使用后端的方向收益，不根据模拟价格条重新计算。
  await expect(profit).toContainText("+10.00%");
  await expect(profit).toContainText("+16.00%");
  await expect(profit).toContainText("-4.00%");
  await expect(loss).toContainText("-2.00%");
  await expect(open).toHaveClass(/is-compact/);
  await open.hover();
  const details = page.getByTestId("kline-segment-details").filter({ visible: true });
  await expect(details).toContainText("进行中 · 9天");
  await expect(details).toContainText("最大浮盈+16.00%");
  await expect(details).toContainText("进行中收益按最新价格盯市");
  const table = page.locator(".kline-signal-segments");
  await expect(table).toContainText("+10.00%");
  await expect(table).toContainText("-2.00%");

  const initialWidth = await page.locator(".kline-segment-band").nth(1).evaluate((node) => node.getBoundingClientRect().width);
  await page.getByRole("button", { name: "放大", exact: true }).click();
  await expect.poll(() => page.locator(".kline-segment-band").nth(1).evaluate((node) => node.getBoundingClientRect().width)).toBeGreaterThan(initialWidth);
  const beforePan = (await loss.boundingBox())!.x;
  const canvas = (await page.getByTestId("kline-primary-chart").boundingBox())!;
  await page.mouse.move(canvas.x + canvas.width / 2, canvas.y + canvas.height / 2);
  await page.mouse.down();
  await page.mouse.move(canvas.x + canvas.width / 2 + 80, canvas.y + canvas.height / 2, { steps: 8 });
  await page.mouse.up();
  await expect.poll(async () => (await loss.boundingBox())!.x).toBeGreaterThan(beforePan + 20);

  await toggle.click();
  await expect(cards).toHaveCount(0);
  await expect(toggle).toHaveAttribute("aria-pressed", "false");
  await toggle.click();
  await expect(loss).toBeVisible();
  await selectKlineChartOption(page, "信号", "无信号");
  await expect(cards).toHaveCount(0);
  await expect(toggle).toBeDisabled();
});

test("K 线区间收益读取全部分页且切换信号后清除旧卡片", async ({ page }) => {
  await registerWorkbenchMocks(page);
  await registerKlineDataMocks(page, { longHistory: true });
  const base = {
    symbol: "1810.HK", name: "Xiaomi", market: "HK", signal_key: "ema_cross_20_100",
    signal_label: "EMA20/EMA100 金叉死叉", signal_date: "2026-01-01", end_time: "2026-01-10",
    direction_return: 5, max_gain: 8, max_drawdown: -1,
  };
  await registerDailyResearchMocks(page, [
    ...Array.from({ length: 100 }, (_, index) => ({ ...base, segment_id: index + 1 })),
    { ...base, segment_id: 101, signal_date: "2025-01-20", end_time: "2025-02-28" },
  ]);
  const requestedPages: number[] = [];
  page.on("request", (request) => {
    if (!request.url().includes("/api/signals/segments/search")) return;
    const body = request.postDataJSON();
    if (body.page_size === 100) requestedPages.push(body.page);
  });
  await page.goto("/market-data/kline?symbol=1810.HK&interval=1d&signal_key=ema_cross_20_100&event_date=2025-01-31");
  const cards = page.locator(".kline-segment-card");
  await page.getByRole("button", { name: "区间收益", exact: true }).click();
  await expect(cards).toHaveCount(1);
  await expect(cards).toHaveAttribute("data-segment-id", "101");
  await expect(cards).toContainText("+5.00%");
  expect(requestedPages).toEqual([1, 2]);

  await page.route("**/api/signals/segments/search", (route) => route.fulfill({ status: 503, json: { detail: "信号段暂时不可用" } }));
  await selectKlineChartOption(page, "信号", "MACD");
  await expect(cards).toHaveCount(0);
  await expect(page.locator(".kline-segment-overlay-status")).toContainText("区间收益加载失败");
});

test("行情研究页信号概览同时统计全历史与当前可视 K 线", async ({ page }, testInfo) => {
  await registerWorkbenchMocks(page);
  await registerDailyResearchMocks(page, [
    {
      event_id: 1,
      symbol: "1810.HK",
      name: "Xiaomi",
      market: "HK",
      market_label: "港股",
      signal_key: "ema_cross_20_100",
      signal_label: "EMA20/EMA100 金叉死叉",
      event_type: "golden_cross",
      signal_date: "2025-06-01",
      event_price: 24.05,
      latest_date: "2025-10-27",
      latest_close: 55.45,
      return_pct: 130.56,
      direction_return_pct: 130.56,
      is_direction_win: true,
      direction: "buy",
      direction_label: "做多",
      report_id: null,
    },
  ]);
  await registerKlineDataMocks(page, { longHistory: true });
  const searchBodies: Array<Record<string, unknown>> = [];
  page.on("request", (request) => {
    if (request.url().includes("/api/signals/segments/search")) {
      searchBodies.push(request.postDataJSON() as Record<string, unknown>);
    }
  });

  await page.goto("/market-data/kline?symbol=1810.HK&interval=1d&signal_key=ema_cross_20_100");
  await expect(page.getByLabel("全历史信号 KPI")).toBeVisible();
  await expect(page.getByLabel("可视范围内开仓信号 KPI")).toBeVisible();
  await expect(page.getByLabel(/研究盈亏:/).first()).toBeVisible();
  await expect.poll(() => searchBodies.some((body) => (
    typeof body.start_date === "string" && typeof body.end_date === "string"
  ))).toBe(true);

  expect(searchBodies.filter((body) => body.start_year === 1970)).toHaveLength(1);
  expect(searchBodies.some((body) => body.start_year === 1970 && body.page_size === 1)).toBe(false);
  await page.getByLabel(/研究盈亏:/).first().hover();
  await expect(page.getByRole("tooltip")).toContainText("每段做多信号投入 10,000 本币研究本金");
  for (const width of [1600, 390]) {
    await page.setViewportSize({ width, height: 1000 });
    await openSummaryOnCompactScreen(page);
    const left = page.getByLabel("可视范围内开仓信号 KPI");
    await expect.poll(() => left.evaluate((panel) => {
      const peer = panel.nextElementSibling;
      const leftHeader = panel.querySelector("header")?.getBoundingClientRect();
      const rightHeader = peer?.querySelector("header")?.getBoundingClientRect();
      const cells = Array.from(panel.querySelectorAll(".kline-kpi-item"));
      const peers = Array.from(peer?.querySelectorAll(".kline-kpi-item") ?? []);
      return Boolean(leftHeader?.width && rightHeader?.width
        && Math.abs(leftHeader.y - rightHeader.y) <= 1 && Math.abs(leftHeader.height - rightHeader.height) <= 1
        && cells.length === 6 && peers.length === 6 && cells.every((cell, index) => {
          const left = cell.getBoundingClientRect();
          const right = peers[index].getBoundingClientRect();
          return left.width > 0 && right.width > 0 && Math.abs(left.y - right.y) <= 1 && Math.abs(left.height - right.height) <= 1;
        }));
    })).toBe(true);
    expect((await left.boundingBox())!.height).toBeLessThanOrEqual(width > 1180 ? 145 : 175);
    const period = page.getByRole("region", { name: "可视区间表现", exact: true });
    await expect(period).toHaveAttribute("aria-busy", "false");
    expect((await period.boundingBox())!.height).toBeLessThanOrEqual(150);
    await expect.poll(() => left.locator(".kline-kpi-item strong").evaluateAll(nodes => nodes.every(node => node.scrollWidth <= node.clientWidth + 1))).toBe(true);
    await page.mouse.move(0, 0);
    await page.screenshot({ path: testInfo.outputPath(`sidebar-density-${width}.png`) });
  }
});

test("信号概览展示可视区间基准收益，缩放后隔离旧响应", async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 1000 });
  await registerWorkbenchMocks(page);
  await registerKlineDataMocks(page, { longHistory: true });
  const queries: URLSearchParams[] = [];
  let phase = "initial";
  let release: (() => void) | undefined;
  let released = false;
  await page.route("**/api/market-data/period-comparison?**", async (route) => {
    queries.push(new URL(route.request().url()).searchParams);
    if (phase === "delayed") {
      await new Promise<void>((resolve) => { release = resolve; });
      await route.fulfill({ json: benchmarkResponse(route.request().url(), 99) }).catch(() => undefined);
      released = true;
    } else {
      await route.fulfill({ json: benchmarkResponse(route.request().url(), phase === "initial" ? 6.25 : -4.5) });
    }
  });
  await page.goto("/market-data/kline?symbol=1810.HK&interval=1d&signal_key=ema_cross_20_100");
  const benchmark = page.getByRole("group", { name: "基准持有收益", exact: true });
  await expect(benchmark).toContainText("+6.25%");
  const firstStart = queries.at(-1)?.get("start_date");
  await expect(page.getByLabel("可视范围内开仓信号 KPI")).toContainText(firstStart!);
  await expect(page.getByRole("group", { name: "合约持有收益", exact: true })).toContainText("+10.00%");
  const excess = page.getByRole("group", { name: "超额收益", exact: true });
  await expect(excess).toContainText("+3.75pp");
  await expect(excess.locator(".kline-period-unit")).toHaveText("pp");
  await excess.focus();
  await expect(page.getByRole("tooltip")).toContainText("+3.75 个百分点");
  await benchmark.focus();
  await benchmark.hover();
  await expect(page.getByRole("tooltip", { name: /复权收盘价：100 → 106.25/ })).toBeVisible();
  phase = "delayed";
  await page.getByRole("button", { name: "放大", exact: true }).click();
  await expect.poll(() => Boolean(release)).toBe(true);
  await expect(benchmark).not.toContainText("+6.25%");
  expect(queries.at(-1)?.get("start_date")).not.toBe(firstStart);
  phase = "latest";
  await page.getByRole("button", { name: "放大", exact: true }).click();
  await expect(benchmark).toContainText("-4.50%");
  release?.();
  await expect.poll(() => released).toBe(true);
  await expect(benchmark).toContainText("-4.50%");
});

test("信号概览基准数据不足显示空值，窄屏保留信号统计", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await registerWorkbenchMocks(page);
  await registerKlineDataMocks(page);
  await page.route("**/api/market-data/period-comparison?**", async (route) => {
    const result = benchmarkResponse(route.request().url());
    await route.fulfill({ json: { ...result, benchmark: { ...result.benchmark, status: "unavailable", return_pct: null, reason: "当前可视区间没有 510300.SS 日线。" }, excess_return_pp: null, reason: "基准缺少行情。" } });
  });
  await page.goto("/market-data/kline?symbol=1810.HK&interval=1d&signal_key=ema_cross_20_100");
  await openSummaryOnCompactScreen(page);
  const benchmark = page.getByRole("group", { name: "基准持有收益", exact: true });
  await expect(benchmark).toContainText("—");
  await expect(page.getByLabel("全历史信号 KPI")).toBeVisible();
  await benchmark.focus();
  await expect(page.getByRole("tooltip")).toContainText("没有 510300.SS 日线");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
});

test("可视区间表现独立于信号，切换基准保存 URL 并同步逐段请求", async ({ page }) => {
  await registerWorkbenchMocks(page);
  await registerKlineDataMocks(page, { longHistory: true });
  await page.route("**/api/market-data/instruments/search?**", async (route) => {
    await route.fulfill({ json: [
      { symbol: "1810.HK", name: "Xiaomi", intervals: ["1d"], exchange: "HK" },
      { symbol: "MINUTE", name: "仅分钟线", intervals: ["1m"], exchange: "HK" },
    ] });
  });
  const comparisons: string[] = [];
  const signalBenchmarks: string[] = [];
  page.on("request", (request) => {
    if (request.url().includes("/period-comparison?")) comparisons.push(new URL(request.url()).searchParams.get("benchmark_symbol")!);
    if (request.url().includes("/signals/segments/search")) signalBenchmarks.push(request.postDataJSON().benchmark_symbol);
  });
  await page.goto("/market-data/kline?symbol=1810.HK&interval=1d");
  await expect(page.getByRole("group", { name: "合约持有收益", exact: true })).toContainText("+10.00%");
  await page.getByRole("combobox", { name: "比较基准" }).click();
  await page.getByRole("combobox", { name: "比较基准" }).fill("1810");
  await expect(page.getByRole("option", { name: "仅分钟线" })).toHaveCount(0);
  await page.locator(".ant-select-item-option").filter({ hasText: "Xiaomi · 1810.HK" }).click();
  await expect(page).toHaveURL(/benchmark_symbol=1810.HK/);
  await expect.poll(() => comparisons.at(-1)).toBe("1810.HK");
  await page.reload();
  await expect(page.getByRole("region", { name: "可视区间表现" })).toContainText("1810.HK");
  await page.goto("/market-data/kline?symbol=1810.HK&interval=1d&signal_key=ema_cross_20_100&benchmark_symbol=1810.HK");
  await expect.poll(() => signalBenchmarks.includes("1810.HK")).toBe(true);
});

test("全历史信号段展示超额明细、盯市日期并将缺失超额排在末尾", async ({ page }) => {
  await page.setViewportSize({ width: 1920, height: 1440 });
  await registerWorkbenchMocks(page);
  await registerKlineDataMocks(page, { longHistory: true });
  await registerDailyResearchMocks(page, [
    { segment_id: 1, symbol: "1810.HK", signal_key: "ema_cross_20_100", start_time: "2025-01-01", end_time: "2025-02-01", direction_return: 3.55,
      benchmark_return: .0227, excess_return_pp: 1.28, benchmark: { symbol: "510300.SS", startDate: "2025-01-01", endDate: "2025-02-01", firstBarDate: "2025-01-01", lastBarDate: "2025-02-01", startPrice: 100, endPrice: 102.27, returnPct: .0227 } },
    { segment_id: 2, symbol: "1810.HK", signal_key: "ema_cross_20_100", start_time: "2025-03-01", end_time: "", signal_status: 1, latest_date: "2025-04-01", direction_return: -5, excess_return_pp: -7, benchmark_return: .02 },
    { segment_id: 3, symbol: "1810.HK", signal_key: "ema_cross_20_100", start_time: "2025-05-01", end_time: "2025-06-01", direction_return: 2, excess_return_pp: null },
  ]);
  await page.goto("/market-data/kline?symbol=1810.HK&interval=1d&signal_key=ema_cross_20_100");
  const table = page.locator(".kline-side-bottom-drawer");
  await expect(table).toContainText("+1.28 个百分点");
  await expect(table).toContainText("2025-04-01（盯市）");
  await table.getByText("+1.28 个百分点", { exact: true }).hover();
  await expect(page.getByRole("tooltip")).toContainText("+3.55% − 510300.SS 持有收益 +2.27%");
  await table.getByRole("button", { name: "超额收益，点击按正序排序" }).click();
  await expect(table.locator("tbody tr").first()).toContainText("-7.00 个百分点");
  await expect(table.locator("tbody tr").last().locator("td").nth(5)).toHaveText("—");
  await table.getByRole("button", { name: "超额收益，点击按逆序排序" }).click();
  await expect(table.locator("tbody tr").first()).toContainText("+1.28 个百分点");
  await expect(table.locator("tbody tr").last().locator("td").nth(5)).toHaveText("—");
});

test("可视区间接口失败显示空值及原因", async ({ page }) => {
  await registerWorkbenchMocks(page);
  await registerKlineDataMocks(page);
  await page.route("**/api/market-data/period-comparison?**", async (route) => {
    await route.fulfill({ status: 400, json: { detail: "区间暂不可计算" } });
  });
  await page.goto("/market-data/kline?symbol=1810.HK&interval=1d");
  const asset = page.getByRole("group", { name: "合约持有收益", exact: true });
  await expect(asset).toContainText("—");
  await asset.hover();
  await expect(page.getByRole("tooltip")).toContainText("区间暂不可计算");
});

test("定投侧面板应用参数后关闭重开仍保留", async ({ page }) => {
  await registerWorkbenchMocks(page);
  await registerKlineDataMocks(page, { longHistory: true });
  const bodies: Array<Record<string, unknown>> = [];
  page.on("request", (request) => {
    if (request.url().includes("/api/market-data/dca-")) bodies.push(request.postDataJSON());
  });
  await page.goto("/market-data/kline?symbol=1810.HK&interval=1d&signal_key=ema_cross_20_100");
  const panel = page.getByRole("region", { name: "定投收益对比", exact: true });
  await expect(panel.getByText("12.50%", { exact: true })).toHaveCount(4);
  await expect(panel.getByRole("button", { name: "展开定投详情" })).toHaveCount(0);
  await expect(panel.getByText("参数设置", { exact: true })).toHaveCount(0);
  const compactHeight = (await panel.boundingBox())!.height;
  await panel.getByRole("button", { name: "打开定投分析" }).click();
  const dialog = page.locator(".dca-research-panel");
  await expect(dialog).toBeVisible();
  await expect(dialog.getByLabel("常规定投收益汇总")).toContainText("50,000.00");
  await expect(dialog.locator(".kline-dca-strategy-selector").getByRole("radio")).toHaveCount(4);
  await expect(panel).toBeHidden();
  await researchView(dialog, "参数设置").click();
  await dialog.getByLabel("定投方式", { exact: true }).selectOption("quantity");
  await dialog.getByLabel("基准数量方式", { exact: true }).selectOption("custom");
  await dialog.getByLabel("每期基准股数（股／份）").fill("800");
  await dialog.getByLabel("参考均线", { exact: true }).selectOption("180");
  await dialog.getByLabel("蛋卷方案").selectOption("fixed_minimum");
  await dialog.getByLabel("周五", { exact: true }).uncheck();
  await dialog.getByLabel("周一", { exact: true }).check();
  expect(bodies.at(-1)?.base_quantity).toBeNull();
  await dialog.getByRole("button", { name: "应用并重新计算" }).click();
  await expect(dialog.getByLabel("常规定投收益汇总")).toContainText("200,000.00");
  const expected = { base_quantity: 800, weekdays: [1, 3], ma_window: 180, danjuan_mode: "fixed_minimum" };
  await expect.poll(() => bodies.at(-1)).toMatchObject(expected);
  await expect.poll(() => bodies.filter((body) => body.base_quantity === 800).map((body) => Boolean(body.strategy)).sort()).toEqual([false, false, true]);
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
  await selectPanel(page, "研究数据");
  await expect(panel.getByText("12.50%", { exact: true })).toHaveCount(4);
  expect((await panel.boundingBox())!.height).toBe(compactHeight);
  await panel.getByRole("button", { name: "打开定投分析" }).press("Enter");
  await researchView(dialog, "参数设置").click();
  await expect(dialog.getByLabel("每期基准股数（股／份）")).toHaveValue("800");
  await expect(dialog.getByLabel("参考均线", { exact: true })).toHaveValue("180");
  await expect(dialog.getByLabel("蛋卷方案")).toHaveValue("fixed_minimum");
  await expect(dialog.getByLabel("周一", { exact: true })).toBeChecked();
  await expect(dialog.getByLabel("周五", { exact: true })).not.toBeChecked();
  await dialog.getByLabel("定投方式", { exact: true }).selectOption("quantity");
  await dialog.getByLabel("基准数量方式", { exact: true }).selectOption("custom");
  await dialog.getByLabel("每期基准股数（股／份）").fill("900");
  await dialog.getByRole("button", { name: "取消修改" }).click();
  await researchView(dialog, "参数设置").click();
  await expect(dialog.getByLabel("每期基准股数（股／份）")).toHaveValue("800");
  await page.keyboard.press("Escape");
  await selectPanel(page, "研究数据");
  await panel.getByRole("button", { name: "查看常规定投收益与执行明细" }).click();
  await expect(dialog).toBeVisible();
  await expect(dialog.getByLabel("常规定投收益汇总")).toContainText("200,000.00");
});

test("定投默认最小股数不受费用影响，自定义股数按市场步长校验", async ({ page }) => {
  await registerWorkbenchMocks(page); await registerKlineDataMocks(page, { longHistory: true });
  const bodies: Record<string, unknown>[] = [];
  page.on("request", request => { if (request.url().includes("/api/market-data/dca-")) bodies.push(request.postDataJSON()); });
  await page.goto("/market-data/kline?symbol=1810.HK&interval=1d");
  await page.getByRole("button", { name: "查看常规定投收益与执行明细" }).click();
  const dialog = page.locator(".dca-research-panel");
  await expect(dialog).toContainText("基准金额 20,000.00");
  await researchView(dialog, "参数设置").click();
  await dialog.getByLabel("定投方式", { exact: true }).selectOption("quantity");
  const quantity = dialog.getByLabel("每期基准股数（股／份）");
  await expect(quantity).toHaveValue("200"); await expect(quantity).not.toBeEditable();
  await dialog.getByLabel("每笔最低费用").fill("5"); await expect(quantity).toHaveValue("200");
  await dialog.getByLabel("定投方式", { exact: true }).selectOption("quantity");
  await dialog.getByLabel("基准数量方式").selectOption("custom"); await quantity.fill("500");
  await expect(dialog.getByRole("alert")).toContainText("递增单位");
  await expect(dialog.getByRole("button", { name: "应用并重新计算" })).toBeDisabled();
  await quantity.fill("600"); await dialog.getByRole("button", { name: "应用并重新计算" }).click();
  await expect.poll(() => bodies.filter(body => body.strategy).at(-1)).toMatchObject({ base_quantity: 600, minimum_fee: 5 });
  expect(bodies.some(body => "funding_mode" in body)).toBe(false);
  expect(bodies.at(-1)?.investment_mode).toBe("quantity");
});

test("定投弹窗中数量设置与公式明细联动，Esc 优先关闭公式", async ({ page }) => {
  await registerWorkbenchMocks(page);
  await registerKlineDataMocks(page, { longHistory: true });
  const bodies: Record<string, unknown>[] = [];
  page.on("request", (request) => { if (request.url().includes("/api/market-data/dca-")) bodies.push(request.postDataJSON()); });
  await page.goto("/market-data/kline?symbol=1810.HK&interval=1d");
  const panel = page.getByRole("region", { name: "定投收益对比", exact: true });
  await expect(panel.getByText("12.50%", { exact: true })).toHaveCount(4);
  await panel.getByRole("button", { name: "查看常规定投收益与执行明细" }).click();
  const dialog = page.locator(".dca-research-panel");
  await researchView(dialog, "参数设置").click();
  await dialog.getByLabel("定投方式", { exact: true }).selectOption("quantity");
  await dialog.getByLabel("基准数量方式", { exact: true }).selectOption("custom");
  await dialog.getByLabel("每期基准股数（股／份）", { exact: true }).fill("8000");
  await dialog.getByLabel("综合交易费率（bp）", { exact: true }).fill("3");
  await dialog.getByLabel("每笔最低费用", { exact: true }).fill("5");
  await dialog.getByRole("button", { name: "应用并重新计算" }).click();
  await expect(dialog.getByLabel("常规定投收益汇总")).toBeVisible();
  await expect.poll(() => bodies.at(-1)).toMatchObject({ base_quantity: 8000, fee_rate_bps: 3, minimum_fee: 5 });
  await dialog.getByRole("button", { name: "查看常规定投公式说明" }).hover();
  const formula = page.getByRole("tooltip").filter({ hasText: "常规定投" });
  await expect(formula).toContainText("Q₀ = 8,000.00 股（份）");
  await expect(formula).toContainText("取整余数累计到下一期");
  await expect(formula).toContainText("不会挤占买入股数");
  await page.keyboard.press("Escape");
  await expect(formula).toBeHidden();
  await expect(dialog).toBeVisible();
  await researchView(dialog, "参数设置").click();
  await dialog.getByLabel("定投方式", { exact: true }).selectOption("quantity");
  await dialog.getByLabel("基准数量方式", { exact: true }).selectOption("custom");
  await dialog.getByRole("button", { name: "应用并重新计算" }).click();
  await expect.poll(() => bodies.filter((body) => body.strategy).at(-1)).toMatchObject({ strategy: "fixed", base_quantity: 8000, fee_rate_bps: 3, minimum_fee: 5 });
  await expect(dialog).toContainText("定额股数");
  await dialog.getByText("资金与收益明细", { exact: true }).click();
  await expect(dialog.getByLabel("常规定投资金明细")).toContainText("现金余额");
});

test("定投随缩放更新，弹窗应用参数后旧对比响应不能覆盖", async ({ page }) => {
  await registerWorkbenchMocks(page);
  await registerKlineDataMocks(page, { longHistory: true });
  const bodies: Array<Record<string, unknown>> = [];
  const releases: Array<() => void> = [];
  let delayedFinished = false;
  await page.route("**/api/market-data/dca-comparison", async (route) => {
    const body = route.request().postDataJSON() as Record<string, unknown>;
    bodies.push(body);
    if (body.ma_window === 180) {
      await new Promise<void>((resolve) => { releases.push(resolve); });
      await route.fulfill({ json: dcaResponse(body, 99) }).catch(() => undefined);
      delayedFinished = true;
    } else {
      await route.fulfill({ json: dcaResponse(body) });
    }
  });
  await page.goto("/market-data/kline?symbol=1810.HK&interval=1d");
  const panel = page.getByRole("region", { name: "定投收益对比", exact: true });
  await expect(panel.getByText("12.50%", { exact: true })).toHaveCount(4);
  const previousStart = bodies.at(-1)?.start_date;
  await page.getByRole("button", { name: "放大", exact: true }).click();
  await expect.poll(() => bodies.at(-1)?.start_date).not.toBe(previousStart);
  await panel.getByRole("button", { name: "打开定投分析" }).click();
  const dialog = page.locator(".dca-research-panel");
  await researchView(dialog, "参数设置").click();
  await dialog.getByLabel("参考均线", { exact: true }).selectOption("180");
  await dialog.getByRole("button", { name: "应用并重新计算" }).click();
  await expect.poll(() => releases.length > 0).toBe(true);
  await expect(dialog.locator(".kline-dca-strategy-selector")).toContainText("计算中");
  await researchView(dialog, "参数设置").click();
  await dialog.getByLabel("参考均线", { exact: true }).selectOption("500");
  await dialog.getByRole("button", { name: "应用并重新计算" }).click();
  await expect(dialog.locator(".kline-dca-strategy-selector").getByText("12.50%", { exact: true })).toHaveCount(4);
  releases.forEach((release) => release());
  await expect.poll(() => delayedFinished).toBe(true);
  await expect(dialog).not.toContainText("99.00%");
  await page.keyboard.press("Escape");
  await selectPanel(page, "研究数据");
  await expect(panel.getByText("12.50%", { exact: true })).toHaveCount(4);
});

for (const width of [390, 1600]) {
  test(`定投概览展示实际投入并直达执行记录和数量设置 ${width}px`, async ({ page }) => {
    await registerWorkbenchMocks(page);
    await registerKlineDataMocks(page, { longHistory: true });
    await page.route("**/api/market-data/dca-comparison", async (route) => {
      const body = route.request().postDataJSON();
      const response = dcaResponse(body);
      Object.assign(response.strategies.find(row => row.strategy === "alipay_change")!, { pending_units: 80, invested_amount: 12345, supplemental_contributions: 2345 });
      await route.fulfill({ json: response });
    });
    await page.setViewportSize({ width, height: 1000 });
    await page.goto("/market-data/kline?symbol=1810.HK&interval=1d");
    await openSummaryOnCompactScreen(page);
    const summary = page.getByRole("region", { name: "定投收益对比", exact: true });
    await expect(summary.getByLabel("定投数量口径")).toContainText("本金因策略而异");
    await expect(summary.getByText("12.50%", { exact: true })).toHaveCount(4);
    const limited = summary.getByRole("button", { name: "查看支付宝涨跌幅数量执行记录", exact: true });
    await expect(summary.getByRole("group", { name: "支付宝涨跌幅累计投入本金", exact: true })).toContainText("12,345.00");
    await expect(limited).toContainText("其中额外补资 2,345.00");
    await expect(summary).toContainText("定额金额");
    await limited.click();
    const panel = page.locator(".dca-research-panel");
    await expect(panel.getByRole("tab", { name: "执行记录", exact: true })).toHaveAttribute("aria-selected", "true");
    await expect(page.getByLabel("定投算法", { exact: true })).toHaveValue("alipay_change");
    await showResearchData(page);
    await summary.getByRole("button", { name: "定投设置", exact: true }).click();
    await expect(researchView(panel, "参数设置")).toHaveAttribute("aria-selected", "true");
    await panel.getByLabel("定投方式", { exact: true }).selectOption("quantity");
  await panel.getByLabel("基准数量方式", { exact: true }).selectOption("minimum_order");
    await panel.getByRole("button", { name: "应用并重新计算", exact: true }).click();
    await showResearchData(page);
    await expect(summary.getByLabel("定投数量口径")).toContainText("本金因策略而异");
    await expect(summary.getByText("12.50%", { exact: true })).toHaveCount(4);
    expect(await summary.evaluate(el => el.scrollWidth <= el.clientWidth + 1)).toBe(true);
  });
}

test("智能定投显示独立错误并支持重试和无扣款状态", async ({ page }) => {
  await registerWorkbenchMocks(page);
  await registerKlineDataMocks(page);
  let count = 0;
  await page.route("**/api/market-data/dca-comparison", async (route) => {
    count += 1;
    if (count === 1) {
      await route.fulfill({ status: 503, json: { detail: "计算服务暂不可用" } });
      return;
    }
    const payload = dcaResponse(route.request().postDataJSON());
    await route.fulfill({ json: { ...payload, strategies: [
      payload.strategies[1],
      payload.strategies[3],
      { ...payload.strategies[0], status: "unavailable", reason: "510300.SS 扣款日前不足 250 根复权日线" },
      { ...payload.strategies[2], status: "empty", reason: "区间内没有实际扣款日。", return_pct: null, xirr_pct: null, contribution_count: 0, buy_count: 0, skip_count: 0, invested_amount: 0, final_value: 0, profit: 0, first_contribution_date: null, last_contribution_date: null },
    ] } });
  });
  await page.goto("/market-data/kline?symbol=1810.HK&interval=1d");
  const panel = page.getByRole("region", { name: "定投收益对比", exact: true });
  await expect(panel.getByRole("alert")).toBeVisible();
  await panel.getByRole("button", { name: "重试" }).click();
  for (const strategy of ["支付宝均线", "蛋卷智能定投"]) {
    for (const metric of ["期末盈亏", "累计投入本金", "累计收益率", "年化收益率"]) {
      await expect(panel.getByRole("group", { name: `${strategy}${metric}`, exact: true }).getByText("—", { exact: true })).toBeVisible();
    }
  }
  await panel.getByRole("button", { name: "打开定投分析" }).click();
  const dialog = page.locator(".dca-research-panel");
  await expect(dialog.locator(".kline-dca-strategy-selector")).toContainText("不足 250 根复权日线");
  await expect(dialog.locator(".kline-dca-strategy-selector")).toContainText("区间内没有实际扣款日");
  await expect(dialog.locator(".kline-dca-strategy-selector").getByText("支付宝涨跌幅", { exact: true })).toBeVisible();
  await researchView(dialog, "参数设置").click();
  await expect(dialog.getByLabel("每期基准金额")).toBeVisible();
});

test("定投年化分别展示四策略 XIRR，保留零值与不可计算原因", async ({ page }) => {
  await registerWorkbenchMocks(page);
  await registerKlineDataMocks(page, { longHistory: true });
  const values: Record<string, number | null> = { fixed: 8.25, alipay: -3.25, alipay_change: 0, danjuan: null };
  await page.route("**/api/market-data/dca-comparison", (route) => {
    const payload = dcaResponse(route.request().postDataJSON());
    return route.fulfill({ json: { ...payload, strategies: payload.strategies.map((result) => ({ ...result,
      xirr_pct: values[result.strategy], xirr_reason: result.strategy === "danjuan" ? "现金流没有时间跨度，无法计算年化。" : null,
    })) } });
  });
  await page.goto("/market-data/kline?symbol=1810.HK&interval=1d");
  const panel = page.getByRole("region", { name: "定投收益对比", exact: true });
  const annualized = (label: string) => panel.getByRole("group", { name: `${label}年化收益率`, exact: true });
  await expect(annualized("常规定投")).toContainText("8.25%");
  await expect(annualized("支付宝均线")).toContainText("-3.25%");
  await expect(annualized("支付宝均线").locator(".kline-dca-metric-value")).toHaveClass(/is-loss/);
  await expect(annualized("支付宝涨跌幅")).toContainText("0.00%");
  await expect(annualized("支付宝涨跌幅").locator(".kline-dca-metric-value")).not.toHaveClass(/is-profit|is-loss/);
  await expect(annualized("蛋卷智能定投")).toContainText("—");
  await expect(panel.getByText("12.50%", { exact: true })).toHaveCount(4);
  await annualized("常规定投").focus();
  await expect(page.getByRole("tooltip")).toContainText("按每笔实际注资日期与金额");
  await annualized("蛋卷智能定投").focus();
  await expect(page.getByRole("tooltip", { name: "现金流没有时间跨度，无法计算年化。", exact: true })).toBeVisible();
});

test("智能定投侧栏收起和全屏时暂停请求，无效参数不发送", async ({ page }) => {
  await registerWorkbenchMocks(page);
  await registerKlineDataMocks(page, { longHistory: true });
  let count = 0;
  page.on("request", (request) => { if (request.url().includes("/api/market-data/dca-comparison")) count += 1; });
  await page.goto("/market-data/kline?symbol=1810.HK&interval=1d");
  const panel = page.getByRole("region", { name: "定投收益对比", exact: true });
  await expect(panel.getByText("12.50%", { exact: true })).toHaveCount(4);
  await page.getByRole("button", { name: "收起数据面板" }).click();
  await expect(panel).toBeHidden();
  const before = count;
  await page.getByRole("button", { name: "放大", exact: true }).click();
  await page.waitForTimeout(350);
  expect(count).toBe(before);
  await selectPanel(page, "研究数据");
  await expect.poll(() => count).toBeGreaterThan(before);
  await expect(panel.getByText("12.50%", { exact: true })).toHaveCount(4);
  await page.getByRole("button", { name: "全屏看图" }).click();
  await expect(panel).toBeHidden();
  const fullscreenCount = count;
  await page.getByRole("button", { name: "放大", exact: true }).click();
  await page.waitForTimeout(350);
  expect(count).toBe(fullscreenCount);
  await page.getByRole("button", { name: /退出全屏/ }).click();
  await expect(panel.getByText("12.50%", { exact: true })).toHaveCount(4);
  await panel.getByRole("button", { name: "打开定投分析" }).click();
  const dialog = page.locator(".dca-research-panel");
  await researchView(dialog, "参数设置").click();
  await dialog.getByLabel("定投方式", { exact: true }).selectOption("quantity");
  await dialog.getByLabel("基准数量方式", { exact: true }).selectOption("custom");
  await dialog.getByLabel("每期基准股数（股／份）").fill("");
  await expect(dialog.getByRole("alert")).toContainText("基准股数");
  await expect(dialog.getByRole("button", { name: "应用并重新计算" })).toBeDisabled();
  const invalidCount = count;
  await page.waitForTimeout(350);
  expect(count).toBe(invalidCount);
});

test("定投保留股数模式，不再提供资金池或独立注资配置", async ({ page }) => {
  await registerWorkbenchMocks(page);
  await registerKlineDataMocks(page, { longHistory: true });
  const requests: Record<string, unknown>[] = [];
  page.on("request", (request) => { if (request.url().includes("/api/market-data/dca-comparison")) requests.push(request.postDataJSON()); });
  await page.goto("/market-data/kline?symbol=1810.HK&interval=1d");
  const panel = page.getByRole("region", { name: "定投收益对比", exact: true });
  await expect(panel.getByText("12.50%", { exact: true })).toHaveCount(4);
  await panel.getByRole("button", { name: "打开定投分析" }).click();
  const dialog = page.locator(".dca-research-panel");
  await researchView(dialog, "参数设置").click();
  await expect(dialog.getByLabel("资金模式", { exact: true })).toHaveCount(0);
  await expect(dialog.getByLabel("注资周期", { exact: true })).toHaveCount(0);
  await dialog.getByLabel("定投方式", { exact: true }).selectOption("quantity");
  await dialog.getByLabel("基准数量方式").selectOption("custom");
  await dialog.getByLabel("每期基准股数（股／份）").fill("400");
  await dialog.getByRole("button", { name: "应用并重新计算" }).click();
  await expect.poll(() => requests.at(-1)?.base_quantity).toBe(400);
  expect(requests.every(body => !("funding_mode" in body) && !("initial_capital" in body))).toBe(true);
});

test("定投窄屏设置无横向溢出，重新打开后恢复侧栏布局", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await registerWorkbenchMocks(page);
  await registerKlineDataMocks(page, { longHistory: true });
  await page.goto("/market-data/kline?symbol=1810.HK&interval=1d");
  await openSummaryOnCompactScreen(page);
  const panel = page.getByRole("region", { name: "定投收益对比", exact: true });
  await expect(panel.getByText("12.50%", { exact: true })).toHaveCount(4);
  const compactBox = (await panel.boundingBox())!;
  await panel.getByRole("button", { name: "打开定投分析" }).click();
  const dialog = page.locator(".dca-research-panel");
  await researchView(dialog, "参数设置").click();
  await dialog.getByLabel("定投方式", { exact: true }).selectOption("quantity");
  await dialog.getByLabel("基准数量方式", { exact: true }).selectOption("custom");
  await expect(panel).toBeHidden();
  const form = dialog.getByRole("form", { name: "定投参数设置" });
  expect(await form.evaluate((node) => node.scrollWidth <= node.clientWidth)).toBe(true);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await expect(dialog.getByRole("button", { name: /^(收起面板|返回图表)$/ })).toBeInViewport({ ratio: 1 });
  await dialog.getByRole("button", { name: /^(收起面板|返回图表)$/ }).click();
  await expect(dialog).toBeHidden();
  await expect(panel).toBeHidden();
  await selectPanel(page, "研究数据");
  await expect(panel).toBeVisible();
  expect(Math.abs((await panel.boundingBox())!.width - compactBox.width)).toBeLessThan(1);
  expect(await panel.evaluate(el => el.scrollWidth <= el.clientWidth + 1)).toBe(true);
});

test("定投历史显示实际估值日期并说明蛋卷场内适配", async ({ page }) => {
  await registerWorkbenchMocks(page);
  await registerKlineDataMocks(page, { longHistory: true });
  await page.route("**/api/market-data/dca-comparison", async (route) => {
    await route.fulfill({ json: { ...dcaResponse(route.request().postDataJSON()), valuation_date: "2026-10-16" } });
  });
  await page.route("**/api/market-data/dca-details", async (route) => {
    await route.fulfill({ json: { ...dcaDetailsResponse(route.request().postDataJSON()), valuation_date: "2026-10-16" } });
  });
  await page.goto("/market-data/kline?symbol=1810.HK&interval=1d");
  await page.getByRole("button", { name: "查看蛋卷智能定投收益与执行明细" }).click();
  const dialog = page.locator(".dca-research-panel");
  await expect(dialog.getByText("估值 2026-10-16", { exact: true })).toBeVisible();
  await dialog.locator(".kline-dca-selected-strategy").getByRole("button", { name: "查看蛋卷智能定投公式说明", exact: true }).click();
  const formula = page.getByLabel("蛋卷智能定投公式说明", { exact: true });
  await expect(formula).toContainText("场内交易适配");
  await expect(formula).toContainText("成功确认期数");
  await expect(formula.getByRole("link", { name: "蛋卷官方说明" })).toHaveAttribute("href", "https://danjuanfunds.com/autoinvesment/intel-intro");
});

test("定投浮动面板按需展示两个平台的曲线和分页交易收益记录", async ({ page }) => {
  await registerWorkbenchMocks(page);
  await registerKlineDataMocks(page, { longHistory: true });
  await page.setViewportSize({ width: 1920, height: 1080 });
  const requests: Record<string, unknown>[] = [];
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("request", (request) => { if (request.url().includes("/api/market-data/dca-details")) requests.push(request.postDataJSON()); });
  await page.goto("/market-data/kline?symbol=1810.HK&interval=1d");
  const panel = page.locator(".kline-side-panel-dca");
  await expect(panel.getByText("12.50%", { exact: true })).toHaveCount(4);
  expect(requests).toHaveLength(0);
  await panel.getByRole("button", { name: "查看支付宝均线收益与执行明细" }).click();
  const dialog = page.locator(".dca-research-panel");
  await expect(dialog.getByLabel("支付宝均线收益汇总")).toContainText("12.50%");
  await expect(dialog.locator(".kline-dca-comparison-chart canvas").first()).toBeVisible();
  await dialog.getByText("单位净值", { exact: true }).click();
  await dialog.getByText("净值回撤", { exact: true }).click();
  await dialog.getByRole("tab", { name: "执行记录" }).click();
  const records = dialog.getByRole("region", { name: "定投执行记录" });
  await expect(records.locator("tbody tr.ant-table-row")).toHaveCount(10);
  await records.locator(".ant-table-row-expand-icon").first().click();
  await expect(records.getByText("第 20 期 · 这次买入说明")).toBeVisible();
  await records.getByText("查看成交计算", { exact: true }).click();
  await expect(records.locator(".kline-dca-decision")).toContainText("倍数 0.90");
  await records.locator(".ant-pagination-next").click();
  await expect(records.locator(".ant-pagination-item-active")).toHaveText("2");
  await dialog.getByRole("tab", { name: "每日资产" }).click();
  const equity = dialog.getByRole("region", { name: "定投收益记录" });
  await expect(equity.locator("tbody tr.ant-table-row")).toHaveCount(10);
  await expect(equity.locator("tbody tr.ant-table-row").first()).toContainText("50,000.00");
  await dialog.getByRole("tab", { name: "收益概览", exact: true }).click();
  await dialog.locator(".kline-dca-strategy-selector").getByText("蛋卷智能定投", { exact: true }).click();
  await expect(dialog.getByLabel("蛋卷智能定投收益汇总")).toContainText("12.50%");
  await dialog.getByRole("tab", { name: "执行记录" }).click();
  await dialog.locator(".ant-table-row-expand-icon").first().click();
  await dialog.getByText("查看成交计算", { exact: true }).click();
  await expect(dialog.locator(".kline-dca-decision")).toContainText("本期计划金额 20,000.00");
  expect(requests.map((request) => request.strategy)).toEqual(["alipay", "danjuan"]);
  expect(requests[0].start_date).toBe(requests[1].start_date);
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
  await selectPanel(page, "研究数据");
  await panel.getByRole("button", { name: "查看蛋卷智能定投收益与执行明细" }).click();
  await expect(dialog.getByLabel("蛋卷智能定投收益汇总")).toBeVisible();
  expect(errors).toEqual([]);
});

test("定投浮动面板保留显式固定区间并隔离涨跌幅策略切换的旧响应", async ({ page }) => {
  await registerWorkbenchMocks(page);
  await registerKlineDataMocks(page, { longHistory: true });
  await page.setViewportSize({ width: 1600, height: 1000 });
  let releaseOld: () => void = () => {};
  const pending = new Promise<void>((resolve) => { releaseOld = resolve; });
  const requests: Record<string, unknown>[] = [];
  await page.route("**/api/market-data/dca-details", async (route) => {
    const body = route.request().postDataJSON();
    requests.push(body);
    if (body.strategy === "alipay") await pending;
    await route.fulfill({ json: dcaDetailsResponse(body, body.strategy === "alipay" ? 99 : 18.5) }).catch(() => undefined);
  });
  await page.goto("/market-data/kline?symbol=1810.HK&interval=1d");
  await page.getByRole("region", { name: "定投收益对比", exact: true }).getByRole("button", { name: "固定回测区间", exact: true }).click();
  await page.getByRole("button", { name: "查看支付宝均线收益与执行明细" }).click();
  const dialog = page.locator(".dca-research-panel");
  await expect.poll(() => requests.length).toBe(1);
  await dialog.getByRole("tab", { name: "收益概览", exact: true }).click();
  await dialog.locator(".kline-dca-strategy-selector").getByText("支付宝涨跌幅", { exact: true }).click();
  await expect(dialog.getByLabel("支付宝涨跌幅收益汇总")).toContainText("18.50%");
  releaseOld();
  await page.setViewportSize({ width: 1920, height: 1080 });
  await expect(dialog).toContainText(`${requests[0].start_date} ～ ${requests[0].end_date}`);
  await expect(dialog.getByLabel("支付宝涨跌幅收益汇总")).toContainText("18.50%");
  await expect(dialog).not.toContainText("99.00%");
  expect(requests).toHaveLength(2);
});

test("定投浮动面板支持失败重试和独立数据不足及无扣款状态", async ({ page }) => {
  await registerWorkbenchMocks(page);
  await registerKlineDataMocks(page);
  let count = 0;
  await page.route("**/api/market-data/dca-details", async (route) => {
    count += 1;
    if (count === 1) return route.fulfill({ status: 503, json: { detail: "明细暂不可用" } });
    const body = route.request().postDataJSON();
    const payload = dcaDetailsResponse(body);
    payload.result = { ...payload.result!, status: body.strategy === "alipay" ? "unavailable" : "empty", reason: body.strategy === "alipay" ? "参考行情不足" : "区间内没有实际扣款日。" };
    payload.transactions = [];
    payload.equity_curve = [];
    await route.fulfill({ json: payload });
  });
  await page.goto("/market-data/kline?symbol=1810.HK&interval=1d");
  await page.getByRole("button", { name: "查看支付宝均线收益与执行明细" }).click();
  const dialog = page.locator(".dca-research-panel");
  await expect(dialog).toContainText("明细暂不可用");
  await dialog.getByRole("button", { name: "重试明细" }).click();
  await expect(dialog).toContainText("参考行情不足");
  await dialog.getByRole("tab", { name: "收益概览", exact: true }).click();
  await dialog.locator(".kline-dca-strategy-selector").getByText("蛋卷智能定投", { exact: true }).click();
  await expect(dialog).toContainText("区间内没有实际扣款日");
  await dialog.getByRole("tab", { name: "执行记录" }).click();
  await expect(dialog).toContainText("没有符合条件的执行记录");
});

test("定投浮动面板窄屏可查看曲线和横向交易表并关闭", async ({ page }) => {
  await registerWorkbenchMocks(page);
  await registerKlineDataMocks(page, { longHistory: true });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/market-data/kline?symbol=1810.HK&interval=1d");
  await openSummaryOnCompactScreen(page);
  await page.getByRole("button", { name: "查看蛋卷智能定投收益与执行明细" }).click();
  const dialog = page.locator(".dca-research-panel");
  await expect(dialog.getByLabel("蛋卷智能定投收益汇总")).toBeVisible();
  for (const label of ["支付宝均线", "支付宝涨跌幅", "蛋卷智能定投", "常规定投"]) {
    await expect(dialog.locator(".kline-dca-strategy-selector").getByRole("radio", { name: label, exact: true })).toBeInViewport({ ratio: 1 });
    await dialog.getByRole("tab", { name: "收益概览", exact: true }).click();
    await dialog.locator(".kline-dca-strategy-selector").getByRole("radio", { name: label, exact: true }).locator("xpath=ancestor::label").click();
    await expect(dialog.getByLabel(`${label}收益汇总`)).toBeVisible();
  }
  await expect(dialog.locator(".kline-dca-comparison-chart canvas").first()).toBeVisible();
  await dialog.getByRole("tab", { name: "执行记录" }).click();
  await expect(dialog.locator("tbody tr.ant-table-row")).toHaveCount(10);
  expect(await dialog.locator(".ant-table-content").evaluate((node) => node.scrollWidth > node.clientWidth)).toBe(true);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await expect(dialog.getByRole("button", { name: /^(收起面板|返回图表)$/ })).toBeInViewport({ ratio: 1 });
  await dialog.getByRole("button", { name: /^(收起面板|返回图表)$/ }).click();
  await expect(dialog).toBeHidden();
});

test("支付宝涨跌幅可从侧栏和统一弹窗查看成本扣款依据和收益记录", async ({ page }) => {
  await registerWorkbenchMocks(page);
  await registerKlineDataMocks(page, { longHistory: true });
  const requests: Record<string, unknown>[] = [];
  page.on("request", (request) => { if (request.url().includes("/api/market-data/dca-details")) requests.push(request.postDataJSON()); });
  await page.goto("/market-data/kline?symbol=1810.HK&interval=1d");
  const panel = page.getByRole("region", { name: "定投收益对比", exact: true });
  await expect(panel.getByText("12.50%", { exact: true })).toHaveCount(4);
  await panel.getByRole("button", { name: "查看支付宝涨跌幅收益与执行明细" }).click();
  const dialog = page.locator(".dca-research-panel");
  await expect(dialog.getByLabel("支付宝涨跌幅收益汇总")).toContainText("12.50%");
  await expect.poll(() => requests[0]).toMatchObject({ strategy: "alipay_change", symbol: "1810.HK", base_quantity: null });
  await expect(dialog.locator(".kline-dca-comparison-chart canvas").first()).toBeVisible();
  await dialog.getByRole("tab", { name: "投入与规则", exact: true }).click();
  await dialog.getByText("涨跌幅扣款规则与来源", { exact: true }).click();
  await expect(dialog).toContainText("50%～200%");
  await expect(dialog.getByRole("link", { name: "支付宝涨跌幅定投说明" })).toHaveAttribute("href", /render.alipay.com/);
  await dialog.getByRole("tab", { name: "执行记录" }).click();
  await dialog.locator(".ant-table-row-expand-icon").first().click();
  await dialog.getByText("查看成交计算", { exact: true }).click();
  await expect(dialog.locator(".kline-dca-decision")).toContainText("平均成本 100.00");
  await expect(dialog.locator(".kline-dca-decision")).toContainText("偏离幅度 0.00%");
  await expect(dialog.locator(".kline-dca-decision")).toContainText("倍数 1.00");
  await dialog.locator(".ant-pagination-next").click();
  await dialog.locator(".ant-table-row-expand-icon").last().click();
  await dialog.getByText("查看成交计算", { exact: true }).click();
  await expect(dialog.locator(".kline-dca-decision")).toContainText("基准 20,000.00 × 档位倍数 1.00");
  await dialog.getByRole("tab", { name: "每日资产" }).click();
  await expect(dialog.locator("tbody tr.ant-table-row")).toHaveCount(10);
  await expect(dialog.locator("tbody tr.ant-table-row").first()).toContainText("50,000.00");
  await page.keyboard.press("Escape");
  await selectPanel(page, "研究数据");
  await panel.getByRole("button", { name: "打开定投分析" }).click();
  await dialog.getByRole("tab", { name: "收益概览", exact: true }).focus();
  await page.keyboard.press("Enter");
  await dialog.locator(".kline-dca-strategy-selector").getByText("支付宝涨跌幅", { exact: true }).click();
  await expect(dialog.getByLabel("支付宝涨跌幅收益汇总")).toBeVisible();
  await dialog.getByRole("tab", { name: "投入与规则", exact: true }).click();
  await expect(dialog).toContainText("涨跌幅扣款规则与来源");
});

test("研究数据卡片选择历史定投图表算法并保留明细入口", async ({ page }) => {
  await registerWorkbenchMocks(page);
  await registerKlineDataMocks(page, { longHistory: true });
  await page.goto("/market-data/kline?symbol=1810.HK&interval=1d");
  const comparison = page.getByRole("region", { name: "定投收益对比", exact: true });
  const toolbar = page.getByRole("region", { name: "定投工作区", exact: true });
  const exit = toolbar.getByRole("button", { name: "显示盈利退出窗口" });
  await expect(exit).toHaveAttribute("aria-pressed", "false");
  await comparison.getByRole("button", { name: "图表选择常规定投" }).click();
  await expect(exit).toHaveAttribute("aria-pressed", "true");
  await exit.click();
  await expect(exit).toHaveAttribute("aria-pressed", "false");
  await comparison.getByRole("button", { name: "图表选择常规定投" }).click();
  await expect(exit).toHaveAttribute("aria-pressed", "true");
  await comparison.getByRole("group", { name: "支付宝涨跌幅累计收益率" }).click();
  await expect(exit).toHaveAttribute("aria-pressed", "true");
  await expect(comparison.getByRole("button", { name: "图表选择支付宝涨跌幅" })).toHaveAttribute("aria-pressed", "true");
  await comparison.getByRole("button", { name: "图表选择蛋卷智能定投" }).click();
  await expect(comparison.getByRole("button", { name: "图表选择蛋卷智能定投" })).toHaveAttribute("aria-pressed", "true");
  await expect(toolbar.getByRole("button", { name: "显示定投买入点" })).toHaveAttribute("aria-pressed", "false");
  await comparison.getByRole("button", { name: "查看常规定投收益与执行明细" }).click();
  await expect(page.locator(".dca-research-panel")).toBeVisible();
});

for (const width of [1600, 390]) {
  test(`常规定投在 ${width} 像素展示固定股数明细并沿用数量设置`, async ({ page }) => {
    await page.setViewportSize({ width, height: 1000 });
    await registerWorkbenchMocks(page);
    await registerKlineDataMocks(page, { longHistory: true });
    const summaries: Record<string, unknown>[] = [];
    const details: Record<string, unknown>[] = [];
    page.on("request", (request) => {
      if (request.url().includes("/api/market-data/dca-comparison")) summaries.push(request.postDataJSON());
      if (request.url().includes("/api/market-data/dca-details")) details.push(request.postDataJSON());
    });
    await page.goto("/market-data/kline?symbol=1810.HK&interval=1d");
    await openSummaryOnCompactScreen(page);
    const panel = page.getByRole("region", { name: "定投收益对比", exact: true });
    await expect(panel.getByText("12.50%", { exact: true })).toHaveCount(4);
    const cells = panel.locator(".kline-dca-summary > div");
    await expect(panel.getByLabel("定投策略收益率")).not.toContainText(/比较基准|较基准|买入|资金受限/);
    await expect(panel).not.toContainText(/收益含现金|未计费用/);
    await expect(cells.locator(".dca-time-breakdown small")).toHaveCount(12);
    for (const label of ["常规定投", "支付宝均线", "支付宝涨跌幅", "蛋卷智能定投"]) {
      const cumulative = panel.getByRole("group", { name: `${label}累计收益率`, exact: true });
      const annualized = panel.getByRole("group", { name: `${label}年化收益率`, exact: true });
      await expect(cumulative).toContainText("12.50%");
      await expect(annualized).toContainText("8.25%");
      const left = (await cumulative.boundingBox())!;
      const right = (await annualized.boundingBox())!;
      expect(right.x).toBeGreaterThanOrEqual(left.x + left.width);
      expect(Math.abs(right.y - left.y)).toBeLessThanOrEqual(1);
      expect(await annualized.evaluate((node) => node.scrollWidth <= node.clientWidth)).toBe(true);
    }
    const first = await cells.first().boundingBox();
    const last = await cells.last().boundingBox();
    expect(last!.y).toBeGreaterThan(first!.y);
    expect(details).toHaveLength(0);
    await panel.getByRole("button", { name: "查看常规定投收益与执行明细" }).click();
    const dialog = page.locator(".dca-research-panel");
    await expect(dialog.getByLabel("常规定投收益汇总")).toContainText("50,000.00");
    await expect.poll(() => details[0]).toMatchObject({ strategy: "fixed", base_quantity: null, weekdays: [3, 5] });
    await expect(dialog.getByRole("radio", { name: "常规定投", exact: true })).toBeChecked();
    await expect(dialog.locator(".kline-dca-strategy-selector").getByRole("radio", { name: "常规定投", exact: true })).toBeInViewport({ ratio: 1 });
    await expect(dialog.locator(".kline-dca-strategy-selector")).toHaveCSS("display", "grid");
    await expect(dialog.locator(".kline-dca-comparison-chart canvas").first()).toBeVisible();
    await dialog.getByRole("tab", { name: "执行记录" }).click();
    await dialog.locator(".ant-table-row-expand-icon").first().click();
    await dialog.getByText("查看成交计算", { exact: true }).click();
    await expect(dialog.locator(".kline-dca-decision")).toContainText("基准 20,000.00 × 档位倍数 1.00");
    await expect(dialog.locator(".kline-dca-decision")).not.toContainText("目标市值");
    await dialog.getByRole("tab", { name: "每日资产" }).click();
    await expect(dialog.locator("tbody tr.ant-table-row")).toHaveCount(10);
    await researchView(dialog, "参数设置").click();
    await dialog.getByLabel("定投方式", { exact: true }).selectOption("quantity");
  await dialog.getByLabel("基准数量方式", { exact: true }).selectOption("custom");
    await dialog.getByLabel("每期基准股数（股／份）").fill("800");
    await dialog.getByRole("button", { name: "应用并重新计算" }).click();
    await expect.poll(() => summaries.at(-1)?.base_quantity).toBe(800);
    await expect(dialog.getByRole("radio", { name: "常规定投", exact: true })).toBeChecked();
    await expect(dialog.getByLabel("常规定投收益汇总")).toContainText("200,000.00");
    await dialog.getByRole("tab", { name: "执行记录" }).click();
    await dialog.locator(".ant-table-row-expand-icon").first().click();
    await expect(dialog.getByLabel("数量计算过程").getByRole("listitem").filter({ hasText: "本期计划股数" })).toContainText("800.00");
    expect(details.at(-1)).toMatchObject({ strategy: "fixed", base_quantity: 800 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
  });
}

test("定投买入日程、执行限制与自定义参考统一应用", async ({ page }) => {
  await registerWorkbenchMocks(page);
  await registerKlineDataMocks(page, { longHistory: true });
  const bodies: Record<string, unknown>[] = [];
  page.on("request", (request) => { if (request.url().includes("/api/market-data/dca-")) bodies.push(request.postDataJSON()); });
  await page.goto("/market-data/kline?symbol=1810.HK&interval=1d");
  await page.getByRole("button", { name: "打开定投分析" }).click();
  const dialog = page.locator(".dca-research-panel");
  await researchView(dialog, "参数设置").click();
  await dialog.getByLabel("定投方式", { exact: true }).selectOption("quantity");
  await dialog.getByLabel("基准数量方式").selectOption("custom");
  await dialog.getByLabel("每期基准股数（股／份）").fill("30000");
  await dialog.getByLabel("买入周期").selectOption("monthly");
  await dialog.getByLabel("每月买入日").fill("31");
  await dialog.getByLabel("成交模拟").selectOption("bounded_close");
  await dialog.getByLabel("买入上限幅度（bp）").fill("100");
  await dialog.getByLabel("滑点（bp）").fill("5");
  await dialog.getByLabel("成交量参与率（%）").fill("10");
  await dialog.getByLabel("费用模板").selectOption("1");
  await dialog.getByLabel("均线参考标的").fill("1810.HK");
  await dialog.getByRole("button", { name: "应用并重新计算" }).click();
  await expect.poll(() => bodies.filter((body) => body.strategy).at(-1)).toMatchObject({ base_quantity: 30000,
    frequency: "monthly", month_day: 31, execution_mode: "bounded_close", price_limit_bps: 100,
    slippage_bps: 5, volume_participation_pct: 10, reference_symbol: "1810.HK", fee_rate_bps: 3, minimum_fee: 5 });
  await dialog.getByRole("radio", { name: "自定义均线", exact: true }).locator("xpath=ancestor::label").click();
  await expect(dialog).toContainText("信号参考 1810.HK");
  await dialog.getByRole("button", { name: "查看自定义均线公式说明" }).click();
  await page.mouse.move(10, 10);
  await expect(page.getByRole("tooltip")).toContainText("已固定");
  await expect(page.getByRole("tooltip")).toContainText("30,000.00 股（份）");
  await page.keyboard.press("Escape");
  await expect(page.getByRole("tooltip")).toBeHidden();
  await expect(dialog).toBeVisible();
});

test("定投固定范围在关闭弹窗和缩放后保留，解除后重新跟随", async ({ page }) => {
  await registerWorkbenchMocks(page);
  await registerKlineDataMocks(page, { longHistory: true });
  const bodies: Record<string, unknown>[] = [];
  page.on("request", (request) => { if (request.url().includes("dca-comparison")) bodies.push(request.postDataJSON()); });
  await page.goto("/market-data/kline?symbol=1810.HK&interval=1d");
  const panel = page.getByRole("region", { name: "定投收益对比", exact: true });
  await expect(panel.getByText("12.50%", { exact: true })).toHaveCount(4);
  const initial = bodies.at(-1)!;
  await panel.getByRole("button", { name: "固定回测区间" }).click();
  await page.getByRole("button", { name: "放大", exact: true }).click();
  await panel.getByRole("button", { name: "打开定投分析" }).click();
  const dialog = page.locator(".dca-research-panel");
  await expect(dialog).toContainText(`${initial.start_date} ～ ${initial.end_date}`);
  await researchView(dialog, "参数设置").click();
  await dialog.getByLabel("买入周期").selectOption("monthly");
  await dialog.getByLabel("每月买入日").fill("15");
  await dialog.getByRole("button", { name: "应用并重新计算" }).click();
  await expect.poll(() => bodies.at(-1)?.frequency).toBe("monthly");
  await page.keyboard.press("Escape");
  await selectPanel(page, "研究数据");
  await expect(panel).toContainText("固定区间");
  await panel.getByRole("button", { name: "跟随可视区间" }).click();
  await expect.poll(() => bodies.at(-1)?.start_date).not.toBe(initial.start_date);
  expect(bodies.at(-1)?.frequency).toBe("monthly");
});

test("定投首屏显示比较图，执行筛选区分交易未成交和零散结转", async ({ page }) => {
  await page.setViewportSize({ width: 1366, height: 768 });
  await registerWorkbenchMocks(page);
  await registerKlineDataMocks(page, { longHistory: true });
  await page.route("**/api/market-data/dca-details", async (route) => {
    const payload = dcaDetailsResponse(route.request().postDataJSON());
    payload.transactions[19] = { ...payload.transactions[19], unfilled_units: 100, planned_units: 300, requested_units: 300, partial_fill: true };
    payload.transactions[18] = { ...payload.transactions[18], status: "skipped", units: 0, amount: 0, reason_code: "quantity_remainder",
      reason: "计划 90 股不足最小买入单位，零散结转。",
      contribution: 0, planned_units: 90, prior_pending_units: 0, pending_units: 90, requested_units: 0, cash_balance: 0, price: 26.8 };
    await route.fulfill({ json: payload });
  });
  await page.goto("/market-data/kline?symbol=1810.HK&interval=1d");
    await selectQuantityMode(page);
  await page.getByRole("button", { name: "打开定投分析" }).click();
  const dialog = page.locator(".dca-research-panel");
  await expect(dialog.locator(".kline-dca-comparison-chart canvas")).toBeVisible();
  await dialog.locator(".kline-panel-tabs").getByRole("tab", { selected: true }).dblclick();
  await expect(dialog.locator(".kline-dca-comparison-chart")).toBeInViewport({ ratio: .4 });
  await expect(dialog.locator(".kline-dca-primary-metrics > div")).toHaveCount(4);
  await dialog.getByRole("tab", { name: "投入与规则" }).click();
  const rules = dialog.getByRole("region", { name: "数量与成交规则" });
  await expect(rules).toContainText("四种算法独立调整数量");
  await expect(rules).toContainText("每期基准 200.00 股");
  await expect(rules).toContainText("股息留作现金");
  await dialog.getByRole("tab", { name: "执行记录" }).click();
  const records = dialog.getByRole("region", { name: "定投执行记录" });
  await records.getByText("交易未成交 1", { exact: true }).click();
  await expect(records.locator("tbody tr.ant-table-row")).toHaveCount(1);
  await expect(records).toContainText("部分买入");
  await records.locator(".ant-table-row-expand-icon").first().click();
  await expect(records.getByLabel("数量计算过程")).toContainText("本期计划股数");
  await records.getByText("跳过买入 1", { exact: true }).click();
  await expect(records.locator("tbody tr.ant-table-row")).toHaveCount(1);
  await expect(records).toContainText("零散结转");
  await expect(records).not.toContainText("部分买入");
  await records.locator(".ant-table-row-expand-icon").first().click();
  const explanation = records.locator(".kline-dca-decision");
  await expect(explanation).toContainText("这次为什么没买");
  await expect(explanation.getByLabel("数量计算过程")).toContainText("本期计划股数：90.00");
  await expect(explanation).toContainText("实际投入 0.00");
  await explanation.getByText("查看成交计算", { exact: true }).click();
  await expect(explanation).toContainText("模拟买入 0.00 股");
});

for (const width of [1600, 900, 390]) {
  test(`定投交易悬浮框在 ${width} 像素不遮挡触点、不抖动且可移入滚动阅读`, async ({ page }) => {
    await page.setViewportSize({ width, height: 800 });
    await registerWorkbenchMocks(page);
    await registerKlineDataMocks(page, { longHistory: true });
    await page.route("**/api/market-data/dca-details", async (route) => {
      const payload = dcaDetailsResponse(route.request().postDataJSON());
      payload.transactions = payload.transactions.slice(-3).map(row => ({ ...row,
        // 显式构造长成交说明，保持可滚动覆盖；正常数量说明在大屏可能无需滚动。
        reason: "成交数量遵循市场最小单位、递增单位和单笔上限；费用额外计入投入，零散股数单独结转。".repeat(12) }));
      await route.fulfill({ json: payload });
    });
    await page.goto("/market-data/kline?symbol=1810.HK&interval=1d");
    await selectQuantityMode(page);
    await selectHistoryDcaChart(page, "fixed");
    const marker = page.locator(".kline-dca-buy-marker").last();
    await expect(marker).toBeVisible();
    const chart = page.getByTestId("kline-primary-chart");
    const originalChart = await chart.elementHandle();
    const before = await chart.boundingBox();
    const pageSize = await page.evaluate(() => [document.documentElement.scrollWidth, document.documentElement.scrollHeight]);
    // 停在标记上沿更容易复现长浮框回避屏幕边缘后盖住触点的反馈循环。
    await marker.hover({ position: { x: 16, y: 1 } });
    const popover = page.getByTestId("kline-dca-trade-popover").filter({ visible: true });
    await expect(popover).toBeVisible();
    const stable = await marker.evaluate(async (element) => {
      const samples: boolean[] = [];
      const end = performance.now() + 1200;
      do {
        samples.push(element.getAttribute("aria-expanded") === "true");
        await new Promise<void>(resolve => requestAnimationFrame(() => resolve()));
      } while (performance.now() < end);
      return samples.every(Boolean);
    });
    expect(stable, "鼠标静止时浮框不应反复关闭再打开").toBe(true);
    const popup = page.locator(".kline-dca-trade-overlay:visible");
    const popupBox = (await popup.boundingBox())!;
    const markerBox = (await marker.boundingBox())!;
    expect(popupBox.y).toBeGreaterThanOrEqual(0);
    expect(popupBox.y + popupBox.height).toBeLessThanOrEqual(800);
    expect(popupBox.x).toBeGreaterThanOrEqual(0);
    expect(popupBox.x + popupBox.width).toBeLessThanOrEqual(width);
    expect(popupBox.y + popupBox.height <= markerBox.y || popupBox.y >= markerBox.y + markerBox.height).toBe(true);
    expect(await chart.boundingBox()).toEqual(before);
    expect(await page.evaluate(() => [document.documentElement.scrollWidth, document.documentElement.scrollHeight])).toEqual(pageSize);
    // 穿过箭头间隙进入详情，不点击固定也应能阅读和滚动。
    const x = Math.max(popupBox.x + 16, Math.min(popupBox.x + popupBox.width - 16, markerBox.x + 16));
    const y = popupBox.y < markerBox.y ? popupBox.y + popupBox.height - 20 : popupBox.y + 20;
    await page.mouse.move(x, y, { steps: 4 });
    await page.mouse.wheel(0, 320);
    await expect.poll(() => popover.evaluate(element => element.scrollTop)).toBeGreaterThan(0);
    await expect(marker).toHaveAttribute("aria-expanded", "true");
    await expect(marker).toHaveAttribute("data-pinned", "false");
    await page.mouse.move(0, 0);
    await expect(popover).toBeHidden();
    await marker.focus();
    await expect(popover).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(popover).toBeHidden();
    expect(await originalChart!.evaluate(node => node.isConnected)).toBe(true);
  });
}

for (const width of [1600, 390]) {
  test(`定投选择在 ${width} 像素联动买入与跳过点、交易浮框及双轴收益副图`, async ({ page }) => {
    await page.setViewportSize({ width, height: 1000 });
    await registerWorkbenchMocks(page);
    await registerKlineDataMocks(page, { longHistory: true });
    const requests: Record<string, unknown>[] = [];
    const errors: string[] = [];
    page.on("pageerror", (error) => errors.push(error.message));
    await page.route("**/api/market-data/dca-details", async (route) => {
      const body = route.request().postDataJSON(); requests.push(body);
      const payload = dcaDetailsResponse(body);
      payload.transactions = payload.transactions.slice(-3);
      payload.transactions[1] = { ...payload.transactions[1], status: "skipped", units: 0, amount: 0, execution_price: null, reason_code: "quantity_remainder",
        planned_units: 90, prior_pending_units: 0, pending_units: 90, requested_units: 0, contribution: 0, cash_balance: 0,
        reason: "计划 90 股不足最小买入单位，零散结转。" };
      await route.fulfill({ json: payload });
    });
    await page.goto("/market-data/kline?symbol=1810.HK&interval=1d");
    await selectQuantityMode(page);
    await openSummaryOnCompactScreen(page);
    const panel = page.getByRole("region", { name: "定投收益对比", exact: true });
    await expect(page.getByTestId("kline-dca-profit-pane")).toHaveCount(0);
    await expect(panel.getByText("12.50%", { exact: true })).toHaveCount(4);
    await panel.getByRole("button", { name: "固定回测区间" }).click();
    if (width <= 1180) await page.keyboard.press("Escape");
    const originalChart = await page.getByTestId("kline-primary-chart").elementHandle();
    await selectHistoryDcaChart(page, "fixed");
    await expect(page.locator(".kline-dca-buy-marker")).toHaveCount(2);
    await expect(page.locator(".kline-dca-skip-marker")).toHaveCount(1);
    expect((await page.getByTestId("kline-dca-trades").boundingBox())!.height).toBeGreaterThan(180);
    const profit = page.getByTestId("kline-dca-profit-pane");
    await expect(profit).toContainText("常规定投 · 累计收益");
    await expect(profit).toContainText("金额（右轴 HKD）");
    await expect(profit).toContainText("收益率（左轴）");
    await expect(profit).toHaveAttribute("data-point-count", "20");
    const returns = page.getByTestId("kline-dca-return-plot");
    await expect(returns).toBeVisible();
    await expect(returns.locator("path")).toHaveAttribute("d", /M/);
    await expect(returns.locator("text")).toHaveCount(3);
    const returnPoint = (await returns.locator("circle").nth(10).boundingBox())!;
    await page.mouse.move(returnPoint.x + returnPoint.width / 2, returnPoint.y + returnPoint.height / 2);
    const hover = page.getByTestId("kline-hover-tooltip");
    await expect(hover).toHaveAttribute("data-hover-source", "dca-profit");
    await expect(hover).toContainText("常规定投 · 收益");
    await expect(hover).toContainText("收益金额");
    await expect(hover).toContainText("累计注资");
    await expect(hover).toContainText("账户总资产");
    await expect(hover.locator(".kline-hover-tooltip-grid")).not.toContainText("开");
    await page.mouse.move(0, 0);
    await expect(hover).toHaveCount(0);
    const skip = page.locator(".kline-dca-skip-marker");
    await skip.click();
    const skippedPopover = page.getByTestId("kline-dca-trade-popover").filter({ hasText: "跳过买入" });
    await expect(skippedPopover).toContainText("零散结转");
    await expect(skippedPopover).toContainText("本期计划股数");
    await expect(skippedPopover).toContainText("本次没有成交");
    await expect(skippedPopover).not.toContainText("买入价格");
    const allocation = skippedPopover.getByRole("region", { name: "本次买入数量说明" });
    await expect(allocation).toContainText("本次买入数量怎么算");
    await expect(allocation).toContainText("本期计划股数：90.00");
    await expect(allocation).toContainText("零散结转股数：90.00");
    await expect(allocation.getByLabel("数量计算过程")).toContainText("零散结转股数：90.00");
    await expect(allocation).toContainText("零散结转股数：90.00");
    await page.mouse.move(0, 0);
    await expect(skip).toHaveAttribute("data-pinned", "true");
    await expect(skip).toHaveAttribute("aria-expanded", "true");
    await expect(skippedPopover).toBeVisible();
    await test.info().attach(`跳过详情-${width}`, { body: await skippedPopover.screenshot({ timeout: 10000 }), contentType: "image/png" });
    await allocation.getByLabel("数量计算过程").scrollIntoViewIfNeeded();
    await test.info().attach(`资金结转说明-${width}`, { body: await skippedPopover.screenshot({ timeout: 10000 }), contentType: "image/png" });
    await skippedPopover.getByRole("button", { name: "关闭交易详情" }).click();
    await expect(skippedPopover).toBeHidden();
    await skip.click();
    await expect(skippedPopover).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(skippedPopover).toBeHidden();
    await page.mouse.move(0, 0);
    const marker = page.locator(".kline-dca-buy-marker").last();
    await marker.click();
    const popover = page.getByTestId("kline-dca-trade-popover").filter({ hasText: "模拟买入" });
    await expect(popover).toContainText("常规定投 · 模拟买入");
    await expect(popover).toContainText("买入数量");
    await expect(popover).toContainText("合计花费");
    await expect(popover).toContainText("现金余额");
    await popover.getByRole("button", { name: "关闭交易详情" }).click();
    await selectHistoryDcaChart(page, "fixed");
    await selectHistoryDcaChart(page, "danjuan");
    await expect(profit).toHaveAttribute("data-strategy", "danjuan");
    await expect(page.locator(".kline-dca-buy-marker").first()).toHaveAttribute("aria-label", /蛋卷智能定投/);
    await expect(page.getByRole("region", { name: "定投工作区" })).toHaveAttribute("data-dca-mode", "history");
    const beforeZoom = await marker.getAttribute("style");
    const returnBeforeZoom = await returns.locator("path").getAttribute("d");
    await page.getByRole("button", { name: "放大", exact: true }).click();
    await expect.poll(() => marker.getAttribute("style")).not.toBe(beforeZoom);
    await expect.poll(() => returns.locator("path").getAttribute("d")).not.toBe(returnBeforeZoom);
    expect([...new Set(requests.map((body) => body.strategy))]).toEqual(["fixed", "danjuan"]);
    expect(await originalChart!.evaluate((node) => node.isConnected)).toBe(true);
    await test.info().attach(`定投图表-${width}`, { body: await page.locator(".kline-trading-chart").screenshot(), contentType: "image/png" });
    // 保存原生成交量画布；关闭另一副图后校验按钮跟随真实画布，而不是仅校验按钮仍存在。
    const volumeControls = page.getByTestId("kline-volume-pane-controls");
    const volumeCanvasHandle = await volumeControls.evaluateHandle(element => {
      const rect = element.getBoundingClientRect();
      return document.elementsFromPoint(rect.left - 24, rect.top + 44).find(node => node instanceof HTMLCanvasElement) ?? null;
    });
    const volumeCanvas = volumeCanvasHandle.asElement();
    expect(volumeCanvas).not.toBeNull();
    const visibleBuyCount = await page.locator(".kline-dca-buy-marker").count();
    await profit.getByRole("button", { name: "关闭定投收益副图", exact: true }).click();
    await expect(profit).toHaveCount(0);
    await expect(returns).toHaveCount(0);
    await expect.poll(async () => {
      const canvas = (await volumeCanvas!.boundingBox())!;
      const button = (await volumeControls.boundingBox())!;
      return Math.abs(button.y - canvas.y - 2);
    }, { message: "关闭收益副图后，成交量关闭按钮应跟随成交量画布移动" }).toBeLessThanOrEqual(2);
    await expect(page.locator(".kline-dca-buy-marker")).toHaveCount(visibleBuyCount);
    await expect(page.getByRole("region", { name: "定投工作区" })).toHaveAttribute("data-dca-mode", "history");
    await page.getByRole("button", { name: "管理副图", exact: true }).click();
    await page.getByRole("group", { name: "副图管理", exact: true }).getByRole("checkbox", { name: "定投收益", exact: true }).check();
    await page.keyboard.press("Escape");
    await expect(profit).toHaveAttribute("data-strategy", "danjuan");
    await expect(returns).toBeVisible();
    expect([...new Set(requests.map((body) => body.strategy))]).toEqual(["fixed", "danjuan"]);

    // 相反顺序：关闭成交量后，收益标题与其关闭按钮也必须跟随原生收益画布。
    const profitCanvasHandle = await profit.evaluateHandle(element => {
      const rect = element.getBoundingClientRect();
      return document.elementsFromPoint(rect.left + rect.width / 2, rect.top + 84).find(node => node instanceof HTMLCanvasElement) ?? null;
    });
    const profitCanvas = profitCanvasHandle.asElement();
    expect(profitCanvas).not.toBeNull();
    const expectProfitAligned = async () => {
      await expect.poll(async () => {
        const canvas = (await profitCanvas!.boundingBox())!;
        const heading = (await profit.boundingBox())!;
        return Math.abs(heading.y - canvas.y - 4);
      }, { message: "副图重新排列后，收益标题及关闭按钮应跟随收益画布移动" }).toBeLessThanOrEqual(2);
    };
    await page.getByRole("button", { name: "关闭成交量副图", exact: true }).click();
    await expectProfitAligned();
    await page.getByRole("button", { name: "管理副图", exact: true }).click();
    await page.getByRole("group", { name: "副图管理", exact: true }).getByRole("checkbox", { name: "成交量", exact: true }).check();
    await page.keyboard.press("Escape");
    await expectProfitAligned();
    expect([...new Set(requests.map((body) => body.strategy))]).toEqual(["fixed", "danjuan"]);

    await setHistoryDcaMarkers(page, false);
    await expect(profit).toHaveCount(0);
    await expect(page.locator(".kline-dca-buy-marker")).toHaveCount(0);
    await expect(page.locator(".kline-dca-skip-marker")).toHaveCount(0);
    await expect(returns).toHaveCount(0);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    expect(errors).toEqual([]);
  });
}

test("定投收益率保留负值、零值和空值，切换算法清空旧曲线", async ({ page }) => {
  await registerWorkbenchMocks(page);
  await registerKlineDataMocks(page, { longHistory: true });
  await page.route("**/api/market-data/dca-details", async (route) => {
    const body = route.request().postDataJSON();
    const payload = dcaDetailsResponse(body, -12.5);
    const end = Date.parse(`${body.end_date}T00:00:00Z`);
    payload.equity_curve = payload.equity_curve.map((point, index) => ({ ...point,
      date: new Date(end - (19 - index) * 86400000).toISOString().slice(0, 10),
      return_pct: body.strategy === "danjuan" || index === 10 ? null : index === 0 ? 0 : -12.5,
    }));
    await route.fulfill({ json: payload });
  });
  await page.goto("/market-data/kline?symbol=1810.HK&interval=1d");
  const panel = page.getByRole("region", { name: "定投收益对比", exact: true });
  await panel.getByRole("button", { name: "固定回测区间" }).click();
  await selectHistoryDcaChart(page, "fixed");
  const curve = page.getByTestId("kline-dca-return-plot");
  await expect(curve).toHaveAttribute("data-point-count", "19");
  const path = await curve.locator("path").getAttribute("d");
  expect(path!.match(/M/g)).toHaveLength(2);
  await expect(curve).toContainText("-20.00%");
  const last = (await curve.locator("circle").last().boundingBox())!;
  await page.mouse.move(last.x + last.width / 2, last.y + last.height / 2);
  await expect(page.locator(".kline-dca-return-value b")).toHaveText("-12.50%");
  await expect(page.locator(".kline-dca-profit-value b")).toHaveText("-50,000.00");
  const first = (await curve.locator("circle").first().boundingBox())!;
  await page.mouse.move(first.x + first.width / 2, first.y + first.height / 2);
  await expect(page.locator(".kline-dca-return-value b")).toHaveText("0.00%");
  await selectHistoryDcaChart(page, "danjuan");
  await expect(page.getByTestId("kline-dca-profit-pane")).toHaveAttribute("data-strategy", "danjuan");
  await expect(curve).toHaveCount(0);
  await expect(page.locator(".kline-dca-return-value b")).toHaveText("—");
  await expect(page.getByTestId("kline-dca-profit-pane")).toHaveAttribute("data-point-count", "20");
});

test("定投主图忽略迟到响应，失败可重试且切换分钟线隐藏日线交易", async ({ page }) => {
  await registerWorkbenchMocks(page);
  await registerKlineDataMocks(page, { longHistory: true, withMinuteBars: true });
  let release: (() => void) | undefined;
  let delayedDone = false;
  let failed = true;
  await page.route("**/api/market-data/dca-details", async (route) => {
    const body = route.request().postDataJSON();
    if (body.strategy === "alipay") {
      await new Promise<void>((resolve) => { release = resolve; });
      await route.fulfill({ json: dcaDetailsResponse(body, 99) }).catch(() => undefined);
      delayedDone = true;
    } else if (failed) {
      await route.fulfill({ status: 503, json: { detail: "暂时无法计算" } });
    } else await route.fulfill({ json: dcaDetailsResponse(body) });
  });
  await page.goto("/market-data/kline?symbol=1810.HK&interval=1d");
  const panel = page.getByRole("region", { name: "定投收益对比", exact: true });
  await selectHistoryDcaChart(page, "alipay");
  await expect.poll(() => Boolean(release)).toBe(true);
  await selectHistoryDcaChart(page, "fixed");
  const profit = page.getByTestId("kline-dca-profit-pane");
  await expect(profit).toContainText("定投加载失败");
  expect(await page.locator(".kline-dca-buy-marker").count()).toBe(0);
  failed = false;
  await profit.getByRole("button", { name: "重试", exact: true }).click();
  await expect(page.locator(".kline-dca-buy-marker").first()).toBeVisible();
  release?.();
  await expect.poll(() => delayedDone).toBe(true);
  await expect(profit).toContainText("常规定投");
  await expect(page.locator(".kline-dca-buy-marker").first()).toHaveAttribute("aria-label", /常规定投/);
  await selectKlineChartOption(page, "周期", "15m");
  await expect(profit).toHaveCount(0);
  await expect(page.locator(".kline-dca-buy-marker")).toHaveCount(0);
  await expect(panel).toContainText("日 K 支持买入点与收益副图。");
});

test("行情研究页支持单独查看宏观序列并从搜索跳转进入", async ({ page }) => {
  await registerWorkbenchMocks(page);
  const mocks = await registerKlineDataMocks(page);

  await page.goto("/");
  const topSearch = page.getByRole("textbox", { name: "全局搜索" });
  await topSearch.fill("USD_CNY");
  await page.locator("[data-popover-row]").filter({ hasText: "美元兑人民币" }).first().click();

  await expect(page).toHaveURL(/\/market-data\/kline\?interval=.*view=macro&macro=USD_CNY|\/market-data\/kline\?view=macro&macro=USD_CNY/);
  await expect(page.getByRole("combobox", { name: "宏观图层" })).toBeVisible();
  await expect.poll(() => mocks.getMacroBatchRequestCount()).toBeGreaterThan(0);
  await expect(page.locator(".kline-macro-chart")).toBeVisible();
});

test("行情研究页不会为同一组宏观序列重复触发 batch 请求", async ({ page }) => {
  await registerWorkbenchMocks(page);
  const mocks = await registerKlineDataMocks(page);

  await page.goto("/market-data/kline?view=macro&macro=USD_CNY");

  await expect(page.getByRole("combobox", { name: "宏观图层" })).toBeVisible();
  await expect(page.locator(".kline-macro-chart")).toBeVisible();
  await expect(page).toHaveURL(/macro=USD_CNY/);

  await expect.poll(() => mocks.getMacroBatchRequestCount()).toBe(1);

  // 等待状态同步、URL 回写和顶栏上下文更新全部跑完，确认不会因为同内容数组重建而再次请求。
  await page.waitForLoadState("networkidle");
  await page.waitForTimeout(800);
  await expect.poll(() => mocks.getMacroBatchRequestCount()).toBe(1);

  await selectKlineViewMode(page, "宏观");
  await page.waitForTimeout(300);
  await expect.poll(() => mocks.getMacroBatchRequestCount()).toBe(1);
});

test("行情研究页支持价格与宏观叠加模式", async ({ page }) => {
  await registerWorkbenchMocks(page);
  const mocks = await registerKlineDataMocks(page);

  await page.goto("/market-data/kline?symbol=1810.HK&interval=1d");
  await expect(page.getByTestId("kline-primary-chart")).toBeVisible();
  await selectKlineViewMode(page, "叠加");
  await page.getByRole("combobox", { name: "宏观图层" }).click();
  await page.locator(".ant-select-item-option-content").getByText("美元兑人民币 · USD_CNY", { exact: true }).click();
  await page.keyboard.press("Escape");

  await expect(page).toHaveURL(/view=overlay/);
  await expect.poll(() => mocks.getMacroBatchRequestCount()).toBeGreaterThan(0);
  await expect(page.locator(".kline-macro-select")).toContainText("美元兑人民币");
  await expect(page.getByRole("toolbar", { name: "K线图工具栏" })).toBeVisible();
});

test("行情研究页内切换研究模式时会同步顶栏研究视角", async ({ page }) => {
  await registerWorkbenchMocks(page);
  const mocks = await registerKlineDataMocks(page);

  await page.goto("/market-data/kline?symbol=1810.HK&interval=1d");
  await expect(page.getByTestId("kline-primary-chart")).toBeVisible();

  await selectKlineViewMode(page, "宏观");
  await expect(page).toHaveURL(/view=macro/);

  await page.getByRole("combobox", { name: "宏观图层" }).click();
  await page.locator(".ant-select-item-option-content").getByText("美元兑人民币 · USD_CNY", { exact: true }).click();
  await page.keyboard.press("Escape");
  await expect.poll(() => mocks.getMacroBatchRequestCount()).toBeGreaterThan(0);

  await selectKlineViewMode(page, "叠加");
  await expect(page).toHaveURL(/view=overlay/);
  await expect(page.locator(".kline-instrument-control input")).toHaveValue("1810.HK");
});

test("行情研究页多选宏观图层会按上下文切换模式", async ({ page }) => {
  await registerWorkbenchMocks(page);
  const mocks = await registerKlineDataMocks(page);

  await page.goto("/market-data/kline?symbol=1810.HK&interval=1d");
  await selectKlineViewMode(page, "叠加");
  await page.getByRole("combobox", { name: "宏观图层" }).click();
  await page.locator(".ant-select-item-option-content").getByText("美元兑人民币 · USD_CNY", { exact: true }).click();
  await page.locator(".ant-select-item-option-content").getByText("美国10年期国债收益率 · US_10Y_YIELD", { exact: true }).click();
  await page.keyboard.press("Escape");

  await expect(page).toHaveURL(/view=overlay/);
  await expect(page).toHaveURL(/macro=USD_CNY(?:%2C|,)US_10Y_YIELD/);
  await expect.poll(() => mocks.getMacroBatchRequestCount()).toBeGreaterThan(0);
  await expect(page.getByText("当前已经选中宏观序列；切到叠加观察即可把宏观副图与价格一起查看。")).not.toBeVisible();
});

test("信号预览支持按市场过滤", async ({ page }) => {
  await registerWorkbenchMocks(page);
  await registerDailyResearchMocks(page, [
    {
      event_id: 1,
      symbol: "1810.HK",
      name: "Xiaomi",
      market: "HK",
      market_label: "港股",
      signal_key: "ema_cross_20_100",
      signal_label: "EMA20/EMA100 金叉死叉",
      event_type: "golden_cross",
      signal_date: "2025-01-31",
      event_price: 24.05,
      latest_date: "2025-10-27",
      latest_close: 55.45,
      return_pct: 130.56,
      direction_return_pct: 130.56,
      is_direction_win: true,
      direction: "buy",
      direction_label: "买入",
      report_id: null,
    },
    {
      event_id: 2,
      symbol: "SPY",
      name: "SPDR S&P 500 ETF",
      market: "US",
      market_label: "美股",
      signal_key: "ema_cross_20_100",
      signal_label: "EMA20/EMA100 金叉死叉",
      event_type: "death_cross",
      signal_date: "2025-02-03",
      event_price: 600.12,
      latest_date: "2025-10-27",
      latest_close: 540.01,
      return_pct: -10.02,
      direction_return_pct: 11.13,
      is_direction_win: true,
      direction: "sell",
      direction_label: "卖出",
      report_id: null,
    },
  ]);

  await page.goto("/signals");
  await expect(page.getByRole("region", { name: "信号筛选与方案" })).toBeVisible();
  await expect(page.getByText("Xiaomi")).toBeVisible();
  await expect(page.getByText("SPDR S&P 500 ETF")).toBeVisible();
  await expect(page.getByText("胜率 2/2")).toBeVisible();

  const intervalReturn = page.getByLabel("查看区间收益计算过程").first();
  await intervalReturn.hover();
  await expect(page.getByText("区间收益计算", { exact: true })).toBeVisible();
  await expect(page.getByText("期末价与入场价").first()).toBeVisible();

  const maxGain = page.getByLabel("查看最大浮盈计算过程").first();
  await maxGain.hover();
  await expect(page.getByText("最大浮盈计算", { exact: true })).toBeVisible();
  await expect(page.getByText("极值价格口径", { exact: true })).toBeVisible();

  const maxDrawdown = page.getByLabel("查看最大回撤计算过程").first();
  await maxDrawdown.hover();
  await expect(page.getByText("最大回撤计算", { exact: true })).toBeVisible();

  await page.getByLabel("按市场或合约池筛选最近事件").click();
  await expect(page.getByRole("option", { name: "美股" })).toBeVisible();
  await expect(page.getByRole("option", { name: "港股" })).toBeVisible();
  await expect(page.getByRole("option", { name: "A股" })).toBeVisible();
  await expect(page.getByRole("option", { name: "日股" })).toBeVisible();
  await page.getByRole("option", { name: "港股" }).click();

  await expect(page.getByText("Xiaomi")).toBeVisible();
  await expect(page.getByText("SPDR S&P 500 ETF")).not.toBeVisible();
});

test("信号预览支持按合约池和闭合状态过滤", async ({ page }) => {
  await registerWorkbenchMocks(page);
  await registerDailyResearchMocks(page, [
    {
      event_id: 1,
      symbol: "1810.HK",
      name: "Xiaomi",
      market: "HK",
      market_label: "港股",
      signal_key: "ema_cross_20_100",
      signal_label: "EMA20/EMA100 金叉死叉",
      event_type: "golden_cross",
      signal_date: "2025-01-31",
      event_price: 24.05,
      latest_date: "2025-10-27",
      latest_close: 55.45,
      return_pct: 130.56,
      direction_return_pct: 130.56,
      is_direction_win: true,
      direction: "buy",
      direction_label: "买入",
      signal_status: 0,
      symbol_pool_key: "hk_focus",
      symbol_pool_label: "港股核心池",
      report_id: null,
    },
    {
      event_id: 2,
      symbol: "SPY",
      name: "SPDR S&P 500 ETF",
      market: "US",
      market_label: "美股",
      signal_key: "ema_cross_20_100",
      signal_label: "EMA20/EMA100 金叉死叉",
      event_type: "death_cross",
      signal_date: "2025-02-03",
      event_price: 600.12,
      latest_date: "2025-10-27",
      latest_close: 540.01,
      return_pct: -10.02,
      direction_return_pct: 11.13,
      is_direction_win: true,
      direction: "sell",
      direction_label: "卖出",
      signal_status: 1,
      symbol_pool_key: "us_core",
      symbol_pool_label: "美股核心池",
      report_id: null,
    },
  ]);

  await page.goto("/signals");
  await expect(page.getByText("Xiaomi")).toBeVisible();
  await expect(page.getByText("SPDR S&P 500 ETF")).toBeVisible();

  await page.getByLabel("按市场或合约池筛选最近事件").click();
  await page.getByRole("option", { name: "美股核心池 (1)" }).click();
  await expect(page.getByText("SPDR S&P 500 ETF")).toBeVisible();
  await expect(page.getByText("Xiaomi")).not.toBeVisible();

  await page.getByLabel("按信号是否闭合筛选最近事件").click();
  await page.getByRole("option", { name: "已闭合" }).click();
  await expect(page.getByText("SPDR S&P 500 ETF")).not.toBeVisible();
  await expect(page.getByText("最近 60 天没有符合筛选条件的闭环信号")).toBeVisible();

  await page.getByLabel("按信号是否闭合筛选最近事件").click();
  await page.getByRole("option", { name: "进行中" }).click();
  await expect(page.getByText("SPDR S&P 500 ETF")).toBeVisible();
});

test("信号预览支持切换范围和时间排序", async ({ page }) => {
  await registerWorkbenchMocks(page);
  await registerDailyResearchMocks(page, [
    {
      event_id: 1,
      symbol: "1810.HK",
      name: "Xiaomi",
      market: "HK",
      market_label: "港股",
      signal_key: "ema_cross_20_100",
      signal_label: "EMA20/EMA100 金叉死叉",
      event_type: "golden_cross",
      signal_date: "2025-01-31",
      event_price: 24.05,
      latest_date: "2025-10-27",
      latest_close: 55.45,
      return_pct: 130.56,
      direction_return_pct: 130.56,
      is_direction_win: true,
      direction: "buy",
      direction_label: "买入",
      report_id: null,
    },
    {
      event_id: 2,
      symbol: "SPY",
      name: "SPDR S&P 500 ETF",
      market: "US",
      market_label: "美股",
      signal_key: "ema_cross_20_100",
      signal_label: "EMA20/EMA100 金叉死叉",
      event_type: "death_cross",
      signal_date: "2025-02-03",
      event_price: 600.12,
      latest_date: "2025-10-27",
      latest_close: 540.01,
      return_pct: -10.02,
      direction_return_pct: 11.13,
      is_direction_win: true,
      direction: "sell",
      direction_label: "卖出",
      report_id: null,
    },
  ]);

  await page.goto("/signals");
  await expect(page.getByText("最近 60 个自然日信号闭环")).toBeVisible();
  await expect(page.locator(".signal-table-row.is-link-row").first()).toContainText("Xiaomi");

  await page.getByLabel("选择最近信号时间范围").click();
  await page.getByRole("option", { name: /^20天$/ }).click();
  await expect(page.getByText("最近 20 个自然日信号闭环")).toBeVisible();

  await page.getByLabel("选择最近信号排序方式").click();
  await page.getByRole("option", { name: "最新开始" }).click();
  await expect(page.locator(".signal-table-row.is-link-row").first()).toContainText("SPDR S&P 500 ETF");

  await page.getByLabel("选择最近信号排序方式").click();
  await page.getByRole("option", { name: "最早开始" }).click();
  await expect(page.locator(".signal-table-row.is-link-row").first()).toContainText("Xiaomi");
});

test("信号预览胜率筛选可以恢复为不限", async ({ page }) => {
  await registerWorkbenchMocks(page);
  const searchBodies: Array<Record<string, unknown>> = [];
  page.on("request", (request) => {
    if (request.url().includes("/api/signals/segments/search")) {
      searchBodies.push(request.postDataJSON() as Record<string, unknown>);
    }
  });

  await page.goto("/signals");
  const winRateSelect = page.getByLabel("按窗口内合约胜率下限筛选");
  await winRateSelect.click();
  await page.getByRole("option", { name: "≥ 50%" }).click();
  await expect.poll(() => searchBodies.some((body) => body.min_win_rate === 50)).toBe(true);

  await winRateSelect.click();
  await page.getByRole("option", { name: "不限", exact: true }).click();
  await expect(page.locator(".signal-field.is-win-rate")).toContainText("不限");

  const requestCountBeforeSort = searchBodies.length;
  await page.getByLabel("选择最近信号排序方式").click();
  await page.getByRole("option", { name: "最新开始" }).click();
  await expect.poll(() => searchBodies.length).toBeGreaterThan(requestCountBeforeSort);
  await expect.poll(() => searchBodies.at(-1)).not.toHaveProperty("min_win_rate");
});

test("信号预览默认展示收益综合图，交易记录按页签加载", async ({ page }) => {
  await registerWorkbenchMocks(page);
  const requestCounts = { equity: 0, trades: 0 };
  page.on("request", (request) => {
    const url = request.url();
    if (url.includes("/api/signals/segments/equity-curve")) {
      requestCounts.equity += 1;
    }
    if (url.includes("/api/signals/segments/trade-records")) {
      requestCounts.trades += 1;
    }
  });

  await page.goto("/signals");
  await expect(page.getByRole("region", { name: "信号筛选与方案" })).toBeVisible();
  await expect.poll(() => requestCounts.equity).toBe(1);
  await expect.poll(() => requestCounts.trades, { timeout: 800 }).toBe(0);
  await expect(page.getByLabel("信号段累计收益曲线")).toBeVisible();
  await expect(page.getByText("研究盈亏与交易热点")).toBeVisible();
  await expect(page.getByText(/交易热力图：颜色越深/)).toBeVisible();
  await expect(page.getByText(/紫色虚线为沪深300ETF归一化走势/)).toBeVisible();
  await expect(page.getByLabel("收益曲线核心指标")).toContainText("最大回撤");
  await expect(page.locator(".signal-kpi-section.is-overall")).toBeVisible();
  await expect(page.getByLabel("研究盈亏、研究累计收益率和买卖信号热力图")).toBeVisible();
  await expect(page.getByText("Runtime Error")).toHaveCount(0);

  await page.getByRole("tab", { name: "交易记录" }).click();
  await expect.poll(() => requestCounts.trades).toBe(1);
  await expect(page.getByText("SPDR S&P 500 ETF", { exact: true })).toBeVisible();
});

test("信号预览在接口无市场选项时仍展示固定市场筛选", async ({ page }) => {
  await registerWorkbenchMocks(page);
  await registerDailyResearchMocks(page, []);

  await page.goto("/signals");
  await expect(page.getByRole("region", { name: "信号筛选与方案" })).toBeVisible();
  await expect(page.getByText("最近 60 天没有符合筛选条件的闭环信号")).toBeVisible();

  await page.getByLabel("按市场或合约池筛选最近事件").click();

  await expect(page.getByRole("option", { name: "全部市场与合约池" })).toBeVisible();
  await expect(page.getByRole("option", { name: "美股" })).toBeVisible();
  await expect(page.getByRole("option", { name: "港股" })).toBeVisible();
  await expect(page.getByRole("option", { name: "A股" })).toBeVisible();
  await expect(page.getByRole("option", { name: "日股" })).toBeVisible();
});

test("信号预览点击后会带入 K 线信号并聚焦到事件日期", async ({ page }) => {
  await registerWorkbenchMocks(page);
  await registerDailyResearchMocks(page, [
    {
      event_id: 1,
      symbol: "1810.HK",
      name: "Xiaomi",
      market: "HK",
      market_label: "港股",
      signal_key: "ema_cross_20_100",
      signal_label: "EMA20/EMA100 金叉死叉",
      event_type: "golden_cross",
      signal_date: "2025-01-31",
      event_price: 24.05,
      latest_date: "2025-10-27",
      latest_close: 55.45,
      return_pct: 130.56,
      direction_return_pct: 130.56,
      is_direction_win: true,
      direction: "buy",
      direction_label: "买入",
      report_id: null,
    },
  ]);
  const mocks = await registerKlineDataMocks(page, { longHistory: true });

  await page.goto("/signals");
  await expect(page.getByRole("region", { name: "信号筛选与方案" })).toBeVisible();
  await page.getByRole("link", { name: /查看 1810\.HK EMA20\/EMA100 金叉死叉 闭环信号 K 线/ }).click();

  await expect(page).toHaveURL(/\/market-data\/kline\?[^\\n]*symbol=1810\.HK/);
  await expect(page).toHaveURL(/signal_key=ema_cross_20_100/);
  await expect(klineChartSelectedOption(page, "信号")).toContainText("EMA");
  await expect.poll(() => mocks.getSignalBatchRequestCount()).toBe(1);
  await showSignalInfo(page);
  await expect(page.getByTestId("kline-signal-layer-status")).toContainText("当前信号：1 类 / 买 1 / 卖 0");
  await page.keyboard.press("Escape");
  await expect.poll(async () => page.getByTestId("kline-signal-event-overlay").locator(".kline-signal-marker").count()).toBeGreaterThan(0);
});


test("研究页面首次查询使用当前分页大小且不重复下载基准行情", async ({ page }) => {
  await registerWorkbenchMocks(page);
  await registerDailyResearchMocks(page, []);
  await page.setViewportSize({ width: 1280, height: 720 });
  const searches: Record<string, unknown>[] = [];
  const bars: string[] = [];
  page.on("request", (request) => {
    if (request.url().includes("/api/signals/segments/search")) searches.push(request.postDataJSON());
    if (request.url().includes("/api/market-data/bars?")) bars.push(request.url());
  });
  await page.goto("/signals");
  await expect.poll(() => searches.length).toBe(1);
  expect(searches[0].page_size).toBe(12);
  await page.setViewportSize({ width: 2560, height: 1440 });
  await expect.poll(() => searches.length).toBe(2);
  expect(searches[1].page_size).toBe(16);
  expect(searches[1].page).toBe(1);
  expect(bars).toEqual([]);
});


test("K 线候选合约按需搜索且首屏不请求 Yahoo 联想", async ({ page }) => {
  await registerWorkbenchMocks(page);
  await registerDailyResearchMocks(page, []);
  await registerKlineDataMocks(page);
  const localQueries: string[] = [];
  const remoteQueries: string[] = [];
  await page.route("**/api/market-data/instruments/search?**", async (route) => {
    const query = new URL(route.request().url()).searchParams.get("q") || "";
    localQueries.push(query);
    await route.fulfill({ json: query === "沪深" ? [{symbol: "510300.SS", name: "沪深300ETF", exchange: "SH", intervals: ["1d"]}] : [] });
  });
  await page.route("**/api/market-data/symbol-lookup?**", async (route) => {
    remoteQueries.push(route.request().url());
    await route.fulfill({ json: [] });
  });
  await page.goto("/market-data/kline?symbol=1810.HK&interval=1d");
  await expect(page.getByTestId("kline-primary-chart")).toBeVisible();
  expect(localQueries).toEqual([]);
  expect(remoteQueries).toEqual([]);
  const input = page.getByPlaceholder("搜索合约代码 / 名称");
  await input.fill("沪深");
  await expect(page.getByRole("option", { name: /沪深300ETF/ })).toBeVisible();
  expect(localQueries).toContain("沪深");
  await input.press("Escape");
  await expect(page.getByRole("combobox").filter({has: input})).toHaveAttribute("aria-expanded", "false");
});


test("信号曲线和明细遇到版本变化会刷新列表并重新查询", async ({ page }) => {
  await registerWorkbenchMocks(page);
  await registerDailyResearchMocks(page, []);
  let version = 0;
  const equityVersions: number[] = [];
  const tradeVersions: number[] = [];
  await page.route("**/api/signals/segments/search", async (route) => {
    version += 1;
    await route.fulfill({ json: { items: [], total: 0, count: 0, page: 1, page_size: 12, pages: 0,
      summary: {}, query_key: "fixture", data_version: version } });
  });
  await page.route("**/api/signals/segments/equity-curve/query", async (route) => {
    const requested = route.request().postDataJSON().data_version;
    equityVersions.push(requested);
    await route.fulfill(requested === 1
      ? { status: 409, json: { detail: "signals 数据版本已从 1 更新为 2" } }
      : { json: { points: [], benchmark_bars: [], data_version: requested } });
  });
  await page.route("**/api/signals/segments/trade-records/query", async (route) => {
    const requested = route.request().postDataJSON().data_version;
    tradeVersions.push(requested);
    await route.fulfill(requested === 2
      ? { status: 409, json: { detail: "signals 数据版本已从 2 更新为 3" } }
      : { json: { items: [], total: 0, count: 0, pages: 0, page: 1, page_size: 10, data_version: requested } });
  });
  await page.goto("/signals");
  await expect.poll(() => equityVersions).toEqual([1, 2]);
  await page.getByRole("tab", { name: "交易记录" }).click();
  await expect.poll(() => tradeVersions).toEqual([2, 3]);
  expect(version).toBe(3);
});


for (const status of [422, 503]) {
  test(`信号查询 ${status} 错误不会无限重试且可手动恢复`, async ({ page }) => {
    await registerWorkbenchMocks(page);
    await registerDailyResearchMocks(page, []);
    let count = 0;
    let recovered = false;
    await page.route("**/api/signals/segments/search", async (route) => {
      count += 1;
      await route.fulfill(recovered
        ? { json: { items: [], total: 0, count: 0, page: 1, page_size: 12, pages: 0, summary: {} } }
        : { status, json: { detail: "测试接口暂不可用" } });
    });
    await page.goto("/signals");
    await expect(page.getByText("测试接口暂不可用").first()).toBeVisible();
    // 覆盖旧实现每 500ms 反复重试的窗口。
    await page.waitForTimeout(3000);
    expect(count).toBe(status === 503 ? 2 : 1);
    recovered = true;
    await page.locator(".signal-table-error").getByRole("button", { name: "重新读取", exact: true }).click();
    await expect(page.getByText("测试接口暂不可用")).toHaveCount(0);
    expect(count).toBe(status === 503 ? 3 : 2);
  });
}


for (const width of [1600, 390]) {
  test(`定投工作区原位展示模拟结果并保留历史功能 ${width}px`, async ({ page }, testInfo) => {
    await page.setViewportSize({ width, height: 1000 });
    await registerWorkbenchMocks(page);
    await registerKlineDataMocks(page, { longHistory: true });
    const mock = await registerScenarioMocks(page);
    const errors: string[] = [];
    page.on("pageerror", error => errors.push(error.message));
    await page.goto("/market-data/kline?symbol=1810.HK&interval=1d&signal_key=ema_cross_20_100");
    // 等待客户端响应式工具栏和图表完成挂载，避免点击服务端初始布局的旧坐标。
    await expect(page.getByTestId("kline-primary-chart").locator("canvas").first()).toBeVisible();
    const panel = page.locator(".dca-research-panel");
    const close = () => page.keyboard.press("Escape");
    await openMode(page, "持仓模拟");
    await panel.getByLabel("当前持仓总成本（含已付买入费用）", { exact: true }).fill("120000");
    await panel.getByLabel("当前持股数量", { exact: true }).fill("1000");
    await expect(panel.locator(".kline-dca-primary-metrics").first()).toContainText("-20,000.00");
    await expect(panel.getByLabel("模拟期限", { exact: true })).toHaveValue("12");
    await testInfo.attach("持仓与情景输入", { body: await page.screenshot(), contentType: "image/png" });
    await panel.getByRole("button", { name: "开始情景模拟", exact: true }).click();
    await expect(panel).toBeVisible();
    await expect(researchView(panel, "查看数据")).toHaveAttribute("aria-selected", "true");
    await expect(panel.getByRole("tab", { name: "收益概览", exact: true })).toHaveAttribute("aria-selected", "true");
    await expect(panel).toContainText("四种算法 · 同一价格路径");
    expect(mock.requests).toHaveLength(1);
    expect(mock.requests[0]).toMatchObject({ cost: 120000, units: 1000, months: 12, seed: 42,
      fingerprint: "fixture-snapshot", parameters: { base_quantity: null } });
    await expect.poll(() => mock.details.some(row => row.path_id === 17 && row.strategy === "fixed")).toBe(true);
    if (width > 1180) {
      const before = await page.getByTestId("kline-primary-chart").boundingBox();
      const side = await panel.boundingBox();
      expect(before!.x + before!.width).toBeLessThanOrEqual(side!.x + 1);
      await panel.locator(".kline-panel-tabs").getByRole("tab", { selected: true }).dblclick();
      await expect(panel).toHaveClass(/is-expanded/);
      await panel.locator(".kline-panel-tabs").getByRole("tab", { selected: true }).dblclick();
    }
    await panel.getByRole("tab", { name: "情景分布", exact: true }).click();
    await expect(panel.locator(".dca-scenario-cards button")).toHaveCount(4);
    await expect(panel.getByText("全部路径统计", { exact: false }).first()).toBeVisible();
    await testInfo.attach("模拟结果面板", { body: await page.screenshot(), contentType: "image/png" });
    await page.screenshot({ path: testInfo.outputPath(`dca-panel-${width}.png`) });
    await close();
    const chart = page.getByTestId("kline-primary-chart");

    const profit = page.getByTestId("kline-dca-profit-pane");
    await expect(chart).toHaveAttribute("data-future-count", "20");
    await expect(chart).toHaveAttribute("data-bar-count", "321");
    await expect(chart).toHaveAttribute("data-last-date", "2027-10-21");
    await expect(profit).toHaveAttribute("data-point-count", "21");
    await expect(profit).toContainText("收益率（左轴）");
    await expect(page.getByTestId("kline-scenario-boundary")).toHaveAttribute("data-connected", "true");
    await expect(page.getByTestId("kline-scenario-boundary")).toContainText("历史收盘 100.00 → 模拟开盘 100.00");
    const scenarioReadsBeforeClose = mock.details.length;
    const scenarioMarkersBeforeClose = await page.locator(".kline-dca-trade-marker").count();
    await profit.getByRole("button", { name: "关闭情景收益副图", exact: true }).click();
    await expect(profit).toHaveCount(0);
    await expect(chart).toHaveAttribute("data-future-count", "20");
    await expect(page.locator(".kline-dca-trade-marker")).toHaveCount(scenarioMarkersBeforeClose);
    await page.getByRole("button", { name: "管理副图", exact: true }).click();
    await page.getByRole("group", { name: "副图管理", exact: true }).getByRole("checkbox", { name: "情景收益", exact: true }).check();
    await page.keyboard.press("Escape");
    await expect(profit).toHaveAttribute("data-source", "scenario");
    expect(mock.details.length).toBe(scenarioReadsBeforeClose);
    expect(mock.requests).toHaveLength(1);
    await page.getByRole("button", { name: "情景与路径设置" }).click();
    await page.getByLabel("图上代表路径", { exact: true }).selectOption("3");
    await page.keyboard.press("Escape");
    await expect.poll(() => mock.details.at(-1)?.path_id).toBe(3);
    await page.getByRole("button", { name: "放大", exact: true }).click();
    await page.waitForTimeout(160); // 等待图表 80ms 缩放动画与覆盖层重绘。
    const markerBeforeAlgorithm = await page.locator(".kline-dca-trade-marker").last().getAttribute("style");
    const chartInstanceBefore = await chart.getAttribute("k-line-chart-id");
    await page.getByLabel("定投算法", { exact: true }).selectOption("danjuan");
    await expect.poll(() => mock.details.at(-1)).toMatchObject({ path_id: 3, strategy: "danjuan" });
    await expect(chart).toHaveAttribute("k-line-chart-id", chartInstanceBefore!);
    await expect(page.locator(".kline-dca-trade-marker").last()).toHaveAttribute("style", markerBeforeAlgorithm!);
    await page.locator(".kline-dca-skip-marker").first().click();
    await expect(page.getByTestId("kline-dca-trade-popover")).toContainText("本次可买计划股数不足一手");
    await expect(page.getByTestId("kline-dca-trade-popover")).toContainText("未来情景模拟");
    await page.getByTestId("kline-dca-trade-popover").getByRole("button", { name: "查看完整记录" }).click();
    const selectedPlan = panel.locator(".dca-record-selected");
    await expect(selectedPlan).toContainText("跳过买入");
    await selectedPlan.getByRole("button", { name: /在K线定位/ }).click();
    await expect(page.locator(".kline-dca-trade-marker.is-located")).toBeVisible();
    if (width > 1180) await close();
    else await expect(panel).toBeHidden();
    await page.getByRole("button", { name: "情景与路径设置" }).click();
    await page.getByLabel("情景收益口径", { exact: true }).selectOption("total");
    await page.keyboard.press("Escape");
    await expect(profit).toContainText("情景累计总盈亏");
    await expect(profit.locator(".kline-dca-return-value")).toContainText("12.00%");
    await openResearch(page, "查看数据");
    await expect(panel.getByRole("tab", { name: "执行记录", exact: true })).toHaveAttribute("aria-selected", "true");
    await panel.getByRole("tab", { name: "投入与规则", exact: true }).click();
    await expect(panel.getByRole("tabpanel", { name: "投入与规则", exact: true })).toContainText("期初持股");
    await close();
    await openMode(page, "历史定投");
    await expect(chart).toHaveAttribute("data-source", "history");
    await expect(chart).toHaveAttribute("data-bar-count", "300");
    await openResearch(page, "查看数据");
    await expect(panel.getByLabel("常规定投收益汇总")).toContainText("50,000.00");
    await close();
    await openMode(page, "持仓模拟");
    await expect(chart).toHaveAttribute("data-future-count", "20");
    await openResearch(page, "参数设置");
    await expect(panel.getByLabel("当前持股数量", { exact: true })).toHaveValue("1000");
    await panel.getByLabel("当前持股数量", { exact: true }).fill("1200");
    await close();
    await openResearch(page, "参数设置");
    await expect(panel.getByLabel("当前持股数量", { exact: true })).toHaveValue("1200");
    await researchView(panel, "查看数据").click();
    await expect(panel).toContainText("参数未应用，显示上次结果");
    await openMode(page, "历史定投");
    await researchView(panel, "查看数据").click();
    await panel.getByRole("tab", { name: "收益概览", exact: true }).click();
    await panel.getByRole("radio", { name: "蛋卷智能定投", exact: true }).locator("xpath=ancestor::label").click();
    await expect(panel.getByLabel("蛋卷智能定投收益汇总")).toBeVisible();
    await openMode(page, "持仓模拟");
    await expect(panel.getByRole("tab", { name: "投入与规则", exact: true })).toHaveAttribute("aria-selected", "true");
    await expect(panel).toContainText("参数未应用，显示上次结果");
    expect(mock.requests).toHaveLength(1);
    expect(errors).toEqual([]);
    expect(await panel.locator(".dca-research-body").evaluate(el => el.scrollWidth <= el.clientWidth + 1)).toBe(true);
  });
}

test("已有持仓进度持续显示实际完成条数，完整结果到达后才绘制主图", async ({ page }) => {
  await registerWorkbenchMocks(page);
  await registerKlineDataMocks(page, { longHistory: true });
  await registerScenarioMocks(page);
  await page.goto("/market-data/kline?symbol=1810.HK&interval=1d");
  // 用真正的分块 ReadableStream 控制结果到达时点，验证进度在结果之前可见。
  await page.evaluate(() => {
    const originalFetch = window.fetch;
    window.fetch = async (...args) => {
      const response = await originalFetch(...args);
      if (!String(args[0]).endsWith("/api/market-data/dca-scenarios")) return response;
      const lines = (await response.text()).trim().split("\n");
      const encoder = new TextEncoder();
      const stream = new ReadableStream({ start(controller) {
        controller.enqueue(encoder.encode(lines.slice(0, -1).join("\n") + "\n"));
        Object.assign(window, { finishScenarioTest: () => { controller.enqueue(encoder.encode(lines.at(-1)! + "\n")); controller.close(); } });
      } });
      return new Response(stream, { status: 200, headers: response.headers });
    };
  });
  await page.getByRole("button", { name: "打开定投分析" }).click();
  const dialog = page.locator(".dca-research-panel");
  await page.getByRole("button", { name: "收起定投面板", exact: true }).click();
  await openMode(page, "持仓模拟");
  await dialog.getByLabel("当前持仓总成本（含已付买入费用）", { exact: true }).fill("120000");
  await dialog.getByLabel("当前持股数量", { exact: true }).fill("1000");
  await dialog.getByRole("button", { name: "开始情景模拟", exact: true }).click();
  const progress = dialog.getByRole("progressbar", { name: "情景模拟计算进度" });
  await expect(progress).toHaveAttribute("aria-valuenow", "50");
  await expect(progress).toContainText("400 / 800 条路径");
  await expect(progress).toContainText("低波动横盘");
  await expect(page.getByTestId("kline-primary-chart")).toHaveAttribute("data-future-count", "0");
  await page.evaluate(() => (window as unknown as { finishScenarioTest: () => void }).finishScenarioTest());
  await expect(page.getByTestId("kline-primary-chart")).toHaveAttribute("data-future-count", "20");
  await researchView(dialog, "参数设置").click();
  await expect(dialog.getByRole("progressbar", { name: "情景模拟计算进度" })).toHaveAttribute("aria-valuenow", "100");
});

test("已有持仓历史不足须明确设置波动率，快照变化提示重算", async ({ page }) => {
  await registerWorkbenchMocks(page);
  await registerKlineDataMocks(page, { longHistory: true });
  const mock = await registerScenarioMocks(page, true);
  await page.goto("/market-data/kline?symbol=1810.HK&interval=1d");
  await page.getByRole("button", { name: "打开定投分析" }).click();
  const dialog = page.locator(".dca-research-panel");
  await page.getByRole("button", { name: "收起定投面板", exact: true }).click();
  await openMode(page, "持仓模拟");
  await dialog.getByLabel("当前持仓总成本（含已付买入费用）", { exact: true }).fill("120000");
  await dialog.getByLabel("当前持股数量", { exact: true }).fill("1000");
  const simulate = dialog.getByRole("button", { name: "开始情景模拟", exact: true });
  await expect(simulate).toBeDisabled();
  await expect(dialog).toContainText("历史样本不足，请明确填写并确认人工年化波动率。");
  await dialog.getByLabel("人工年化波动率（%，留空使用历史估计）", { exact: true }).fill("0");
  await expect(simulate).toBeEnabled();
  await dialog.getByRole("button", { name: "后续投入设置", exact: true }).click();
  await expect(dialog.getByLabel("资金模式", { exact: true })).toHaveCount(0);
  await dialog.getByRole("button", { name: "保存后续投入设置", exact: true }).click();
  expect(mock.requests).toHaveLength(0);
  await simulate.click();
  await expect.poll(() => mock.requests.length).toBe(1);
  expect(mock.requests[0]).toMatchObject({ manual_volatility: 0, parameters: { base_quantity: null } });

  await expect(page.getByTestId("kline-primary-chart")).toHaveAttribute("data-future-count", "20");
  await researchView(dialog, "参数设置").click();
  await expect(dialog.getByLabel("当前持股数量", { exact: true })).toHaveValue("1000");
  await page.route("**/api/market-data/dca-scenarios", (route) => route.fulfill({ status: 400,
    json: { detail: "行情或交易规则已变化，请刷新估值并重新模拟。" } }));
  await simulate.click();
  await expect(dialog).toContainText("行情或交易规则已变化，请刷新估值并重新模拟。");
  await researchView(dialog, "参数设置").click();
  await expect(dialog.getByLabel("当前持股数量", { exact: true })).toHaveValue("1000");
});

test("已有持仓计算中关闭重开可取消等待，迟到结果不覆盖新结果", async ({ page }) => {
  await registerWorkbenchMocks(page);
  await registerKlineDataMocks(page, { longHistory: true });
  await registerScenarioMocks(page);
  let release: () => void = () => {};
  const pending = new Promise<void>((resolve) => { release = resolve; });
  let calls = 0;
  await page.route("**/api/market-data/dca-scenarios", async (route) => {
    calls += 1;
    if (calls > 1) return route.fallback();
    await pending;
    await route.fulfill({ json: { invalid_late_result: true } }).catch(() => {});
  });
  await page.goto("/market-data/kline?symbol=1810.HK&interval=1d");
  await page.getByRole("button", { name: "打开定投分析" }).click();
  const dialog = page.locator(".dca-research-panel");
  await page.keyboard.press("Escape");
  await openMode(page, "持仓模拟");
  await dialog.getByLabel("当前持仓总成本（含已付买入费用）", { exact: true }).fill("120000");
  await dialog.getByLabel("当前持股数量", { exact: true }).fill("1000");
  await dialog.getByRole("button", { name: "开始情景模拟", exact: true }).click();
  await expect.poll(() => calls).toBe(1);
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
  await expect(page.getByRole("progressbar", { name: "情景模拟计算进度" })).toHaveAttribute("aria-valuenow", "0");
  await openResearch(page, "参数设置");
  await dialog.getByRole("button", { name: "取消计算", exact: true }).click();
  await dialog.getByRole("button", { name: "开始情景模拟", exact: true }).click();
  await expect(page.getByTestId("kline-primary-chart")).toHaveAttribute("data-future-count", "20");
  release();
  await page.waitForTimeout(300);
  await expect(page.getByTestId("kline-primary-chart")).toHaveAttribute("data-future-count", "20");
  await page.keyboard.press("Escape");
  await openResearch(page, "查看数据");
  await expect(dialog.getByRole("region", { name: "K线情景模拟控制" })).toContainText("本路径未来盈亏");
});

test("交易点直达记录并反向定位，筛选分页草稿与阅读状态分别保留", async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1600, height: 1000 });
  await registerWorkbenchMocks(page);
  await registerKlineDataMocks(page, { longHistory: true, withMinuteBars: true });
  let detailCalls = 0;
  page.on("request", request => { if (request.url().includes("/api/market-data/dca-details")) detailCalls++; });
  await page.goto("/market-data/kline?symbol=1810.HK&interval=1d");
  const panel = page.locator(".dca-research-panel");
  await openResearch(page, "查看数据");
  await panel.getByRole("tab", { name: "执行记录", exact: true }).click();
  await panel.getByText("模拟买入 20", { exact: true }).click();
  await panel.locator(".ant-pagination-next").click();
  await panel.locator(".ant-table-row-expand-icon").first().click();
  await expect(panel).toContainText("第 10 期 · 这次买入说明");
  await page.keyboard.press("Escape");
  await openResearch(page, "查看数据");
  await expect(panel.locator(".ant-pagination-item-active")).toHaveText("2");
  await expect(panel.getByText("第 10 期 · 这次买入说明")).toBeVisible();
  await expect(panel.getByRole("radio", { name: "模拟买入 20", exact: true })).toBeChecked();
  await panel.locator(".kline-panel-tabs").getByRole("tab", { selected: true }).dblclick();
  await expect(panel.locator(".ant-pagination-item-active")).toHaveText("2");
  await panel.locator(".kline-panel-tabs").getByRole("tab", { selected: true }).dblclick();
  await page.keyboard.press("Escape");
  await setHistoryDcaMarkers(page, true);
  const marker = page.locator(".kline-dca-buy-marker").first();
  const date = await marker.getAttribute("data-trade-date");
  await marker.click();
  await page.getByTestId("kline-dca-trade-popover").getByRole("button", { name: "查看完整记录" }).click();
  await expect(panel.getByRole("tab", { name: "执行记录", exact: true })).toHaveAttribute("aria-selected", "true");
  const selected = panel.locator(".dca-record-selected");
  await expect(selected).toContainText(date!);
  await expect(panel.getByRole("radio", { name: "全部 20", exact: true })).toBeChecked();
  await expect(selected.locator(".ant-table-row-expand-icon")).toHaveAttribute("aria-expanded", "true");
  const beforeLocate = detailCalls;
  await selected.getByRole("button", { name: /在K线定位/ }).click();
  await expect(page.locator(".kline-dca-trade-marker.is-located")).toHaveAttribute("data-trade-date", date!);
  await expect(panel).toBeVisible();
  await page.getByRole("button", { name: "放大", exact: true }).click();
  await page.waitForTimeout(400);
  expect(detailCalls).toBe(beforeLocate);
  await panel.getByRole("tab", { name: "每日资产", exact: true }).click();
  await panel.locator(".ant-pagination-next").click();
  await researchView(panel, "参数设置").click();
  await panel.getByLabel("定投方式", { exact: true }).selectOption("quantity");
  await panel.getByLabel("基准数量方式", { exact: true }).selectOption("custom");
  await panel.getByLabel("每期基准股数（股／份）", { exact: true }).fill("987");
  await researchView(panel, "查看数据").click();
  await expect(panel).toContainText("参数未应用，显示上次结果");
  await expect(panel.locator(".ant-pagination-item-active")).toHaveText("2");
  await page.keyboard.press("Escape");
  await openResearch(page, "参数设置");
  await expect(panel.getByLabel("每期基准股数（股／份）", { exact: true })).toHaveValue("987");
  await panel.getByRole("button", { name: "取消修改", exact: true }).click();
  await expect(panel).not.toContainText("参数未应用，显示上次结果");
  await page.screenshot({ path: testInfo.outputPath("linked-records-desktop.png") });
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: /全屏看图$/ }).click();
  await openResearch(page, "查看数据");
  await expect(panel).toHaveAttribute("role", "dialog");
  await page.keyboard.press("Escape");
  await expect(panel).toBeHidden();
  await expect(page.getByRole("button", { name: /退出全屏$/ })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("button", { name: /全屏看图$/ })).toBeVisible();
  await selectKlineChartOption(page, "周期", "15m");
  await expect(page.getByTestId("kline-dca-profit-pane")).toHaveCount(0);
  await openResearch(page, "查看数据");
  await panel.getByRole("tab", { name: "执行记录", exact: true }).click();
  await panel.getByRole("button", { name: /在K线定位/ }).first().click();
  await expect(klineChartSelectedOption(page, "周期")).toHaveText("1d");
  await expect(page.locator(".kline-dca-trade-marker.is-located")).toBeVisible();
});

test("模拟后台完成不抢回历史模式和正在阅读的数据页签", async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 1000 });
  await registerWorkbenchMocks(page);
  await registerKlineDataMocks(page, { longHistory: true });
  const mock = await registerScenarioMocks(page);
  let release: () => void = () => {};
  const pending = new Promise<void>(resolve => { release = resolve; });
  await page.route("**/api/market-data/dca-scenarios", async route => { await pending; await route.fallback(); });
  await page.goto("/market-data/kline?symbol=1810.HK&interval=1d");
  const toolbar = page.getByRole("region", { name: "定投工作区", exact: true });
  const panel = page.locator(".dca-research-panel");
  await openMode(page, "持仓模拟");
  await panel.getByLabel("当前持仓总成本（含已付买入费用）", { exact: true }).fill("120000");
  await panel.getByLabel("当前持股数量", { exact: true }).fill("1000");
  await panel.getByRole("button", { name: "开始情景模拟", exact: true }).click();
  await expect(panel.getByRole("progressbar", { name: "情景模拟计算进度" })).toBeVisible();
  await page.keyboard.press("Escape");
  await openMode(page, "历史定投");
  await openResearch(page, "查看数据");
  await panel.getByRole("tab", { name: "执行记录", exact: true }).click();
  release();
  await expect(toolbar.getByRole("status")).toHaveCount(0);
  await expect(toolbar).toHaveAttribute("data-dca-mode", "history");
  await expect(panel.getByRole("tab", { name: "执行记录", exact: true })).toHaveAttribute("aria-selected", "true");
  await expect(page.getByTestId("kline-primary-chart")).toHaveAttribute("data-source", "history");
  await openMode(page, "持仓模拟");
  await expect(page.getByTestId("kline-primary-chart")).toHaveAttribute("data-future-count", "20");
  expect(mock.requests).toHaveLength(1);
});

test("切换筛选会取消旧查询待执行的重试", async ({ page }) => {
  await registerWorkbenchMocks(page);
  await registerDailyResearchMocks(page, []);
  await page.clock.install({ time: new Date("2026-10-25T00:00:00Z") });
  let oldRequests = 0;
  let newRequests = 0;
  let releaseFailure!: () => void;
  const failureGate = new Promise<void>(resolve => { releaseFailure = resolve; });
  await page.route("**/api/signals/segments/search", async (route) => {
    if (route.request().postDataJSON().market === "HK") {
      newRequests += 1;
      await route.fulfill({ json: { items: [], total: 0, count: 0, page: 1, page_size: 12, pages: 0, summary: {} } });
    } else {
      oldRequests += 1;
      await failureGate;
      await route.fulfill({ status: 503, json: { detail: "测试接口暂不可用" } });
    }
  });
  await page.goto("/signals");
  await expect.poll(() => oldRequests).toBe(1);
  await page.clock.pauseAt(new Date(await page.evaluate(() => Date.now()) + 1000));
  releaseFailure();
  await expect(page.getByText("测试接口暂不可用").first()).toBeVisible();
  const scope = page.getByLabel("按市场或合约池筛选最近事件");
  await scope.evaluate(element => element.scrollIntoView({ block: "center" }));
  const inputBox = (await scope.boundingBox())!;
  await page.mouse.click(inputBox.x + inputBox.width / 2, inputBox.y + inputBox.height / 2);
  await page.clock.runFor(200);
  const option = page.getByRole("option", { name: "港股", exact: true });
  await expect(option).toBeVisible();
  const optionBox = (await option.boundingBox())!;
  await page.mouse.click(optionBox.x + optionBox.width / 2, optionBox.y + optionBox.height / 2);
  // 明确让 400ms 筛选防抖在 1000ms 重试期限前完成，不依赖机器渲染速度。
  await page.clock.runFor(400);
  await expect.poll(() => newRequests).toBe(1);
  await page.clock.runFor(1200);
  expect(oldRequests).toBe(1);
});


for (const width of [1600, 390]) {
  test(`主图展示退出回本线与盈利时间带且不新增副图 ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 1000 });
    await registerWorkbenchMocks(page);
    await registerKlineDataMocks(page, { longHistory: true });
    const rolling = await registerRollingMocks(page);
    const calls: Record<string, unknown>[] = [], errors: string[] = [];
    await page.route("**/api/market-data/dca-details", async route => {
      const body = route.request().postDataJSON(); calls.push(body);
      const data = dcaDetailsResponse(body);
      const bars = buildDailyBars(true).filter(bar => bar.bar_time.slice(0, 10) >= String(body.start_date) && bar.bar_time.slice(0, 10) <= String(body.end_date));
      const sample = data.equity_curve[0];
      data.equity_curve = bars.map((bar, index) => {
        const date = bar.bar_time.slice(0, 10), invested = 10000 + Math.floor(index / 7) * 1000;
        const rate = index < bars.length / 3 ? -5 : index < bars.length * 2 / 3 ? 5 : -2;
        const profit = invested * rate / 100;
        return { ...sample, date, price: bar.close, invested_amount: invested, units: invested * (1 + rate / 100) / bar.close,
          cash_balance: 0, total_assets: invested + profit, profit, return_pct: rate,
          exit_estimate: { date, invested_amount: invested, estimated_exit_value: invested + profit, net_profit: profit,
            net_return_pct: rate, estimated_sell_fee: 0, estimated_slippage_cost: 0, gross_profit: profit } };
      });
      const positives = data.equity_curve.filter(point => point.exit_estimate.net_profit > 0);
      if (positives.length) data.account_history.exit_windows = [{ start_date: positives[0].date, end_date: positives.at(-1)!.date,
        last_profitable_date: positives.at(-1)!.date, closed_on: data.equity_curve.find(point => point.date > positives.at(-1)!.date)?.date ?? null,
        ongoing: false, days: positives.length, after_loss: true, entry: positives[0].exit_estimate,
        peak: positives[0].exit_estimate, last: positives.at(-1)!.exit_estimate }];
      await route.fulfill({ json: data });
    });
    page.on("pageerror", error => errors.push(error.message));
    page.on("console", message => { if (message.type() === "error") errors.push(message.text()); });
    await page.goto("/market-data/kline?symbol=1810.HK&interval=1d");
    await expect(page.getByTestId("kline-primary-chart").locator("canvas").first()).toBeVisible();
    const toolbar = page.getByRole("region", { name: "定投工作区", exact: true });
    await expect(toolbar.getByRole("combobox", { name: "定投算法", exact: true })).toHaveCount(1);
    await expect(toolbar.getByRole("combobox", { name: "盈利窗口算法", exact: true })).toHaveCount(0);
    await expect(toolbar.getByRole("button", { name: "显示定投买入点", exact: true })).toHaveAttribute("aria-pressed", "false");
    await selectHistoryStrategy(page, "alipay");
    await selectHistoryStrategy(page, "fixed");
    expect(calls).toHaveLength(0);
    await expect(page.getByTestId("kline-exit-overlay")).toHaveCount(0);
    const toggle = page.getByRole("button", { name: "显示盈利退出窗口", exact: true });
    await toggle.click();
    const overlay = page.getByTestId("kline-exit-overlay");
    await expect(overlay.locator(".kline-exit-time-band .is-profit")).toHaveCount(1);
    await expect(overlay.locator(".kline-exit-reference path")).not.toHaveAttribute("d", "");
    await expect(overlay.locator(".kline-exit-time-band .is-loss")).toHaveCount(2);
    const curve = overlay.getByTestId("kline-exit-return-curve");
    await expect(curve).toBeVisible();
    await expect(curve).toContainText("可视最高 5.00%");
    await expect(curve).toContainText("最低 -5.00%");
    await expect(curve.locator(".kline-exit-return-line").first()).not.toHaveAttribute("d", "");
    const initialCurvePath = await curve.locator(".kline-exit-return-line").first().getAttribute("d");
    const box = (await curve.boundingBox())!;
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
    await expect(curve.locator(".kline-exit-return-active circle")).toHaveCount(1);
    await expect(overlay.locator(".kline-exit-daily-value")).toContainText("5.00%");
    const hover = page.getByTestId("kline-hover-tooltip");
    await expect(hover).toHaveAttribute("data-hover-source", "dca-exit");
    await expect(hover).toContainText("常规定投 · 退出估算");
    await expect(hover).toContainText("净退出盈亏");
    await expect(hover).toContainText("可取回总额");
    await expect(hover).toContainText("5.00%");
    const tooltipBox = (await hover.boundingBox())!;
    const chartBox = (await page.getByTestId("kline-primary-chart").boundingBox())!;
    expect(tooltipBox.x).toBeGreaterThanOrEqual(Math.max(0, chartBox.x));
    expect(tooltipBox.y).toBeGreaterThanOrEqual(Math.max(0, chartBox.y));
    expect(tooltipBox.x + tooltipBox.width).toBeLessThanOrEqual(Math.min(width, chartBox.x + chartBox.width));
    expect(tooltipBox.y + tooltipBox.height).toBeLessThanOrEqual(Math.min(1000, chartBox.y + chartBox.height));
    // 浮窗不能盖住所指曲线点，包含窄屏两侧都放不下的情况。
    const pointer = { x: box.x + box.width / 2, y: box.y + box.height / 2 };
    expect(pointer.x < tooltipBox.x || pointer.x > tooltipBox.x + tooltipBox.width
      || pointer.y < tooltipBox.y || pointer.y > tooltipBox.y + tooltipBox.height).toBe(true);
    await expect(hover.locator(".kline-hover-tooltip-grid")).not.toContainText("开");
    await page.mouse.move(box.x + box.width / 2, box.y - 100);
    await expect(hover).toHaveAttribute("data-hover-source", "kline");
    await expect(hover.locator(".kline-hover-tooltip-grid")).toContainText("开");
    await expect(page.getByTestId("kline-dca-profit-pane")).toHaveCount(0);
    await expect(page.locator(".kline-dca-trade-marker")).toHaveCount(0);
    await overlay.getByRole("button", { name: /常规定投 盈利退出窗口/ }).click();
    const popup = page.getByTestId("kline-exit-popover");
    await expect(popup).toContainText("估算可取回总额");
    await expect(popup).toContainText("5.00%");
    await expect(popup).toContainText("窗口最高收益率（事后）");
    await page.screenshot({ path: test.info().outputPath(`exit-main-chart-${width}.png`), animations: "disabled" });
    await popup.getByRole("button", { name: "关闭", exact: true }).click();
    for (const strategy of ["alipay", "alipay_change", "danjuan", "fixed"]) {
      await selectHistoryStrategy(page, strategy);
      await expect(overlay).toHaveAttribute("data-strategy", strategy);
      await expect(overlay.locator(".kline-exit-time-band .is-profit")).toHaveCount(1);
      expect(calls.at(-1)?.strategy).toBe(strategy);
      await expect(page.getByTestId("kline-dca-profit-pane")).toHaveCount(0);
      await expect(toolbar.getByRole("button", { name: "显示定投买入点", exact: true })).toHaveAttribute("aria-pressed", "false");
    }
    const before = calls.at(-1)?.start_date;
    await page.getByRole("button", { name: "放大", exact: true }).click();
    await expect.poll(() => calls.at(-1)?.start_date).not.toBe(before);
    await expect(overlay.locator(".kline-exit-time-band .is-profit")).toHaveCount(1);
    await expect(curve.locator(".kline-exit-return-line").first()).not.toHaveAttribute("d", initialCurvePath!);
    await selectHistoryDcaChart(page, "fixed");
    const profit = page.getByTestId("kline-dca-profit-pane");
    await expect(profit).toBeVisible();
    await selectHistoryStrategy(page, "danjuan");
    await expect(profit).toHaveAttribute("data-strategy", "danjuan");
    await expect(overlay).toHaveAttribute("data-strategy", "danjuan");
    await expect(overlay.locator(".kline-exit-time-band .is-profit")).toHaveCount(1);
    await setHistoryDcaMarkers(page, false);
    await expect(profit).toHaveCount(0);
    await expect(overlay).toBeVisible();
    await selectHistoryDcaChart(page, "fixed");
    await expect(profit).toBeVisible();
    await profit.getByRole("button", { name: "关闭定投收益副图", exact: true }).click();
    await expect(profit).toHaveCount(0);
    await expect(overlay).toBeVisible();
    await openRollingPanel(page);
    await closeDcaPanel(page);
    await expect(overlay).toHaveCount(0);
    await expect(toggle).toHaveAttribute("aria-pressed", "false");
    await toggle.click();
    await expect(overlay.locator(".kline-exit-time-band .is-profit")).toHaveCount(1);
    await openMode(page, "历史定投");
    await page.locator(".dca-research-panel").getByRole("region", { name: "当前区间盈亏时间" }).getByRole("button", { name: "支付宝涨跌幅", exact: true }).click();
    await closeDcaPanel(page);
    await expect(overlay).toHaveAttribute("data-strategy", "alipay_change");
    await expect(overlay.locator(".kline-exit-time-band .is-profit")).toHaveCount(1);
    expect(rolling.runs).toHaveLength(0);
    await openMode(page, "历史定投");
    const panel = page.locator(".dca-research-panel");
    if (await panel.isVisible()) await closeDcaPanel(page);
    await expect(toolbar.getByRole("combobox", { name: "定投算法" })).toHaveCount(1);
    await toggle.click();
    await expect(overlay).toHaveCount(0);
    await expect(toggle).toHaveAttribute("aria-pressed", "false");
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    expect(errors).toEqual([]);
  });

  test(`反弹盈利退出窗口支持目标查询与逐日估值 ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 1000 });
    await registerWorkbenchMocks(page);
    await registerKlineDataMocks(page, { longHistory: true });
    const rates = [-5, -2, 1, 3, 6, 8, -1, -4, 2, 7, -3, -2, -2, -2, -2, -2, -2, -2, -2, -2];
    const rebound = (body: Record<string, unknown>) => {
      const data = dcaDetailsResponse(body, -2);
      data.equity_curve.forEach((point, index) => {
        const rate = rates[index], net = point.invested_amount * rate / 100;
        point.exit_estimate = { ...point.exit_estimate, net_profit: net, net_return_pct: rate,
          estimated_exit_value: point.invested_amount + net, gross_profit: net + 5, estimated_sell_fee: 5 };
      });
      const q = data.equity_curve.map(point => point.exit_estimate);
      data.result!.exit_analysis = { first_profitable_exit: q[2], first_rebound_exit: q[2], best_exit: q[5], latest_exit: q[19],
        profitable_window_count: 2, rebound_window_count: 2, profitable_exit_days: 50, longest_profitable_window_days: 40, ended_in_loss_after_profit: true };
      data.account_history.exit_windows = [[2, 5, 6], [8, 9, 10]].map(([start, peak, close]) => ({
        start_date: q[start].date, end_date: new Date(Date.parse(q[close].date) - 86400000).toISOString().slice(0, 10),
        last_profitable_date: q[peak].date, closed_on: q[close].date, ongoing: false, days: 20, after_loss: true,
        entry: q[start], peak: q[peak], last: q[peak],
      }));
      return data;
    };
    await page.route("**/api/market-data/dca-comparison", async route => {
      const body = route.request().postDataJSON(), data = dcaResponse(body, -2);
      data.strategies.forEach(row => { row.exit_analysis = rebound({ ...body, strategy: row.strategy }).result!.exit_analysis; });
      await route.fulfill({ json: data });
    });
    let dates: string[] = [];
    await page.route("**/api/market-data/dca-details", async route => {
      const data = rebound(route.request().postDataJSON());
      dates = data.equity_curve.map(point => point.date);
      await route.fulfill({ json: data });
    });
    const errors: string[] = [];
    page.on("pageerror", error => errors.push(error.message));
    page.on("console", message => { if (message.type() === "error") errors.push(message.text()); });
    await page.goto("/market-data/kline?symbol=1810.HK&interval=1d");
    await openSummaryOnCompactScreen(page);
    await page.getByRole("button", { name: "打开定投分析", exact: true }).click();
    const panel = page.locator(".dca-research-panel");
    const interval = panel.getByRole("region", { name: "当前区间盈亏时间", exact: true });
    await expect(interval.locator(".dca-time-cards .dca-exit-summary")).toHaveCount(0);
    await expect(interval.getByRole("button", { name: /查看.*盈利窗口与退出估算/ })).toHaveCount(0);
    await panel.getByRole("tab", { name: "资金与亏损", exact: true }).click();
    const exit = panel.getByRole("region", { name: "反弹盈利窗口与退出估算", exact: true });
    await expect(exit).toContainText("最近估值日退出估算已转亏");
    await expect(exit.locator("tbody tr.ant-table-row")).toHaveCount(2);
    await expect(exit).toContainText(`首次达到：${dates[4]}`);
    await exit.getByRole("spinbutton", { name: "退出目标净收益率", exact: true }).fill("9");
    await expect(exit).toContainText("截至观察期末未达到目标");
    await expect(exit.getByRole("button", { name: "查看首次达标日", exact: true })).toBeDisabled();
    await exit.getByRole("spinbutton", { name: "退出目标净收益率", exact: true }).fill("3");
    await expect(exit).toContainText(`首次达到：${dates[3]}`);
    await exit.getByRole("button", { name: "查看首次达标日", exact: true }).click();
    await expect(exit.getByLabel("所选日退出估算")).toContainText("3.00%");
    await exit.locator("tbody").getByRole("button", { name: dates[5], exact: true }).click();
    await expect(exit.getByLabel("所选日退出估算")).toContainText("8.00%");
    await expect(exit.getByLabel("所选日退出估算")).toContainText("估算可取回总额（含现金）");
    await exit.getByLabel("所选日退出估算").scrollIntoViewIfNeeded();
    await page.screenshot({ path: test.info().outputPath(`dca-rebound-exit-${width}.png`), animations: "disabled" });
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    expect(errors).toEqual([]);
  });

  test(`定投资金风险与三模式对照按需计算 ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 1000 });
    await registerWorkbenchMocks(page);
    await registerKlineDataMocks(page, { longHistory: true });
    const requests: Record<string, unknown>[] = [];
    await page.route("**/api/market-data/dca-mode-comparison", async route => {
      const body = route.request().postDataJSON(); requests.push(body);
      await route.fulfill({ json: { symbol: body.symbol, currency: "HKD", base_amount: 20000, base_quantity: 200,
        quantity_anchor_amount: 20000, effective_start_date: body.start_date,
        modes: ["amount", "ideal_amount", "quantity"].map(investment_mode => dcaResponse({ ...body, investment_mode })),
        execution_impacts: ["fixed", "alipay", "alipay_change", "danjuan"].map(strategy => ({ strategy,
          profit_difference: 100, return_pct_difference: .5, invested_amount_difference: 0, cash_balance_difference: -200, units_difference: 2, buy_count_difference: 1 })) } });
    });
    const errors: string[] = []; page.on("pageerror", e => errors.push(e.message));
    await page.goto("/market-data/kline?symbol=1810.HK&interval=1d");
    await openSummaryOnCompactScreen(page);
    await page.getByRole("button", { name: "打开定投分析" }).click();
    const panel = page.locator(".dca-research-panel");
    await panel.getByRole("tab", { name: "资金与亏损", exact: true }).click();
    const risk = panel.getByLabel("资金需求与亏损经历");
    await expect(risk).toContainText("首次亏损后回本");
    await expect(risk).toContainText("30 天 · 2025-10-01");
    await expect(risk).toContainText("最大本金浮亏");
    expect(requests).toHaveLength(0);
    await panel.getByRole("tab", { name: "三模式对照", exact: true }).click();
    expect(requests).toHaveLength(0);
    await panel.getByRole("button", { name: "计算三模式对照" }).click();
    const comparison = panel.getByLabel("三模式同屏对照");
    await expect(comparison).toContainText("理想金额 · 小数份额");
    await expect(comparison.locator("tbody tr.ant-table-row")).toHaveCount(16);
    await expect(comparison).toContainText("执行条件影响");
    expect(requests).toHaveLength(1);
    await page.screenshot({ path: test.info().outputPath(`account-modes-${width}.png`), animations: "disabled" });
    await researchView(panel, "参数设置").click();
    await panel.getByLabel("基准金额方式", { exact: true }).selectOption("custom");
    await panel.getByLabel("每期基准金额", { exact: true }).fill("700");
    await panel.getByRole("button", { name: "应用并重新计算" }).click();
    await panel.getByRole("tab", { name: "三模式对照", exact: true }).click();
    await expect(comparison.locator("tbody tr.ant-table-row")).toHaveCount(0);
    expect(requests).toHaveLength(1);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    expect(errors).toEqual([]);
  });
}

test("定投投入菜单隔离模拟与胜率参数并清除旧结果", async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 1000 });
  await registerWorkbenchMocks(page);
  await registerKlineDataMocks(page, { longHistory: true });
  const scenario = await registerScenarioMocks(page);
  const rolling = await registerRollingMocks(page);
  await page.goto("/market-data/kline?symbol=1810.HK&interval=1d");
  const toolbar = page.getByRole("region", { name: "定投工作区", exact: true });
  const select = toolbar.getByLabel("定投投入模式", { exact: true });
  const panel = page.locator(".dca-research-panel");
  await openMode(page, "持仓模拟");
  await select.selectOption("ideal_amount");
  await panel.getByLabel("当前持仓总成本（含已付买入费用）", { exact: true }).fill("120000");
  await panel.getByLabel("当前持股数量", { exact: true }).fill("1000");
  await panel.getByRole("button", { name: "开始情景模拟", exact: true }).click();
  await expect(researchView(panel, "查看数据")).toHaveAttribute("aria-selected", "true");
  expect(scenario.requests.at(-1)?.parameters.investment_mode).toBe("ideal_amount");
  await select.selectOption("quantity");
  await expect(panel.getByRole("button", { name: "开始情景模拟", exact: true })).toBeEnabled();
  await expect(page.getByTestId("kline-primary-chart")).toHaveAttribute("data-source", "history");
  await openMode(page, "定投胜率");
  await expect(select).toHaveValue("amount");
  await select.selectOption("ideal_amount");
  await expect.poll(() => rolling.contexts.at(-1)?.investment_mode).toBe("ideal_amount");
  expect(rolling.runs).toHaveLength(0);
  await panel.getByRole("button", { name: "开始计算定投胜率", exact: true }).click();
  await expect.poll(() => rolling.runs.at(-1)?.investment_mode).toBe("ideal_amount");
  await openMode(page, "历史定投");
  await expect(select).toHaveValue("amount");
  await openMode(page, "持仓模拟");
  await expect(select).toHaveValue("quantity");
});

for (const width of [1600, 390]) {
  test(`K线工具栏直接切换三种定投投入模式 ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 1000 });
    await registerWorkbenchMocks(page);
    await registerKlineDataMocks(page, { longHistory: true });
    const requests: Record<string, unknown>[] = [];
    await page.route("**/api/market-data/dca-comparison", async route => {
      const body = route.request().postDataJSON(); requests.push(body);
      await route.fulfill({ json: dcaResponse(body) });
    });
    await page.goto("/market-data/kline?symbol=1810.HK&interval=1d");
    const select = page.getByLabel("定投投入模式", { exact: true });
    await expect(select.locator("option")).toHaveText(["定额金额 · 自动补资", "理想金额 · 小数份额", "定额股数"]);
    await expect(select.locator(".." )).toContainText("定额金额");
    await expect(select).toHaveValue("amount");
    await expect(page.locator(".dca-research-panel")).toBeHidden();
    await selectHistoryDcaChart(page, "fixed");
    for (const mode of ["ideal_amount", "quantity", "amount"]) {
      await select.selectOption(mode);
      await expect.poll(() => requests.at(-1)?.investment_mode).toBe(mode);
      await expect(page.locator(".dca-research-panel")).toBeHidden();
    }
    await select.selectOption("ideal_amount");
    await openSummaryOnCompactScreen(page);
    const summary = page.getByRole("region", { name: "定投收益对比", exact: true });
    await expect(summary).toContainText("理想金额 · 小数份额");
    await summary.getByRole("button", { name: "定投设置", exact: true }).click();
    const panel = page.locator(".dca-research-panel");
    await expect(panel.getByLabel("定投方式", { exact: true })).toHaveValue("ideal_amount");
    await expect(panel.getByLabel("理想成交规则")).toContainText("允许小数份额");
    await expect(panel.getByLabel("费用模板", { exact: true })).toHaveCount(0);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
  });

  test(`双模式定投默认金额自动补资并可切换股数 ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 1000 });
    await registerWorkbenchMocks(page);
    await registerKlineDataMocks(page, { longHistory: true });
    const requests: Record<string, unknown>[] = [];
    await page.route("**/api/market-data/dca-comparison", async route => {
      const body = route.request().postDataJSON(); requests.push(body);
      const response = dcaResponse(body);
      if (body.investment_mode === "amount") Object.assign(response.strategies.find(r => r.strategy === "alipay")!, { base_contributions: 380000, supplemental_contributions: 20000 });
      await route.fulfill({ json: response });
    });
    await page.goto("/market-data/kline?symbol=1810.HK&interval=1d");
    await openSummaryOnCompactScreen(page);
    const summary = page.getByRole("region", { name: "定投收益对比", exact: true });
    await expect(summary).toContainText("定额金额 · 自动补资");
    await expect(summary).toContainText("额外补资 20,000.00");
    expect(requests[0]).toMatchObject({ investment_mode: "amount", base_amount: null });
    await summary.getByRole("button", { name: "定投设置", exact: true }).click();
    const panel = page.locator(".dca-research-panel");
    await expect(panel.getByLabel("定投方式", { exact: true })).toHaveValue("amount");
    await panel.getByLabel("基准金额方式", { exact: true }).selectOption("custom");
    await panel.getByLabel("每期基准金额", { exact: true }).fill("0");
    await expect(panel.getByRole("button", { name: "应用并重新计算" })).toBeDisabled();
    await panel.getByLabel("定投方式", { exact: true }).selectOption("quantity");
    await expect(panel.getByRole("button", { name: "应用并重新计算" })).toBeEnabled();
    await panel.getByLabel("定投方式", { exact: true }).selectOption("amount");
    await panel.getByLabel("基准金额方式", { exact: true }).selectOption("custom");
    await panel.getByLabel("每期基准金额", { exact: true }).fill("600");
    await panel.getByRole("button", { name: "应用并重新计算" }).click();
    await expect.poll(() => requests.at(-1)).toMatchObject({ investment_mode: "amount", base_amount: 600 });
    await expect(panel.getByLabel("自动补资汇总")).toContainText("累计额外补资");
    await panel.getByRole("tab", { name: "执行记录", exact: true }).click();
    await expect(panel.getByRole("columnheader", { name: "额外补资", exact: true })).toBeVisible();
    await panel.locator(".ant-table-row-expand-icon").first().click();
    await expect(panel.getByLabel("本次买入金额说明")).toContainText("本次买入金额与自动补资");
    await researchView(panel, "参数设置").click();
    await panel.getByLabel("定投方式", { exact: true }).selectOption("quantity");
    await panel.getByLabel("基准数量方式", { exact: true }).selectOption("custom");
    await panel.getByLabel("每期基准股数（股／份）").fill("800");
    await panel.getByRole("button", { name: "应用并重新计算" }).click();
    await expect.poll(() => requests.at(-1)).toMatchObject({ investment_mode: "quantity", base_quantity: 800 });
    await expect(panel.getByLabel("自动补资汇总")).toHaveCount(0);
    await researchView(panel, "参数设置").click();
    await panel.getByLabel("定投方式", { exact: true }).selectOption("amount");
    await expect(panel.getByLabel("每期基准金额", { exact: true })).toHaveValue("600");
    await panel.getByRole("button", { name: "应用并重新计算" }).click();
    await expect.poll(() => requests.at(-1)?.investment_mode).toBe("amount");
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
  });
}
for (const width of [1200, 1600, 390]) {
  test(`研究数据高低点常显且不遮挡 ${width}px`, async ({ page }, testInfo) => {
    await page.setViewportSize({ width, height: 840 });
    await registerWorkbenchMocks(page);
    await registerKlineDataMocks(page, { longHistory: true });
    await page.route("**/api/market-data/dca-comparison", async route => {
      const body = route.request().postDataJSON();
      const data = dcaResponse(body);
      const high = { date: "2026-01-05", return_pct: 20, profit: 2000, invested_amount: 10000 };
      const low = { date: "2026-01-06", return_pct: -5, profit: -1000, invested_amount: 20000 };
      await route.fulfill({ json: { ...data, strategies: data.strategies.map(row => ({ ...row,
        performance_summary: { highest_return: high, lowest_return: low, highest_profit: high, lowest_profit: low, max_drawdown: null },
      })) } });
    });
    await page.goto("/market-data/kline?symbol=510300.SS&benchmark_symbol=510300.SS&interval=1d&signal_key=ema_cross_20_100");
    await openSummaryOnCompactScreen(page);
    const comparison = page.getByRole("region", { name: "定投收益对比", exact: true });
    await expect(comparison.getByLabel("区间收益率极值")).toHaveCount(4);
    await expect(comparison.locator("details")).toHaveCount(0);
    if (width > 1180) {
      await page.getByRole("tablist", { name: "研究面板", exact: true }).getByRole("tab", { name: "研究数据", exact: true }).dblclick();
      const extrema = comparison.getByLabel("区间收益率极值");
      await expect(extrema.first()).toBeVisible();
      await expect(extrema.first()).toContainText("20.00%");
      await expect(extrema.first()).toContainText("2026-01-05");
      for (const item of await extrema.all()) {
        await expect(item).toContainText("当时本金");
        await expect(item).toContainText("当时盈亏 2,000.00");
      }
      await expect(comparison.getByRole("button", { name: /展开|收起/ })).toHaveCount(0);
      // Exercise title wrapping: every subsequent metric must remain on the same row.
      await comparison.locator(".kline-dca-summary > div > dt").first().evaluate(el => el.append(document.createTextNode("较长的算法名称说明用于验证指标对齐")));
      for (const selector of [".kline-dca-endpoint", ".kline-dca-extrema-note", ".kline-dca-time-summary", ".kline-dca-chart-select"]) {
        const metricBoxes = await Promise.all((await comparison.locator(selector).all()).map(metric => metric.boundingBox()));
        for (const box of metricBoxes) expect(Math.abs(box!.y - metricBoxes[0]!.y)).toBeLessThan(2);
      }
      await comparison.locator(".kline-dca-summary > div > dt").first().evaluate(el => el.lastChild!.remove());
      const boxes = await Promise.all((await comparison.locator(".kline-dca-summary > div").all()).map(card => card.boundingBox()));
      for (const box of boxes) expect(Math.abs(box!.y - boxes[0]!.y)).toBeLessThan(2);
    }
    const range = comparison.getByLabel("定投研究区间");
    await expect(range).toContainText("定投区间：");
    const rangeBox = (await range.boundingBox())!;
    expect(rangeBox.y + rangeBox.height).toBeLessThanOrEqual((await comparison.locator(".kline-dca-summary").boundingBox())!.y);
    await range.getByRole("button", { name: "固定回测区间", exact: true }).click();
    await expect(range.getByRole("button", { name: "跟随可视区间", exact: true })).toHaveAttribute("aria-pressed", "true");
    await range.getByRole("button", { name: "跟随可视区间", exact: true }).click();
    const table = page.locator(".kline-side-bottom-drawer");
    const box = (await comparison.boundingBox())!;
    expect((await table.boundingBox())!.y).toBeGreaterThanOrEqual(box.y + box.height);
    await table.scrollIntoViewIfNeeded();
    await expect(table).toBeVisible();
    await comparison.scrollIntoViewIfNeeded();
    await page.screenshot({ path: testInfo.outputPath(`research-layout-${width}.png`) });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  });
}
