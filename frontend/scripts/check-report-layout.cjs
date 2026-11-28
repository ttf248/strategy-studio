const fs = require("node:fs");
const path = require("node:path");
const assert = require("node:assert/strict");
const { chromium, expect } = require("@playwright/test");

async function main() {
  const args = Object.fromEntries(Array.from({ length: (process.argv.length - 2) / 2 }, (_, i) => [process.argv[2 + i * 2], process.argv[3 + i * 2]]));
  assert(args["--responses"] && args["--output"], "必须提供 --responses 和 --output");
  const cases = JSON.parse(fs.readFileSync(args["--responses"], "utf8")).cases;
  const report = cases["full-multi"].result;
  const output = path.resolve(args["--output"]);
  fs.mkdirSync(output, { recursive: true });
  const states = {};
  const browser = await chromium.launch({ headless: true });
  try {
    for (const width of [1600, 390]) {
      const context = await browser.newContext({ viewport: { width, height: 1000 }, reducedMotion: "reduce" });
      const page = await context.newPage();
      const errors = [];
      const requests = new Set();
      page.on("pageerror", error => errors.push(error.message));
      await page.clock.setFixedTime(new Date("2026-10-25T00:00:00Z"));
      await page.route("**/api/**", async route => {
        const url = new URL(route.request().url());
        requests.add(url.pathname + url.search);
        const payload = url.pathname === "/api/reports/1" ? report
          : url.pathname === "/api/reports" ? [report]
          : url.pathname === "/api/reports/1/note" ? { report_id: 1, note: "", updated_at: "" }
          : url.pathname === "/api/principal/favorites" ? { report_ids: [] } : undefined;
        assert.notEqual(payload, undefined, `存在未覆盖的请求：${url.pathname}`);
        await route.fulfill({ json: payload });
      });
      const snapshot = async name => {
        await page.evaluate(() => document.fonts.ready);
        await page.mouse.move(1, 1);
        states[`${width}-${name}`] = await page.locator("main").evaluate(node => ({
          text: node.innerText,
          links: Array.from(node.querySelectorAll("a")).map(link => [link.innerText, link.getAttribute("href")]),
          rows: Array.from(node.querySelectorAll(".window-row")).map(row => [row.getAttribute("data-window-id"), row.className, row.innerText]),
          boxes: Array.from(node.querySelectorAll(".rd-hero, .report-window-table-section, .rd-main, .rd-rail")).map(element => {
            const { x, y, width, height } = element.getBoundingClientRect();
            return { className: element.className, x, y, width, height };
          }),
        }));
        await page.screenshot({ path: path.join(output, `0-${width}-${name}.png`), animations: "disabled" });
      };
      await page.goto(`${args["--base-url"] || "http://127.0.0.1:3000"}/reports/1`);
      await expect(page.getByTestId("report-window-table").locator("tbody tr")).toHaveCount(report.windows.length);
      await page.locator("#report-equity canvas").first().waitFor({ state: "attached" });
      const chartLayout = await page.locator("#report-equity canvas").first().evaluate(element => {
        const result = [];
        for (let node = element; node && node !== document.body; node = node.parentElement) {
          const style = getComputedStyle(node);
          result.push({ className: node.className, width: node.getBoundingClientRect().width, columns: style.gridTemplateColumns });
        }
        return result;
      });
      if (chartLayout[0].width === 0) {
        fs.writeFileSync(path.join(output, `diagnostic-${width}-zero-width.json`), JSON.stringify(chartLayout, null, 2));
        await page.screenshot({ path: path.join(output, `diagnostic-${width}-zero-width.png`), animations: "disabled" });
      }
      await expect(page.locator("#report-equity canvas").first()).toBeVisible();
      await page.waitForTimeout(800); // 等待图表自身动画结束。
      await snapshot("overview");
      const windowRows = page.getByTestId("report-window-table").locator("tbody tr");
      const selected = report.windows[1].window_label;
      await windowRows.nth(1).click();
      await expect.poll(() => new URL(page.url()).searchParams.get("window")).toBe(selected);
      await expect(windowRows.nth(1)).toHaveClass(/is-selected/);
      await page.getByTestId("report-window-table").scrollIntoViewIfNeeded();
      await snapshot("window");
      assert.deepEqual(errors, []);
      states[`${width}-runtime`] = { errors, requests: [...requests].sort() };
      await context.close();
    }
  } finally {
    await browser.close();
  }
  fs.writeFileSync(path.join(output, "states.json"), JSON.stringify(states, null, 2));
  if (args["--compare"]) assert.deepEqual(states, JSON.parse(fs.readFileSync(path.join(args["--compare"], "states.json"), "utf8")));
  console.log(JSON.stringify({ screenshots: 4, differences: 0 }));
}
main().catch(error => { console.error(error); process.exitCode = 1; });
