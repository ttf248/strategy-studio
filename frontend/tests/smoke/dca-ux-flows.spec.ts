import { expect, test, type Page } from "@playwright/test";
import { DEFAULT_DCA_PARAMETERS } from "../../src/lib/dca-config-rules";
import { poolHistoryDetail } from "./dca-pool-detail-fixture";
import { registerRollingMocks, rollingFixture } from "./dca-rolling-fixtures";
import { registerWorkbenchMocks } from "./workbench-fixtures";

const parameters = { ...DEFAULT_DCA_PARAMETERS, base_amount: 1500, frequency: "monthly" as const, month_day: 15,
  start_date: "2024-03-01", end_date: "2026-01-24", risk_free_rate_pct: 2.5, opening_cost: 9000, opening_units: 120,
  take_profit_mode: "target_return" as const, take_profit_sell_ratio_pct: 40, reinvest_dividends: true };
const historyJob = { id: "ux-history", pool_key: "tech", pool_name: "科技股票池", mode: "history", status: "succeeded",
  parameters, created_at: 1793145600, updated_at: 1793145600, total: 25, completed: 25, counts: { succeeded: 25 }, progress_pct: 100 };
const rollingJob = { ...historyJob, id: "ux-rolling", mode: "rolling", parameters: { ...parameters, start_step: "weekly" } };
const rows = Array.from({ length: 25 }, (_, index) => ({
  symbol: index === 0 ? "1810.HK" : `U${String(index).padStart(2, "0")}`, name: index === 0 ? "小米集团" : `测试标的 ${index}`,
  currency: "HKD", status: "succeeded", reason: null, progress: 100, data_start_date: "2024-03-01",
  data_end_date: "2026-01-24", return_pct: 25 - index, max_drawdown: index + 1, win_rate_pct: 90 - index,
  drawdown_p90: index + 2, recovery_p50_days: index + 40, median_return_pct: 15 - index / 2, sample_count: 50,
  invested_amount: 20000, profit: 5000, fingerprint: null, model_version: null,
}));
const pools = [{ key: "tech", label: "科技股票池" }, { key: "global_indices", label: "全球指数合集" }];

async function poolMocks(page: Page) {
  const requests = { resultPages: [] as number[], reads: [] as string[], details: [] as string[], writes: [] as Record<string, unknown>[] };
  await registerWorkbenchMocks(page);
  await page.addInitScript(() => {
    localStorage.setItem("dca-pools:history", "ux-history");
    localStorage.setItem("dca-pools:rolling", "ux-rolling");
  });
  await page.route("**/api/symbol-pools", route => route.fulfill({ json: { items: pools } }));
  await page.route("**/api/symbol-pools/tech", route => route.fulfill({ json: { ...pools[0],
    members: rows.slice(0, 5).map(row => ({ symbol: row.symbol, name: row.name, exchange: "HKG" })) } }));
  await page.route("**/api/dca-pools/jobs**", async route => {
    const url = new URL(route.request().url());
    const rolling = url.pathname.includes("ux-rolling") || url.searchParams.get("mode") === "rolling";
    const job = rolling ? rollingJob : historyJob;
    if (route.request().method() === "POST") {
      const body = route.request().postDataJSON();
      requests.writes.push(body);
      await route.fulfill({ json: body.mode === "rolling" ? rollingJob : historyJob });
    } else if (url.pathname.endsWith("/results")) {
      const size = Number(url.searchParams.get("page_size") ?? "20");
      if (size === 100) requests.resultPages.push(size);
      const query = url.searchParams.get("query");
      const filtered = query ? rows.filter(row => row.symbol === query) : rows;
      await route.fulfill({ json: { total: filtered.length, items: filtered.slice(0, size), currencies: ["HKD"], counts: { succeeded: 25 } } });
    } else if (url.pathname.includes("/items/")) {
      requests.details.push(url.searchParams.get("strategy") ?? "");
      const symbol = decodeURIComponent(url.pathname.split("/").at(-1)!);
      const detail = poolHistoryDetail();
      await route.fulfill({ json: rolling ? rollingFixture(parameters, symbol) : { ...detail, symbol, currency: "HKD", parameters } });
    } else if (url.pathname.endsWith("/jobs")) {
      requests.reads.push(job.mode);
      await route.fulfill({ json: { items: [job] } });
    } else {
      await route.fulfill({ json: job });
    }
  });
  return requests;
}

