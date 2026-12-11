// 用前后端实际输出驱动相同页面；正文、链接、按钮状态与截图均不屏蔽。
const fs = require("node:fs");
const path = require("node:path");
const assert = require("node:assert/strict");
const { chromium, expect } = require("@playwright/test");

function options(argv) {
  const result = { baseUrl: "http://127.0.0.1:3000" };
  const names = { "--base-url": "baseUrl", "--responses": "responses", "--output": "output", "--compare": "compare" };
  for (let i = 0; i < argv.length; i += 2) {
    assert(names[argv[i]] && argv[i + 1], `未知或不完整的参数：${argv[i]}`);
    result[names[argv[i]]] = argv[i + 1];
  }
  assert(result.responses && result.output, "必须提供 --responses 和 --output");
  return result;
}

async function main() {
  const args = options(process.argv.slice(2));
  const cases = JSON.parse(fs.readFileSync(args.responses, "utf8")).cases;
  const output = path.resolve(args.output);
  fs.mkdirSync(output, { recursive: true });
  const states = {};
  const browser = await chromium.launch({ headless: true });
  try {
    for (const width of [1600, 390]) {
      const context = await browser.newContext({ viewport: { width, height: 1000 }, reducedMotion: "reduce" });
      const page = await context.newPage();
      const errors = [];
      const requests = [];
      page.on("pageerror", error => errors.push(error.message));
      await page.clock.setFixedTime(new Date("2026-10-25T00:00:00Z"));
      await page.route("**/api/**", async route => {
        const url = new URL(route.request().url());
        requests.push(url.pathname + url.search);
        const payload = url.pathname === "/api/experiments" ? cases.list.result
          : url.pathname === "/api/experiments/1" ? cases.detail.result
          : url.pathname === "/api/report-batches" ? cases.batches.result
          : url.pathname === "/api/report-batches/1" ? cases["batch-detail"].result : undefined;
        assert.notEqual(payload, undefined, `存在未覆盖的业务请求：${url.pathname}`);
        await route.fulfill({ json: payload });
      });
      const snapshot = async name => {
        await page.evaluate(() => document.fonts.ready);
        await page.mouse.move(1, 1);
        const body = page.locator("main");
        states[`${width}-${name}`] = await body.evaluate(node => ({
          text: node.innerText,
          links: Array.from(node.querySelectorAll("a")).map(link => ({ text: link.innerText, href: link.getAttribute("href") })),
          buttons: Array.from(node.querySelectorAll("button")).filter(button => button.getClientRects().length).map(button => ({ text: button.innerText, disabled: button.disabled })),
          boxes: Array.from(node.querySelectorAll("section, aside, article")).filter(element => element.getClientRects().length).map(element => {
            const { x, y, width, height } = element.getBoundingClientRect();
            return { className: element.className, x, y, width, height };
          }),
        }));
        await page.screenshot({ path: path.join(output, `0-${width}-${name}.png`), animations: "disabled", fullPage: true });
      };
      await page.goto(`${args.baseUrl}/experiments`);
      await page.locator(".experiments-list-row").filter({ hasText: "#fixture-0" }).click();
      await expect(page.locator(".experiments-run-row")).toHaveCount(30);
      await snapshot("experiment");
      const sort = page.locator(".experiments-runs-head").getByRole("combobox");
      await sort.click();
      await sort.press("ArrowDown");
      await sort.press("Enter");
      await expect(page.locator(".experiments-run-row").first()).toContainText("单元 29");
      await snapshot("sorted");
      await page.goto(`${args.baseUrl}/reports?tab=batches`);
      await expect(page.getByRole("heading", { name: "报告批次", exact: true })).toBeVisible();
      await expect(page.locator(".reports-hub tbody tr")).toHaveCount(cases.batches.result.length);
      await snapshot("batches");
      await page.goto(`${args.baseUrl}/reports/batches/1`);
      await expect(page.getByRole("region", { name: "合约池汇总概览" })).toBeVisible();
      await expect(page.locator(".rb-ranking tbody tr")).toHaveCount(30);
      await snapshot("batch-detail");
      states[`${width}-runtime`] = { errors, requests };
      assert.deepEqual(errors, [], "页面脚本异常");
      await context.close();
    }
  } finally {
    await browser.close();
  }
  fs.writeFileSync(path.join(output, "states.json"), JSON.stringify(states, null, 2));
  if (args.compare) assert.deepEqual(states, JSON.parse(fs.readFileSync(path.join(args.compare, "states.json"), "utf8")));
  console.log(JSON.stringify({ screenshots: 8, states: Object.keys(states).length, differences: 0 }));
}
main().catch(error => { console.error(error); process.exitCode = 1; });
