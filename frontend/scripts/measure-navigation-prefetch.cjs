// 使用同一业务 fixture 对照空闲资源和真实客户端导航；不连接业务数据库。
require("./register-unit-tests.cjs");
const fs = require("node:fs");
const path = require("node:path");
const crypto = require("node:crypto");
const assert = require("node:assert/strict");
const { performance } = require("node:perf_hooks");
const { chromium, expect } = require("@playwright/test");
const { registerWorkbenchMocks } = require("../tests/smoke/workbench-fixtures.ts");

const targets = [
  { path: "/signals", label: "信号预览", role: "region", name: "信号筛选与方案" },
  { path: "/market-data", label: "行情数据", role: "heading", name: "数据汇总" },
  { path: "/backtests", label: "实验与结果", role: "region", name: "回测实验正文" },
  { path: "/templates", label: "策略模板", role: "region", name: "模板研究正文" },
  { path: "/platform", label: "运行维护", role: "heading", name: "运行维护" },
];
const contextualTargets = [
  { path: "/reports/7", selector: ".dashboard-activity a[href^='/reports/']", role: "region", name: "报告详情正文" },
  { path: "/market-data/kline", selector: ".daily-signal-row.is-link-row", role: "region", name: "行情研究上下文" },
];
const median = values => [...values].sort((a, b) => a - b)[Math.floor(values.length / 2)];

async function main() {
  const args = { "--samples": "3", "--mode": "all" };
  for (let i = 2; i < process.argv.length; i += 2) {
    assert(["--base-url", "--output", "--compare", "--samples", "--mode"].includes(process.argv[i]) && process.argv[i + 1], "未知或缺失参数");
    args[process.argv[i]] = process.argv[i + 1];
  }
  const samples = Number(args["--samples"]);
  assert(args["--base-url"] && args["--output"] && Number.isInteger(samples) && samples > 0 && ["all", "idle", "navigation", "contextual"].includes(args["--mode"]), "需要 base-url、output、有效 mode / samples");
  const scenarios = [];
  if (["all", "idle"].includes(args["--mode"])) for (const route of ["/", "/signals", "/reports", "/backtests"]) scenarios.push({ key: `idle:${route}`, route, idle: true });
  if (args["--mode"] !== "idle") for (const target of args["--mode"] === "contextual" ? contextualTargets : args["--mode"] === "navigation" ? targets : [...targets, ...contextualTargets]) for (const interaction of ["click", "hover-300ms"]) scenarios.push({ key: `${interaction}:${target.path}`, route: "/", target, interaction });
  const browser = await chromium.launch({ headless: true });
  const cases = {};
  try {
    for (const scenario of scenarios) {
      const runs = [];
      for (let sample = 0; sample < samples; sample++) {
        const context = await browser.newContext({ viewport: { width: 1600, height: 1000 }, reducedMotion: "reduce" });
        const page = await context.newPage();
        const responses = [], pending = [], errors = [];
        page.on("pageerror", error => errors.push(error.message));
        page.on("response", response => {
          const request = response.request(), url = new URL(response.url()), headers = request.headers();
          const kind = url.pathname.startsWith("/api/") ? "api" : headers["next-router-prefetch"] === "1" ? "prefetch" : url.pathname.endsWith(".css") ? "css" : url.pathname.endsWith(".js") ? "js" : null;
          if (!kind) return;
          pending.push(response.body().then(body => responses.push({ kind, path: `${request.method()} ${url.pathname}${kind === "api" ? url.search : ""}`, status: response.status(), bytes: body.length, sha256: crypto.createHash("sha256").update(body).digest("hex") })).catch(error => { if (kind === "api") errors.push(error.message); }));
        });
        await registerWorkbenchMocks(page);
        await page.clock.setFixedTime(new Date("2026-10-26T00:00:00Z"));
        await page.goto(`${args["--base-url"]}${scenario.route}`);
        // 流式 HTML 短暂并存备用内容与正文，只将可见标题作为准备条件。
        await expect(scenario.route === "/signals" ? page.getByRole("region", { name: "信号筛选与方案", exact: true }) : page.locator("h1:visible")).toBeVisible();
        let elapsedMs = null;
        if (scenario.idle) await page.waitForTimeout(5000);
        else {
          await expect(page.getByRole("region", { name: "研究动态", exact: true })).toBeVisible();
          await page.waitForTimeout(1800);
          const link = scenario.target.selector ? page.locator(scenario.target.selector).first() : page.getByRole("navigation", { name: "主导航" }).getByRole("link", { name: new RegExp(`${scenario.target.label}$`) });
          if (scenario.interaction === "hover-300ms") { await link.hover(); await page.waitForTimeout(300); }
          const started = performance.now();
          await link.click();
          await expect(page.getByRole(scenario.target.role, { name: scenario.target.name, exact: true })).toBeVisible();
          elapsedMs = performance.now() - started;
          await page.waitForTimeout(1800);
        }
        await page.mouse.move(0, 0);
        await Promise.all(pending);
        const ui = await page.locator("main.app-main-v2").evaluate(element => ({
          text: element.innerText,
          links: [...element.querySelectorAll("a")].map(link => [link.innerText, link.getAttribute("href")]),
          buttons: [...element.querySelectorAll("button")].filter(button => button.getClientRects().length).map(button => [button.innerText, button.disabled]),
        }));
        assert.deepEqual(errors, []);
        const resources = Object.fromEntries(["prefetch", "css", "js", "api"].map(kind => {
          const selected = responses.filter(response => response.kind === kind);
          return [kind, { count: selected.length, bytes: selected.reduce((sum, response) => sum + response.bytes, 0), paths: [...new Set(selected.map(response => response.path))].sort() }];
        }));
        const api = responses.filter(response => response.kind === "api").map(({ path, status, sha256 }) => ({ path, status, sha256 })).sort((a, b) => JSON.stringify(a).localeCompare(JSON.stringify(b)));
        runs.push({ elapsedMs, resources, api, ui, url: new URL(page.url()).pathname });
        await context.close();
      }
      cases[scenario.key] = { runs, medianMs: scenario.idle ? null : median(runs.map(run => run.elapsedMs)), medianPrefetchCount: median(runs.map(run => run.resources.prefetch.count)) };
      console.log(JSON.stringify({ scenario: scenario.key, medianMs: cases[scenario.key].medianMs, medianPrefetchCount: cases[scenario.key].medianPrefetchCount }));
    }
  } finally { await browser.close(); }
  const report = { baseUrl: args["--base-url"], samples, mode: args["--mode"], timing: "click initiation through primary locator visible; fixture API; no trace/video; idle 5s or root settle 1800ms + destination settle 1800ms", cases };
  fs.mkdirSync(path.dirname(args["--output"]), { recursive: true });
  fs.writeFileSync(args["--output"], JSON.stringify(report, null, 2));
  if (args["--compare"]) {
    const before = JSON.parse(fs.readFileSync(args["--compare"], "utf8"));
    assert.equal(before.samples, samples); assert.equal(before.mode, report.mode); assert.deepEqual(Object.keys(before.cases), Object.keys(cases));
    for (const [name, value] of Object.entries(cases)) for (let index = 0; index < samples; index++) {
      assert.deepEqual(value.runs[index].ui, before.cases[name].runs[index].ui, `${name} 展示或操作状态变化`);
      assert.deepEqual(value.runs[index].api, before.cases[name].runs[index].api, `${name} 业务 API 响应或次数变化`);
      assert.equal(value.runs[index].url, before.cases[name].runs[index].url);
    }
  }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