test("股票池洞察、全量导出、微调和抽屉内策略与标的快切", async ({ page }) => {
  const requests = await poolMocks(page);
  await page.goto("/dca-pools");
  const insights = page.getByRole("region", { name: "全池洞察" });
  await expect(insights).toContainText("基于当前页统计");
  const downloadPromise = page.waitForEvent("download");
  await page.getByRole("button", { name: /导出全部 CSV.*25/ }).click();
  const download = await downloadPromise;
  const stream = await download.createReadStream();
  const chunks: Buffer[] = [];
  for await (const chunk of stream) chunks.push(Buffer.from(chunk));
  expect(Buffer.concat(chunks).toString("utf8").trim().split(/\r?\n/)).toHaveLength(26);
  expect(requests.resultPages).toEqual([100]);

  await insights.getByText("可视化排行与风险散点").click();
  await expect(insights.locator("canvas").first()).toBeVisible();
  // 领跑标的默认展示名称，代码放在悬停提示里。
  const leader = insights.getByRole("button", { name: /小米集团/ }).first();
  await expect(leader).toHaveAttribute("title", /1810\.HK/);
  await leader.click();
  const detail = page.getByRole("dialog");
  await expect(detail).toContainText("小米集团");
  await detail.getByText("支付宝均线", { exact: true }).first().click();
  await expect.poll(() => requests.details.at(-1)).toBe("alipay");
  await page.keyboard.press("]");
  await expect(detail).toContainText("测试标的 1");
  await page.keyboard.press("[");
  await expect(detail).toContainText("小米集团");
  await detail.getByRole("button", { name: "Close" }).click();

  await page.getByRole("button", { name: "基于此任务微调" }).click();
  const form = page.getByRole("dialog", { name: "新任务设置" });
  await expect(form.getByLabel("每期基准金额", { exact: true })).toHaveValue("1500");
  await expect(form.getByLabel("每月买入日", { exact: true })).toHaveValue("15");
  await expect(form.getByLabel("止盈卖出比例（%）")).toHaveValue("40");
  await expect(form.getByLabel("无风险利率 Rf（%）")).toHaveCount(0);
  await form.getByText("专业与模拟参数", { exact: true }).click();
  await expect(form.getByLabel("无风险利率 Rf（%）")).toHaveValue(/^2\.50?$/);
  await form.getByRole("button", { name: "取消修改" }).click();
  await page.getByRole("button", { name: "用此参数跑滚动回测" }).click();
  await expect(form.getByLabel("每期基准金额", { exact: true })).toHaveValue("1500");
  await expect(form.getByText(/每周快速/)).toBeVisible();
  await form.getByRole("button", { name: "开始计算" }).click();
  await expect.poll(() => requests.writes.at(-1)).toMatchObject({ mode: "rolling", base_amount: 1500, take_profit_sell_ratio_pct: 40 });
  await page.getByRole("button", { name: "查看 1810.HK 收益明细" }).click();
  const rollingDetail = page.getByRole("dialog");
  await rollingDetail.getByRole("button", { name: "3月", exact: true }).click();
  await expect(rollingDetail.getByLabel(/3个月核心历史统计/)).toBeVisible();
});

test("股票池参数无损还原至 K 线，保留本地记忆并消费凭证", async ({ page }) => {
  await poolMocks(page);
  await page.addInitScript(() => localStorage.setItem("strategy-studio:dca:last-parameters:v1",
    JSON.stringify({ base_amount: 800, risk_free_rate_pct: 1 })));
  const studies: Record<string, unknown>[] = [];
  await page.route("**/api/market-data/dca-comparison", route => {
    const body = route.request().postDataJSON();
    studies.push(body);
    const data = poolHistoryDetail();
    return route.fulfill({ json: { ...data, parameters: body, strategies: [data.result], curves: [], valuation_date: body.end_date } });
  });
  await page.route("**/api/market-data/dca-details", route => route.fulfill({ json: {
    ...poolHistoryDetail(), parameters: route.request().postDataJSON(),
  } }));
  await page.goto("/dca-pools");
  const link = page.getByRole("link", { name: /小米集团.*1810\.HK/ });
  await link.click();
  await expect(page).toHaveURL(/\/market-data\/kline\?/);
  const panel = page.locator("#dca-research-panel");
  await expect(panel).toContainText("已还原「科技股票池 · 历史定投」的参数与区间");
  await expect.poll(() => studies.at(-1)).toMatchObject(parameters);
  await expect(panel.getByRole("button", { name: "跟随可视区间" })).toHaveAttribute("aria-pressed", "true");
  expect(new URL(page.url()).searchParams.has("dca_handoff")).toBe(false);
  await panel.getByRole("button", { name: "恢复本地记忆" }).click();
  await expect(panel.getByRole("button", { name: "恢复本地记忆" })).toHaveCount(0);
  await expect(panel.locator(".dca-compact-summary")).toContainText("800");
});

