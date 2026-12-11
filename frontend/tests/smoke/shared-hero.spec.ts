import { expect, test, type Page } from "@playwright/test";
import { mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { registerWorkbenchMocks } from "./workbench-fixtures";

const targets = [
  { path: "/", nav: "工作台", region: "策略研究工作台" },
  { path: "/templates", nav: "策略模板", region: "模板研究正文" },
  { path: "/backtests", nav: "策略回测", region: "回测实验正文" },
  { path: "/reports/7", nav: "策略回报", region: "报告详情正文" },
  { path: "/platform", nav: "运行维护", region: "维护状态总览" },
];

async function settledHero(page: Page) {
  await expect(page.locator(".page-hero").first()).toBeVisible();
  await expect(page.locator(".page-hero h1").first()).not.toHaveText("");
  await page.evaluate(() => document.fonts.ready);
  await page.waitForTimeout(600);
  await page.mouse.move(0, 0);
  return page.locator(".page-hero").first().evaluate(element => {
    const properties = ["display", "grid-template-columns", "padding", "gap", "font-size", "font-weight", "line-height", "border-radius", "border-color", "background-color", "background-image"];
    const selectors = [":scope", "h1", ".page-hero-main", ".page-hero-side-card", ".page-hero-pill", ".page-hero-pill strong", ".page-hero-side-head strong", ".page-hero-side-metrics", ".page-hero-actions", ".page-hero-actions .ant-btn"];
    return Object.fromEntries(selectors.map(selector => {
      const nodes = selector === ":scope" ? [element] : Array.from(element.querySelectorAll(selector));
      return [selector, nodes.map(node => {
        const styles = getComputedStyle(node);
        const rect = node.getBoundingClientRect();
        return { text: (node as HTMLElement).innerText, width: rect.width, height: rect.height,
          styles: Object.fromEntries(properties.map(property => [property, styles.getPropertyValue(property)])) };
      })];
    }));
  });
}

for (const width of [390, 1600]) {
  for (const target of targets) {
    test(`${target.path} ${width}px 页头不受先前工作台或回测页影响`, async ({ page }) => {
      await page.setViewportSize({ width, height: 1000 });
      await registerWorkbenchMocks(page);
      const css: Array<{ url: string; bytes: number }> = [];
      const captures: Promise<void>[] = [];
      page.on("response", response => {
        if (response.request().resourceType() === "stylesheet") {
          captures.push(response.body().then(body => { css.push({ url: new URL(response.url()).pathname, bytes: body.length }); }).catch(() => {}));
        }
      });
      const errors: string[] = [];
      page.on("pageerror", error => errors.push(error.message));
      await page.goto(target.path);
      await expect(page.getByRole("region", { name: target.region, exact: true })).toBeVisible();
      const states: Record<string, unknown> = { direct: await settledHero(page) };
      const directory = process.env.HERO_CAPTURE_DIR;
      const stem = `${width}-${target.path.replaceAll("/", "_")}`;
      const capture = async (name: string) => {
        if (!directory) return;
        mkdirSync(directory, { recursive: true });
        await page.locator(".page-hero").first().screenshot({ path: join(directory, `0-${stem}-${name}.png`), animations: "disabled" });
      };
      await capture("direct");
      for (const source of ["/", "/backtests"]) {
        // 通过 Next Link 进入中间页，保留客户端曾加载的路由样式表。
        await page.getByRole("navigation", { name: "主导航" }).getByRole("link", { name: source === "/" ? /工作台/ : /策略回测/ }).click();
        await expect(page.getByRole("region", { name: source === "/" ? "策略研究工作台" : "回测实验正文", exact: true })).toBeVisible();
        await settledHero(page);
        if (target.path === "/reports/7") {
          if (source !== "/") {
            await page.getByRole("navigation", { name: "主导航" }).getByRole("link", { name: "策略回报" }).click();
            await expect(page.getByRole("region", { name: "结果复盘正文", exact: true })).toBeVisible();
            await settledHero(page);
          }
          await page.locator('main a[href="/reports/7"]').first().click();
        } else {
          await page.getByRole("navigation", { name: "主导航" }).getByRole("link", { name: new RegExp(target.nav) }).click();
        }
        await expect.poll(() => new URL(page.url()).pathname).toBe(target.path);
        await expect(page.getByRole("region", { name: target.region, exact: true })).toBeVisible();
        states[source] = await settledHero(page);
        await capture(source === "/" ? "dashboard" : "backtests");
        expect.soft(states[source], `从 ${source} 进入 ${target.path} 应与直接打开一致`).toEqual(states.direct);
      }
      await Promise.all(captures);
      expect(errors).toEqual([]);
      if (directory) writeFileSync(join(directory, `${stem}.json`), JSON.stringify({ states, css, errors }, null, 2));
    });
  }
}
