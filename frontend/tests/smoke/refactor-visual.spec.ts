import { expect, test } from "@playwright/test";
import { registerWorkbenchMocks } from "./workbench-fixtures";

// 基线来自重构前的应用构建；固定数据、日期、语言和视口，不连接业务后端。
test.use({ locale: "zh-CN", timezoneId: "Asia/Shanghai", deviceScaleFactor: 1, colorScheme: "light" });

for (const theme of ["cool-blue", "classic-warm"]) {
  for (const width of [390, 768, 1024, 1920]) {
    test(`重构视觉契约 ${theme} ${width}px`, async ({ page }) => {
      test.setTimeout(90_000);
      await page.setViewportSize({ width, height: 1000 });
      await page.clock.setFixedTime(new Date("2026-10-30T04:00:00Z"));
      await page.addInitScript(id => localStorage.setItem("strategy-studio.theme.v1", id), theme);
      await page.route("**/api/**", route => route.fulfill({ status: 503, json: { detail: "未模拟的接口" } }));
      await registerWorkbenchMocks(page);
      await page.route("**/api/market-data/kline-context?**", route => route.fulfill({ json: {
        chart_summary: {
          symbol: "SPY", instrument_name: "SPDR S&P 500 ETF", exchange: "US", default_interval: "1d",
          latest_bar_time: "2026-02-01 00:00:00", latest_ingested_at: "2026-06-12 01:00:00+08:00",
          intervals: [{ interval: "1d", bar_count: 6, start_time: "2026-01-01 00:00:00", end_time: "2026-02-01 00:00:00",
            last_ingested_at: "2026-06-12 01:00:00+08:00", provider_key: "yahoo", provider_name: "Yahoo Finance", adjustment_kind: "raw", series_id: 1 }],
        },
      } }));
      await page.route("**/api/market-data/research-catalog", route => route.fulfill({ json: { indicators: [], signals: [] } }));
      await page.route("**/api/market-data/dca-comparison", route => route.fulfill({ json: {
        symbol: "SPY", start_date: "2026-01-01", end_date: "2026-02-01", strategies: [],
        parameters: route.request().postDataJSON(), currency: "USD", valuation_date: "2026-02-01",
      } }));
      const errors: string[] = [];
      page.on("pageerror", error => errors.push(error.message));
      for (const [name, path, ready] of [
        ["backtests", "/backtests", ".backtest-lab-layout"],
        ["report", "/reports/7", "#report-equity canvas"],
        ["kline", "/market-data/kline?symbol=SPY&interval=1d", ".kline-trading-chart canvas"],
      ]) {
        await page.goto(path);
        await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
        // 回测正文的 region 是稳定的公共可访问接口。
        if (name === "backtests") await expect(page.getByRole("region", { name: "运行记录", exact: true })).toBeVisible();
        else await expect(page.locator(ready).first()).toBeVisible();
        if (name === "report") {
          await page.getByRole("button", { name: "加载 K 线图", exact: true }).click();
          await expect(page.getByTestId("report-kline-section").locator("canvas:visible").first()).toBeVisible();
        }
        await page.evaluate(() => document.fonts.ready);
        await expect(page.locator(".ant-skeleton:visible")).toHaveCount(0);
        if (name === "kline" && width > 1180) await expect(page.locator(".kline-dca-body")).toHaveAttribute("aria-busy", "false");
        await page.mouse.move(0, 0);
        await page.evaluate(() => window.scrollTo(0, 0));
        await expect(page).toHaveScreenshot(`${name}-${theme}-${width}.png`, { animations: "disabled", caret: "hide", maxDiffPixels: 0 });
        await expect(page.getByText("页面加载失败", { exact: true })).toHaveCount(0);
        if (name === "kline") await expect(page.locator(ready).first()).toBeVisible();
      }
      expect(errors).toEqual([]);
    });
  }
}
