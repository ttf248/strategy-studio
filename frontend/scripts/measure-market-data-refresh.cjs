// Web 活动同步刷新采集；固定响应，不连接业务数据库。
require("./register-unit-tests.cjs");
const fs = require("node:fs");
const path = require("node:path");
const assert = require("node:assert/strict");
const crypto = require("node:crypto");
const { chromium, expect } = require("@playwright/test");
const { registerWorkbenchMocks } = require("../tests/smoke/workbench-fixtures.ts");
const { MARKET_REFRESH_PATHS, controlVisibility, setVisibility, marketRefreshSnapshot, readyMarketRefreshPage } = require("../tests/smoke/market-refresh-fixtures.ts");
const hash = value => crypto.createHash("sha256").update(value).digest("hex");

async function main() {
  const args = { "--samples": "3", "--width": "1600" };
  for (let index = 2; index < process.argv.length; index += 2) {
    assert(["--base-url", "--output", "--compare", "--samples", "--width"].includes(process.argv[index]) && process.argv[index + 1], "未知或缺失参数");
    args[process.argv[index]] = process.argv[index + 1];
  }
  const samples = Number(args["--samples"]), width = Number(args["--width"]);
  assert(args["--base-url"] && args["--output"] && Number.isInteger(samples) && samples > 0 && [390, 1600].includes(width), "需要 base-url、output、有效 samples / width");
  const directory = path.resolve(args["--output"]);
  fs.mkdirSync(directory, { recursive: true });
  const browser = await chromium.launch();
  const runs = [];
  try {
    for (let sample = 0; sample < samples; sample++) {
      const context = await browser.newContext({ baseURL: args["--base-url"], viewport: { width, height: 1000 }, reducedMotion: "reduce" });
      const page = await context.newPage();
      const counts = {}, bodies = {}, errors = [], pending = [], states = {};
      let phase = "startup", completed = false;
      page.on("pageerror", error => errors.push(error.message));
      page.on("request", request => {
        const url = new URL(request.url());
        for (const [name, pathname] of Object.entries(MARKET_REFRESH_PATHS)) if (url.pathname === pathname) {
          counts[phase] ??= {};
          counts[phase][name] = (counts[phase][name] || 0) + 1;
        }
      });
      page.on("response", response => {
        const url = new URL(response.url());
        if (!url.pathname.startsWith("/api/")) return;
        const key = `${phase} ${response.request().method()} ${url.pathname}${url.search}`;
        pending.push(response.body().then(body => { bodies[key] ??= []; bodies[key].push({ status: response.status(), bytes: body.length, sha256: hash(body) }); }).catch(error => errors.push(error.message)));
      });
      await page.route("**/api/**", async route => { errors.push(`未覆盖的接口：${route.request().url()}`); await route.fulfill({ status: 501, json: { detail: "uncovered fixture" } }); });
      await registerWorkbenchMocks(page, () => marketRefreshSnapshot(completed));
      await controlVisibility(page);
      await page.clock.setFixedTime(new Date("2026-10-26T00:00:00Z"));
      const metrics = await context.newCDPSession(page);
      await metrics.send("Performance.enable");
      const getMetrics = async () => Object.fromEntries((await metrics.send("Performance.getMetrics")).metrics.filter(metric => ["TaskDuration", "ScriptDuration", "LayoutCount", "RecalcStyleCount"].includes(metric.name)).map(metric => [metric.name, metric.value]));
      const capture = async name => {
        await page.mouse.move(0, 0);
        await page.evaluate(() => document.fonts.ready);
        states[name] = await page.locator("main.app-main-v2").evaluate(element => ({
          text: element.innerText,
          links: [...element.querySelectorAll("a")].map(link => [link.innerText, link.getAttribute("href")]),
          buttons: [...element.querySelectorAll("button")].filter(button => button.getClientRects().length).map(button => [button.innerText, button.disabled]),
          boxes: [...element.querySelectorAll("section, article, aside")].filter(node => node.getClientRects().length).map(node => { const box = node.getBoundingClientRect(); return { className: node.className, x: box.x, y: box.y, width: box.width, height: box.height }; }),
        }));
        await page.screenshot({ path: path.join(directory, `${width}-${sample}-${name}.png`), animations: "disabled", fullPage: true });
      };
      await readyMarketRefreshPage(page);
      await page.waitForTimeout(1000);
      phase = "visible"; const visibleBefore = await getMetrics(); await page.waitForTimeout(8000); const visibleAfter = await getMetrics(); await capture("active");
      phase = "hiding"; await setVisibility(page, "hidden"); await page.waitForTimeout(700);
      phase = "hidden"; const hiddenBefore = await getMetrics(); await page.waitForTimeout(8000); const hiddenAfter = await getMetrics(); await capture("hidden");
      phase = "resumed"; await setVisibility(page, "visible"); await page.waitForTimeout(2500); await capture("resumed");
      phase = "finishing"; completed = true;
      await expect(page.locator(".mr-sidebar-job-row.is-completed")).toContainText("#600");
      await expect(page.getByLabel("行情核心指标")).toContainText("1,234,567");
      await expect(page.getByLabel("合约池成员预览")).toContainText("9,999");
      await page.waitForTimeout(1800); await capture("completed");
      phase = "stopped"; await page.waitForTimeout(4500);
      await Promise.all(pending);
      assert.deepEqual(errors, []);
      assert.equal(Object.values(counts.stopped ?? {}).reduce((sum, count) => sum + count, 0), 0, "终态后应停止活动轮询");
      const signatures = Object.fromEntries(Object.entries(bodies).map(([key, values]) => [key, [...new Map(values.map(value => [JSON.stringify(value), value])).values()].sort((a,b) => a.sha256.localeCompare(b.sha256))]));
      const delta = (before, after) => Object.fromEntries(Object.keys(before).map(key => [key, after[key] - before[key]]));
      runs.push({ counts, bodies: signatures, states, metrics: { visible: delta(visibleBefore, visibleAfter), hidden: delta(hiddenBefore, hiddenAfter) } });
      await context.close();
      console.log(JSON.stringify({ sample, width, counts, metrics: runs.at(-1).metrics }));
    }
  } finally { await browser.close(); }
  const report = { baseUrl: args["--base-url"], samples, width, windows: { visibleMs: 8000, hiddenMs: 8000, resumedMs: 2500, stoppedMs: 4500 }, windowDefinition: "wait durations; request phases also include subsequent UI capture and protocol overhead, metrics end before capture", recording: "no trace/video; does not replace the default 500ms route gate", visibility: "controlled document visibility properties and event; not OS background-throttling measurement", runs };
  fs.writeFileSync(path.join(directory, "measurements.json"), JSON.stringify(report, null, 2));
  if (args["--compare"]) {
    const before = JSON.parse(fs.readFileSync(path.join(args["--compare"], "measurements.json"), "utf8"));
    assert.equal(before.samples, samples); assert.equal(before.width, width);
    for (let index = 0; index < samples; index++) {
      assert.deepEqual(runs[index].states, before.runs[index].states, `第 ${index + 1} 组业务展示或布局变化`);
      // 读取次数有意改变；逐接口比较完整响应签名集合，按活动 / 终态区分。
      const normalize = (run, finishing = false) => {
        const result = {};
        for (const [key, values] of Object.entries(run.bodies)) {
          const [phase, ...parts] = key.split(" ");
          if (phase === "stopped" || (phase === "finishing") !== finishing) continue;
          const api = parts.join(" ");
          result[api] ??= new Set(); values.forEach(value => result[api].add(JSON.stringify(value)));
        }
        return Object.fromEntries(Object.entries(result).sort().map(([key, values]) => [key, [...values].sort()]));
      };
      assert.deepEqual(normalize(runs[index]), normalize(before.runs[index]), "活动期间完整响应变化");
      assert.equal(Object.keys(normalize(runs[index], true)).length, 5, "终态补刷须覆盖五类数据");
      assert.deepEqual(normalize(runs[index], true), normalize(before.runs[index], true), "终态期间完整响应变化");
    }
  }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
