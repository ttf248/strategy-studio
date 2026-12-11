import { expect, test } from "@playwright/test";
import { registerWorkbenchMocks } from "./workbench-fixtures";

for (const width of [390, 768, 1024, 1600]) {
  test(`报告详情在 ${width}px 保留可用主栏、净值图及响应式侧栏`, async ({ page }) => {
    await page.setViewportSize({ width, height: 1000 });
    await registerWorkbenchMocks(page);
    await page.goto("/reports/7");
    await expect(page.getByRole("region", { name: "报告详情正文" })).toBeVisible();
    const chart = page.locator("#report-equity canvas").first();
    await expect(chart).toBeVisible();
    const layout = await page.locator(".rd-layout").evaluate(element => {
      const main = element.querySelector(".rd-layout-main")!;
      const rail = element.querySelector(".rd-layout-rail")!;
      const rect = element.getBoundingClientRect();
      const mainRect = main.getBoundingClientRect();
      const railRect = rail.getBoundingClientRect();
      return {
        width: rect.width, mainWidth: mainRect.width,
        mainBottom: mainRect.bottom, railTop: railRect.top,
        columns: getComputedStyle(element).gridTemplateColumns.split(" ").length,
        railPosition: getComputedStyle(rail).position,
      };
    });
    const heroColumns = await page.locator(".page-hero--report-detail").evaluate(element => getComputedStyle(element).gridTemplateColumns.split(" ").length);
    if (width <= 1024) {
      expect(heroColumns).toBe(1);
      expect(layout.columns).toBe(1);
      expect(layout.mainWidth).toBeCloseTo(layout.width, 0);
      expect(layout.railTop).toBeGreaterThanOrEqual(layout.mainBottom);
      expect(layout.railPosition).toBe("static");
    } else {
      expect(heroColumns).toBe(2);
      expect(layout.columns).toBe(2);
      expect(layout.mainWidth).toBeGreaterThan(layout.width / 2);
      expect(layout.railPosition).toBe("sticky");
    }
    expect((await chart.boundingBox())!.width).toBeGreaterThan(200);
  });
}
