// 用模板读取前后的完整快照驱动同一生产页面，核对正文、操作与布局。
const fs = require("node:fs");
const path = require("node:path");
const assert = require("node:assert/strict");
const { chromium, expect } = require("@playwright/test");

async function main() {
  const args = { "--base-url": "http://127.0.0.1:3000" };
  for (let i = 2; i < process.argv.length; i += 2) {
    assert(["--base-url", "--responses", "--output", "--compare"].includes(process.argv[i]) && process.argv[i + 1], "未知或不完整的参数");
    args[process.argv[i]] = process.argv[i + 1];
  }
  assert(args["--responses"] && args["--output"], "必须提供 --responses 和 --output");
  const response = JSON.parse(fs.readFileSync(args["--responses"], "utf8")).cases["compact-1"].result;
  const output = path.resolve(args["--output"]);
  fs.mkdirSync(output, { recursive: true });
  const states = {};
  const browser = await chromium.launch({ headless: true });
  try {
    for (const width of [390, 1600]) {
      for (const routePath of ["/", "/dashboard"]) {
        const context = await browser.newContext({ viewport: { width, height: 1000 }, reducedMotion: "reduce" });
        const page = await context.newPage();
        const errors = [];
        const requests = new Set();
        page.on("pageerror", error => errors.push(error.message));
        await page.clock.setFixedTime(new Date("2026-10-25T00:00:00Z"));
        await page.route("**/api/**", async route => {
          const url = new URL(route.request().url());
          requests.add(`${route.request().method()} ${url.pathname}${url.search}`);
          const payload = ["/api/workbench/snapshot", "/api/dashboard/snapshot"].includes(url.pathname) ? response
            : url.pathname === "/api/principal/portfolio/snapshot" ? { source: "default", has_data: false, total_capital: null }
              : url.pathname === "/api/signals/recent-buys" ? { days: 20, count: 0, items: [], signal_options: [], market_options: [] } : undefined;
          if (payload === undefined) {
            errors.push(`存在未覆盖的请求：${url.pathname}`);
            await route.fulfill({ status: 501, json: { detail: "未覆盖的验证请求" } });
            return;
          }
          await route.fulfill({ json: payload });
        });
        await page.goto(`${args["--base-url"]}${routePath}`);
        await expect(page.getByRole("region", { name: "策略研究工作台", exact: true })).toBeVisible();
        await expect(page.getByRole("region", { name: "研究入口" }).getByRole("article")).toHaveCount(4);
        await page.getByRole("button", { name: "刷新工作台快照", exact: true }).click();
        await expect(page.getByRole("region", { name: "研究动态", exact: true })).toBeVisible();
        await page.evaluate(() => document.fonts.ready);
        // 等待顶栏的 1500ms 延迟读取，前后使用相同完整快照。
        await page.waitForTimeout(1800);
        await page.mouse.move(0, 0);
        const key = `${width}-${routePath === "/" ? "home" : "dashboard"}`;
        states[key] = await page.locator("main").evaluate(node => ({
          text: node.innerText,
          links: Array.from(node.querySelectorAll("a")).map(link => [link.innerText, link.getAttribute("href")]),
          buttons: Array.from(node.querySelectorAll("button")).filter(button => button.getClientRects().length).map(button => [button.innerText, button.disabled]),
          boxes: Array.from(node.querySelectorAll("section, article, aside")).filter(element => element.getClientRects().length).map(element => {
            const { x, y, width, height } = element.getBoundingClientRect();
            return { className: element.className, x, y, width, height };
          }),
        }));
        await page.screenshot({ path: path.join(output, `0-${key}.png`), animations: "disabled", fullPage: true });
        assert.deepEqual(errors, []);
        states[`${key}-runtime`] = { errors, requests: [...requests].sort() };
        await context.close();
      }
    }
  } finally {
    await browser.close();
  }
  fs.writeFileSync(path.join(output, "states.json"), JSON.stringify(states, null, 2));
  if (args["--compare"]) assert.deepEqual(states, JSON.parse(fs.readFileSync(path.join(args["--compare"], "states.json"), "utf8")));
  console.log(JSON.stringify({ screenshots: 4, differences: 0 }));
}

main().catch(error => { console.error(error); process.exitCode = 1; });
