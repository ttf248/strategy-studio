// 分开记录行情等待态、主摘要指标和首次操作；不替代默认录制的 500ms 门槛。
require("./register-unit-tests.cjs");
const fs = require("node:fs");
const path = require("node:path");
const crypto = require("node:crypto");
const assert = require("node:assert/strict");
const { performance } = require("node:perf_hooks");
const { chromium, expect } = require("@playwright/test");
const { registerWorkbenchMocks } = require("../tests/smoke/workbench-fixtures.ts");
const { freezeSharedDate } = require("../tests/smoke/shared-refresh-fixtures.ts");

const hash = data => crypto.createHash("sha256").update(data).digest("hex");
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
  const report = { baseUrl: args["--base-url"], width, samples, completed: false, method: "fixed Date; native timers; no trace/video; original recorded 500ms gate separate", runs };
  const save = () => fs.writeFileSync(path.join(args["--output"], "measurements.json"), JSON.stringify(report, null, 2));
  save();
  try {
    for (const mode of ["document", "navigation"]) {
      for (const query of ["", "?symbol=1810.HK&interval=15m"]) {
        if (mode === "navigation" && query) continue;
        for (let sample = 0; sample < samples; sample++) {
          const entry = `/market-data${query}`;
          const prefix = `${width}-${mode}-${query ? "preset" : "default"}-${sample}`;
          const httpStarted = performance.now();
          const response = await fetch(new URL(entry, args["--base-url"]));
          const headersMs = performance.now() - httpStarted;
          const html = await response.text();
          const http = { status: response.status, headersMs, completedMs: performance.now() - httpStarted, decodedBytes: Buffer.byteLength(html), sha256: hash(html), cacheControl: response.headers.get("cache-control"), nextCache: response.headers.get("x-nextjs-cache"), hasServerWaitingState: html.includes("正在读取行情工作台摘要与质量指标。"), hasServerMetrics: html.includes('aria-label="行情核心指标"') };
          assert.equal(http.status, 200);
          assert.equal(http.hasServerMetrics, false, "静态文档不应伪装已经读取业务指标");
          fs.writeFileSync(path.join(args["--output"], prefix + ".html"), html);
          const context = await browser.newContext({ baseURL: args["--base-url"], viewport: { width, height: 1000 }, reducedMotion: "reduce" });
          try {
            const page = await context.newPage();
            const bodies = {}, counts = {}, states = {}, inputNames = {}, errors = [], pending = [];
            let collecting = false, started = 0, summaryResponseMs = null;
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
              pending.push(response.body().then(body => {
                bodies[key] ??= []; bodies[key].push({ status: response.status(), bytes: body.length, sha256: hash(body) });
                if (url.pathname === "/api/market-data/page-summary" && summaryResponseMs === null) summaryResponseMs = performance.now() - started;
              }).catch(error => errors.push(error.message)));
            });
            await page.route("**/api/**", route => { errors.push(`未覆盖接口：${route.request().url()}`); return route.fulfill({ status: 501, json: { detail: "uncovered fixture" } }); });
            await registerWorkbenchMocks(page);
            await freezeSharedDate(page);
            if (mode === "document") {
              await page.goto(entry);
              await expect(page.getByLabel("合约池成员预览")).toContainText("SPY");
              await page.waitForTimeout(2500);
            } else {
              await page.goto("/");
              await expect(page.getByRole("region", { name: "工作台详情", exact: true })).toBeVisible();
              await page.waitForTimeout(2500);
            }
            collecting = true; started = performance.now();
            if (mode === "document") await page.goto(entry, { waitUntil: "commit" });
            else await page.getByRole("navigation", { name: "主导航" }).getByRole("link", { name: "行情数据" }).click();
            const navigationReturnedMs = performance.now() - started;
            const heading = expect(page.getByRole("heading", { name: "数据汇总", exact: true })).toBeVisible()
              .then(() => performance.now() - started);
            let metricsVisibleMs;
            const interaction = (async () => {
              await expect(page.getByLabel("行情核心指标")).toBeVisible();
              metricsVisibleMs = performance.now() - started;
              await page.locator(".ant-segmented-item", { hasText: "单合约同步" }).click();
              await expect(page.getByRole("button", { name: "同步价格并按配置重算", exact: true })).toBeVisible();
              return performance.now() - started;
            })();
            const [headingVisibleMs, firstInteractionMs] = await Promise.all([heading, interaction]);
            assert.equal(new URL(page.url()).pathname + new URL(page.url()).search, entry);
            await expect(page.getByLabel("当前运行配置")).toContainText("指标 2 项");
            await page.waitForTimeout(Math.max(0, 3500 - (performance.now() - started)));
            const capture = async name => {
              await page.mouse.move(0, 0); await page.waitForTimeout(250); await page.evaluate(() => document.fonts.ready);
              // 滑块结束后才开始选中文字过渡；等待原动画完成，不改 CSS 或截图容差。
              await page.locator("main.app-main-v2").evaluate(async node => {
                for (let attempt = 0; attempt < 10; attempt++) {
                  await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
                  const active = [...node.querySelectorAll(".ant-segmented")]
                    .flatMap(element => element.getAnimations({ subtree: true }))
                    .filter(animation => animation.playState === "running" || animation.pending);
                  if (!active.length) return;
                  await Promise.all(active.map(animation => animation.finished));
                }
                throw new Error("同步模式过渡尚未结束");
              });
              const captured = await page.locator("main.app-main-v2").evaluate(node => {
                const fields = [...node.querySelectorAll("input,textarea,select")].filter(node => node.getClientRects().length);
                const groups = new Map();
                return { state: {
                text: node.innerText,
                links: [...node.querySelectorAll("a")].map(node => [node.innerText, node.getAttribute("href")]),
                buttons: [...node.querySelectorAll("button")].filter(node => node.getClientRects().length).map(node => [node.innerText, node.disabled]),
                inputs: fields.map(node => {
                  const radio = node.getAttribute("type") === "radio", rawName = node.getAttribute("name");
                  const key = rawName ?? Symbol();
                  if (radio && !groups.has(key)) groups.set(key, groups.size);
                  return { tag: node.tagName, name: radio ? null : rawName, radioGroup: radio ? groups.get(key) : null, placeholder: node.getAttribute("placeholder"), type: node.getAttribute("type"), value: node.value, checked: "checked" in node ? node.checked : null, disabled: node.disabled, readOnly: "readOnly" in node ? node.readOnly : null };
                }),
                boxes: [...node.querySelectorAll("section,article,aside")].filter(node => node.getClientRects().length).map(node => { const box = node.getBoundingClientRect(); return { className: node.className, x: box.x, y: box.y, width: box.width, height: box.height }; }),
                }, rawInputNames: fields.map(node => node.getAttribute("name")) };
              });
              states[name] = captured.state;
              // Segmented 的自动 name 原样留存；值比较使用组成员关系，保留互斥语义。
              inputNames[name] = captured.rawInputNames;
              await page.screenshot({ path: path.join(args["--output"], `${prefix}-${name}.png`), fullPage: true, animations: "disabled" });
            };
            await capture("single");
            await page.locator(".ant-segmented-item", { hasText: "按合约池同步" }).click();
            await expect(page.getByLabel("合约池成员预览")).toContainText("SPY");
            await capture("pool");
            await page.locator(".ant-segmented-item", { hasText: "按市场批量同步" }).click();
            await expect(page.locator(".mr-ticker-row-button").first()).toBeVisible();
            await capture("market");
            await page.locator(".ant-segmented-item", { hasText: "宏观全量同步" }).click();
            await expect(page.getByRole("button", { name: "汇率全量同步", exact: true })).toBeVisible();
            await capture("macro");
            await Promise.all(pending);
            assert.notEqual(summaryResponseMs, null);
            assert.deepEqual(errors, []);
            const signatures = Object.fromEntries(Object.entries(bodies).sort().map(([key, values]) => [key, [...new Map(values.map(value => [JSON.stringify(value), value])).values()].sort((a, b) => a.sha256.localeCompare(b.sha256))]));
            runs.push({ mode, entry, sample, prefix, http, navigationReturnedMs, headingVisibleMs, summaryResponseMs, metricsVisibleMs, firstInteractionMs, counts, bodies: signatures, states, inputNames });
            save();
            console.log(JSON.stringify({ mode, entry, sample, http, headingVisibleMs, summaryResponseMs, metricsVisibleMs, firstInteractionMs }));
          } finally { await context.close(); }
        }
      }
    }
  } finally { await browser.close(); }
  report.completed = true; save();
  if (args["--compare"]) {
    const before = JSON.parse(fs.readFileSync(path.join(args["--compare"], "measurements.json"), "utf8"));
    assert.equal(before.completed, true); assert.equal(before.width, width); assert.equal(before.samples, samples); assert.equal(before.runs.length, runs.length);
    for (let index = 0; index < runs.length; index++) {
      const left = before.runs[index], right = runs[index];
      assert.equal(left.mode, right.mode); assert.equal(left.entry, right.entry); assert.equal(left.sample, right.sample);
      assert.deepEqual(left.bodies, right.bodies, `${right.mode} ${right.entry} 完整响应变化`);
      assert.deepEqual(left.states, right.states, `${right.mode} ${right.entry} 页面状态变化`);
    }
  }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
