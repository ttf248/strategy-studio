// 回测服务端正文与客户端导航诊断；默认录制的 500ms 用例另行执行。
require("./register-unit-tests.cjs");
const fs = require("node:fs");
const path = require("node:path");
const crypto = require("node:crypto");
const assert = require("node:assert/strict");
const { performance } = require("node:perf_hooks");
const { chromium, expect } = require("@playwright/test");
const { registerWorkbenchMocks } = require("../tests/smoke/workbench-fixtures.ts");
const { freezeSharedDate } = require("../tests/smoke/shared-refresh-fixtures.ts");

const sha = data => crypto.createHash("sha256").update(data).digest("hex");
const required = ["/api/market-data/overview", "/api/market-data/coverages", "/api/templates", "/api/strategies/capabilities", "/api/market-data/signals/catalog", "/api/backtests", "/api/backtests/summary"];

async function main() {
  const args = { "--width": "1600", "--samples": "3" };
  for (let index = 2; index < process.argv.length; index += 2) {
    assert(["--base-url", "--output", "--compare", "--width", "--samples"].includes(process.argv[index]) && process.argv[index + 1], "未知或缺失参数");
    args[process.argv[index]] = process.argv[index + 1];
  }
  const width = Number(args["--width"]), samples = Number(args["--samples"]);
  assert(args["--base-url"] && args["--output"] && [390, 1600].includes(width) && Number.isInteger(samples) && samples > 0 && samples <= 20, "需要有效 base-url、output、width 和 samples");
  fs.mkdirSync(args["--output"], { recursive: true });
  const browser = await chromium.launch();
  const runs = [];
  const report = { baseUrl: args["--base-url"], width, samples, completed: false, method: "no trace/video; fixed Date with native timers; complete business API responses; original 500ms recorded gate separate", runs };
  const save = () => fs.writeFileSync(path.join(args["--output"], "measurements.json"), JSON.stringify(report, null, 2));
  save();
  try {
    for (const mode of ["document", "navigation"]) {
      for (const query of ["", "?symbol=SPY&interval=1d&strategy_kind=dca&template_id=8"]) {
        // 主导航使用真实入口；携带预设的文档入口单独测量，报告重跑由功能回归覆盖。
        if (mode === "navigation" && query) continue;
        for (let sample = 0; sample < samples; sample++) {
          const url = `/backtests${query}`;
          const httpStarted = performance.now();
          const response = await fetch(new URL(url, args["--base-url"]));
          const headersMs = performance.now() - httpStarted;
          const html = await response.text();
          const http = { status: response.status, headersMs, completedMs: performance.now() - httpStarted, decodedBytes: Buffer.byteLength(html), sha256: sha(html), cacheControl: response.headers.get("cache-control"), nextCache: response.headers.get("x-nextjs-cache"), hasServerForm: html.includes('aria-label="回测实验正文"'), csrBailout: html.includes('data-dgst="BAILOUT_TO_CLIENT_SIDE_RENDERING"') };
          fs.writeFileSync(path.join(args["--output"], `${width}-${mode}-${query ? "preset" : "default"}-${sample}.html`), html);
          assert.equal(http.status, 200);
          const context = await browser.newContext({ baseURL: args["--base-url"], viewport: { width, height: 1000 }, reducedMotion: "reduce" });
          try {
            const page = await context.newPage();
            const errors = [], bodies = {}, counts = {}, pending = [];
            let collecting = mode === "document";
            page.on("pageerror", error => errors.push(error.message));
            page.on("console", message => { if (message.type() === "error") errors.push(message.text()); });
            page.on("request", request => {
              const pathname = new URL(request.url()).pathname;
              if (collecting && pathname.startsWith("/api/")) counts[pathname] = (counts[pathname] ?? 0) + 1;
            });
            page.on("response", response => {
              const url = new URL(response.url());
              if (!collecting || !url.pathname.startsWith("/api/")) return;
              const key = `${response.request().method()} ${url.pathname}${url.search}`;
              pending.push(response.body().then(body => { bodies[key] ??= []; bodies[key].push({ status: response.status(), bytes: body.length, sha256: sha(body) }); }).catch(error => errors.push(error.message)));
            });
            await page.route("**/api/**", route => { errors.push(`未覆盖接口：${route.request().url()}`); return route.fulfill({ status: 501, json: { detail: "uncovered fixture" } }); });
            await registerWorkbenchMocks(page);
            await freezeSharedDate(page);
            if (mode === "navigation") {
              await page.goto("/");
              await expect(page.getByRole("region", { name: "工作台详情", exact: true })).toBeVisible();
              await page.waitForTimeout(2500);
            } else {
              await page.goto(url);
              await expect(page.getByRole("region", { name: "回测实验正文", exact: true })).toBeVisible();
              // 预热文档资源后重载，口径对应热启动；这次读取不计入正式样本。
              await page.waitForTimeout(2500);
              await Promise.all(pending);
              for (const key of Object.keys(bodies)) delete bodies[key];
              for (const key of Object.keys(counts)) delete counts[key];
            }
            collecting = true;
            const started = performance.now();
            if (mode === "document") await page.goto(url, { waitUntil: "commit" });
            if (mode === "navigation") await page.getByRole("navigation", { name: "主导航" }).getByRole("link", { name: "实验与结果" }).click();
            const navigationReturnedMs = performance.now() - started;
            await expect(page.getByRole("region", { name: "回测实验正文", exact: true })).toBeVisible();
            assert.equal(new URL(page.url()).pathname + new URL(page.url()).search, url);
            const visibleMs = performance.now() - started;
            await page.getByRole("tab", { name: "批量回测" }).click();
            await expect(page.getByRole("heading", { name: "批量回测", exact: true })).toBeVisible();
            const firstInteractionMs = performance.now() - started;
            await page.getByRole("tab", { name: "单标的回测" }).click();
            await expect(page.getByRole("heading", { name: "单标的回测", exact: true })).toBeVisible();
            await expect.poll(() => required.every(endpoint => counts[endpoint] >= 1)).toBeTruthy();
            await page.waitForTimeout(Math.max(0, 3000 - (performance.now() - started)));
            await page.mouse.move(0, 0);
            await page.evaluate(() => document.fonts.ready);
            const state = await page.locator("main.app-main-v2").evaluate(node => ({
              text: node.innerText,
              links: [...node.querySelectorAll("a")].map(node => [node.innerText, node.getAttribute("href")]),
              buttons: [...node.querySelectorAll("button")].filter(node => node.getClientRects().length).map(node => [node.innerText, node.disabled]),
              inputs: [...node.querySelectorAll("input,textarea,select")].filter(node => node.getClientRects().length).map(node => ({ tag: node.tagName, name: node.getAttribute("name"), placeholder: node.getAttribute("placeholder"), type: node.getAttribute("type"), value: node.value, checked: "checked" in node ? node.checked : null, disabled: node.disabled, readOnly: "readOnly" in node ? node.readOnly : null })),
              boxes: [...node.querySelectorAll("section,article,aside")].filter(node => node.getClientRects().length).map(node => { const box = node.getBoundingClientRect(); return { className: node.className, x: box.x, y: box.y, width: box.width, height: box.height }; }),
            }));
            const filename = `${width}-${mode}-${query ? "preset" : "default"}-${sample}.png`;
            await page.screenshot({ path: path.join(args["--output"], filename), fullPage: true, animations: "disabled" });
            await Promise.all(pending);
            assert.deepEqual(errors, []);
            const signatures = Object.fromEntries(Object.entries(bodies).sort().map(([key, values]) => [key, [...new Map(values.map(value => [JSON.stringify(value), value])).values()].sort((a, b) => a.sha256.localeCompare(b.sha256))]));
            runs.push({ mode, url, sample, http, navigationReturnedMs, visibleMs, firstInteractionMs, counts, bodies: signatures, state, screenshot: filename });
            save();
            console.log(JSON.stringify({ mode, url, sample, http, navigationReturnedMs, visibleMs, firstInteractionMs }));
          } finally { await context.close(); }
        }
      }
    }
  } finally { await browser.close(); }
  report.completed = true;
  save();
  if (args["--compare"]) {
    const before = JSON.parse(fs.readFileSync(path.join(args["--compare"], "measurements.json"), "utf8"));
    assert.equal(before.completed, true, "基线必须完整采集");
    assert.equal(before.width, width); assert.equal(before.samples, samples); assert.equal(before.runs.length, runs.length);
    for (let index = 0; index < runs.length; index++) {
      const left = before.runs[index], right = runs[index];
      assert.equal(left.mode, right.mode); assert.equal(left.url, right.url); assert.equal(left.sample, right.sample);
      assert.deepEqual(left.bodies, right.bodies, `${right.mode} ${right.url} 完整响应变化`);
      assert.deepEqual(left.state, right.state, `${right.mode} ${right.url} 页面状态变化`);
    }
  }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