test("滚动回测四子页与参数直达", async ({ page }) => {
  await registerWorkbenchMocks(page);
  await registerRollingMocks(page, { cached: true });
  await page.goto("/market-data/kline?symbol=1810.HK&interval=1d&dca_mode=rolling");
  const panel = page.locator("#dca-research-panel");
  for (const [label, content] of [["核心结论", "历史上多久能回本"], ["收益与回本", "历史回本耗时分布"],
    ["风险与超额", "超额收益与路径风险"], ["极值与重放", "不可评估样本"]]) {
    await panel.getByRole("tab", { name: label, exact: true }).click();
    await expect(panel.getByText(content, { exact: false }).first()).toBeVisible();
  }
  await panel.getByRole("tab", { name: "参数设置", exact: true }).click();
  await expect(panel.getByRole("form", { name: "定投参数设置" })).toBeVisible();
});

test("单独访问组合定投可导入等权组合并提交完整买入日", async ({ page }) => {
  await poolMocks(page);
  const requests: Record<string, unknown>[] = [];
  await page.route("**/api/dca-pools/portfolio-backtest", route => {
    requests.push(route.request().postDataJSON());
    return route.fulfill({ status: 422, json: { detail: "模拟行情不足" } });
  });
  await page.goto("/dca-pools");
  await page.getByRole("tab", { name: "组合定投" }).click();
  const portfolio = page.getByLabel("多标的组合定投回测");
  await expect(portfolio.locator(".dca-portfolio-config")).toHaveCSS("display", "flex");
  await portfolio.getByRole("button", { name: "从股票池导入" }).click();
  await page.getByLabel("导入股票池").click();
  await page.getByText("科技股票池", { exact: true }).last().click();
  await page.getByRole("button", { name: "导入前 5 只等权" }).click();
  await expect(portfolio.locator(".dca-portfolio-asset-row")).toHaveCount(5);
  await portfolio.getByRole("button", { name: "一键等权" }).click();
  await expect(portfolio.locator(".dca-portfolio-weight-bar > span")).toHaveCount(5);

  const cases = [
    { label: "按天", frequency: "weekly", weekdays: [1, 2, 3, 4, 5] },
    { label: "每周一次", button: "周二", frequency: "weekly", weekdays: [2] },
    { label: "每周多次", button: "周一", frequency: "weekly", weekdays: [1, 3, 5] },
    { label: "每月一次", button: "15 日", frequency: "monthly", month_day: 15 },
  ];
  for (const { label, button, ...expected } of cases) {
    await portfolio.getByText(label, { exact: true }).click();
    if (button) await portfolio.getByRole("button", { name: button, exact: true }).click();
    await portfolio.getByRole("button", { name: "运行组合历史定投回测" }).click();
    await expect.poll(() => requests.at(-1)).toMatchObject(expected);
    await expect(portfolio.getByRole("alert").filter({ hasText: "模拟行情不足" })).toBeVisible();
  }
});

for (const theme of ["cool-blue", "classic-warm"]) {
  test(`定投配置与组合在 ${theme} 的四个视口保持可操作`, async ({ page }) => {
    await poolMocks(page);
    await page.addInitScript(themeId => localStorage.setItem("strategy-studio.theme.v1", themeId), theme);
    await page.goto("/dca-pools");
    await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
    for (const [width, height] of [[1920, 1080], [1280, 800], [768, 1024], [390, 844]]) {
      await page.setViewportSize({ width, height });
      await page.getByRole("tab", { name: "历史定投", exact: true }).click();
      await expect(page.getByRole("region", { name: "全池洞察" })).toBeVisible();
      await page.getByRole("button", { name: "新建计算" }).click();
      const drawer = page.getByRole("dialog", { name: "新任务设置" });
      await expect(drawer).toBeInViewport({ ratio: 1 });
      await expect(drawer.getByRole("button", { name: "开始计算" })).toBeEnabled();
      await drawer.getByRole("button", { name: "取消修改" }).click();
      await page.getByRole("tab", { name: "组合定投" }).click();
      const config = page.locator(".dca-portfolio-config");
      await expect(config).toBeVisible();
      expect(await config.evaluate(node => node.scrollWidth <= node.clientWidth + 1)).toBe(true);
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    }
  });
}

