import { expect, test, type Response } from "@playwright/test";
import { registerWorkbenchMocks } from "./workbench-fixtures";

for (const [label, query] of [
  ["默认入口", ""],
  ["查询参数入口", "?symbol=SPY&interval=1d&strategy_kind=dca&template_id=8"],
]) {
  test(`回测${label}在应用脚本尚未加载时已有完整表单`, async ({ browser, baseURL }) => {
    const context = await browser.newContext({ baseURL });
    try {
      const page = await context.newPage();
      // 保留 Next 的内联流式揭示脚本；阻止应用 bundle，确认正文不依赖水合。
      await page.route("**/_next/static/**/*.js", route => route.abort());
      const apiReads: string[] = [];
      page.on("request", request => { if (new URL(request.url()).pathname.startsWith("/api/")) apiReads.push(request.url()); });
      const response = await page.goto(`/backtests${query}`);
      expect(response?.status()).toBe(200);
      await expect(page.getByRole("region", { name: "回测实验正文", exact: true })).toBeVisible();
      await expect(page.getByRole("heading", { name: "配置实验", exact: true })).toBeVisible();
      await expect(page.getByLabel("数据周期")).toBeVisible();
      await expect(page.getByRole("button", { name: "开始回测" })).toBeVisible();
      await expect(page.getByText("检测到由其他页面带入的参数", { exact: true })).toHaveCount(0);
      expect(apiReads).toEqual([]);
    } finally {
      await context.close();
    }
  });
}

test("回测静态正文不混入任何请求的查询预设", async ({ browser, baseURL }) => {
  const context = await browser.newContext({ baseURL });
  try {
    const page = await context.newPage();
    await page.route("**/_next/static/**/*.js", route => route.abort());
    for (const symbol of ["SPY", "QQQ", ""]) {
      await page.goto(`/backtests${symbol ? `?symbol=${symbol}&interval=1d` : ""}`);
      await expect(page.getByRole("region", { name: "回测实验正文", exact: true })).toBeVisible();
      await expect(page.getByText("检测到由其他页面带入的参数", { exact: true })).toHaveCount(0);
    }
  } finally {
    await context.close();
  }
});

test("回测服务端正文水合后保留查询预设和可用交互", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", error => errors.push(error.message));
  page.on("console", message => { if (message.type() === "error") errors.push(message.text()); });
  await registerWorkbenchMocks(page);
  await page.goto("/backtests?symbol=SPY&interval=1d&strategy_kind=dca&template_id=8");
  await expect(page.getByRole("region", { name: "运行记录", exact: true })).toBeVisible();
  await expect(page.getByPlaceholder(/搜索 1d 可回测合约/)).toHaveValue("SPY");
  await page.getByRole("tab", { name: "批量回测" }).click();
  await expect(page.getByRole("heading", { name: "批量回测", exact: true })).toBeVisible();
  await page.getByRole("tab", { name: "单标的回测" }).click();
  await expect(page.getByPlaceholder(/搜索 1d 可回测合约/)).toHaveValue("SPY");
  expect(errors).toEqual([]);
});

test("回测缓存就绪后的 history 预设保留重复参数规则与模板提交值", async ({ page }) => {
  await registerWorkbenchMocks(page);
  const loaded = new Set<string>();
  const required = ["/api/templates", "/api/strategies/capabilities", "/api/backtests/summary"];
  const onResponse = async (response: Response) => {
    const pathname = new URL(response.url()).pathname;
    if (required.includes(pathname) && response.ok()) {
      if (await response.finished() === null) loaded.add(pathname);
    }
  };
  page.on("response", onResponse);
  await page.route("**/api/backtests", route => route.request().method() === "POST"
    ? route.fulfill({ json: { job_id: 31 } }) : route.fallback());
  await page.goto("/backtests");
  await expect.poll(() => required.every(path => loaded.has(path))).toBeTruthy();
  page.off("response", onResponse);
  await expect(page.getByRole("region", { name: "运行记录", exact: true })).toBeVisible();
  await page.evaluate(() => history.pushState(null, "", "/backtests?symbol=%20spy%20&symbol=QQQ&interval=1d&strategy_kind=dca&template_id=8"));
  await expect(page.getByText("检测到由其他页面带入的参数", { exact: true })).toBeVisible();
  await expect(page.getByPlaceholder(/搜索 1d 可回测合约/)).toHaveValue("SPY");
  const submitted = page.waitForRequest(request => request.method() === "POST" && new URL(request.url()).pathname === "/api/backtests");
  await page.getByRole("button", { name: "开始回测" }).click();
  expect((await submitted).postDataJSON()).toMatchObject({
    symbol: "SPY", interval: "1d", strategy_kind: "dca", template_id: 8,
    commission_bps: 1, slippage_bps: 0.5,
    parameter_space: { investment_amount: [5000, 10000], frequency: ["weekly"], day_rule: ["first_trading_day"], max_position_ratio: [0.9] },
  });
});
