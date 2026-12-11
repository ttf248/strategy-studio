/** 冻结真实只读 API 后测量 K 线交互，保存数据、布局、截图与 CPU profile。 */
const { chromium, expect } = require("@playwright/test");
const fs = require("node:fs");
const path = require("node:path");
const { performance } = require("node:perf_hooks");
const { createHash } = require("node:crypto");

function args(argv) {
  const options = { baseUrl: "http://127.0.0.1:3000", output: "../.run/kline-refactor/browser", samples: 3 };
  for (let i = 0; i < argv.length; i += 2) {
    const key = { "--base-url": "baseUrl", "--output": "output", "--record": "record", "--fixtures": "fixtures", "--compare": "compare", "--samples": "samples" }[argv[i]];
    if (!key || !argv[i + 1]) throw new Error(`未知或缺少参数：${argv[i]}`);
    options[key] = key === "samples" ? Number(argv[i + 1]) : argv[i + 1];
  }
  if (!Number.isInteger(options.samples) || options.samples < 1) throw new Error("samples 必须为正整数");
  if (options.record && options.fixtures) throw new Error("record 与 fixtures 不能同时使用");
  return options;
}
function canonical(value) {
  if (Array.isArray(value)) return value.map(canonical);
  return value && typeof value === "object" ? Object.fromEntries(Object.keys(value).sort().map(key => [key, canonical(value[key])])) : value;
}
function requestKey(request) {
  const url = new URL(request.url());
  url.searchParams.sort();
  const body = request.postData();
  return `${request.method()} ${url.pathname}${url.search} ${body ? JSON.stringify(canonical(JSON.parse(body))) : ""}`;
}
const hash = value => createHash("sha256").update(JSON.stringify(canonical(value))).digest("hex");
const median = values => [...values].sort((a, b) => a - b)[Math.floor(values.length / 2)];

async function main() {
  const options = args(process.argv.slice(2));
  const output = path.resolve(options.output);
  fs.mkdirSync(output, { recursive: true });
  const fixtures = options.fixtures ? JSON.parse(fs.readFileSync(options.fixtures, "utf8")) : {};
  const baseline = options.compare ? JSON.parse(fs.readFileSync(path.join(options.compare, "results.json"), "utf8")) : null;
  const browser = await chromium.launch({ headless: true });
  const report = { baseUrl: options.baseUrl, browser: browser.version(), node: process.versions.node,
    fixtureHash: options.fixtures ? hash(fixtures) : null, samples: [], differences: [] };
  if (baseline && baseline.fixtureHash !== report.fixtureHash) throw new Error("前后端测量必须使用相同固定响应");
  try {
    for (let sample = 0; sample < options.samples; sample++) {
      const context = await browser.newContext({ viewport: { width: 1600, height: 1000 }, reducedMotion: "reduce" });
      const page = await context.newPage();
      const cdp = await context.newCDPSession(page);
      await cdp.send("Performance.enable");
      await cdp.send("Profiler.enable");
      await cdp.send("HeapProfiler.enable");
      const errors = [], pending = new Set(), responses = [], captures = [];
      let requests = 0, sequence = 0;
      page.on("pageerror", error => errors.push(error.message));
      page.on("request", request => {
        if (request.url().includes("/api/")) { pending.add(request); requests++; sequence++; }
      });
      const finished = request => { pending.delete(request); sequence++; };
      page.on("requestfinished", finished);
      page.on("requestfailed", finished);
      if (options.fixtures) {
        await page.route("**/api/**", async route => {
          const key = requestKey(route.request());
          if (!fixtures[key]) {
            errors.push(`缺少固定响应：${key}`);
            await route.fulfill({ status: 500, json: { detail: "性能测试缺少固定响应" } });
            return;
          }
          await route.fulfill({ status: fixtures[key].status, json: fixtures[key].body });
        });
      }
      page.on("response", response => {
        if (!response.url().includes("/api/")) return;
        const capture = response.json().then(body => {
          const key = requestKey(response.request());
          responses.push({ key, status: response.status(), hash: hash(body) });
          if (options.record) fixtures[key] = { status: response.status(), body };
        }).catch(error => { if (!response.request().failure()) errors.push(`无法读取 ${response.url()}: ${error.message}`); });
        captures.push(capture);
      });
      const settle = async () => {
        // 覆盖 220ms 的范围防抖，并等待连续两个观察窗口无新业务请求。
        let previous = -1, stable = 0;
        for (let n = 0; n < 100 && stable < 2; n++) {
          await page.waitForTimeout(250);
          stable = pending.size === 0 && sequence === previous ? stable + 1 : 0;
          previous = sequence;
        }
        if (pending.size || stable < 2) throw new Error(`业务请求尚未稳定，未完成请求 ${pending.size} 个`);
        await page.evaluate(() => document.fonts.ready);
      };
      const snapshot = async name => {
        await settle();
        const value = await page.evaluate(() => {
          const selectors = [".kline-command-card", ".kline-chart-frame-terminal", ".kline-period-comparison", ".kline-kpi-range", ".kline-kpi-item", ".kline-dca-summary > div", ".dca-research-panel:not([hidden])"];
          const layout = Object.fromEntries(selectors.map(selector => [selector, Array.from(document.querySelectorAll(selector)).filter(node => node.getClientRects().length).map(node => {
            const { x, y, width, height } = node.getBoundingClientRect();
            return { x, y, width, height };
          })]));
          const text = Array.from(document.querySelectorAll(".kline-side-panel-signal-overview, .kline-side-panel-dca, .dca-research-panel:not([hidden])")).filter(node => node.getClientRects().length).map(node => node.innerText);
          const markers = Array.from(document.querySelectorAll(".kline-signal-marker")).map(node => ({ id: node.getAttribute("data-marker-id"), title: node.querySelector("title")?.textContent, html: node.innerHTML }));
          const overlays = Array.from(document.querySelectorAll(".kline-backend-price-overlay-line")).map(node => ({ color: node.getAttribute("stroke"), path: node.getAttribute("d") }));
          const bars = document.querySelector('[data-testid="kline-primary-chart"]');
          return { layout, text, markers, overlays, bars: bars ? { ...bars.dataset } : null };
        });
        await page.mouse.move(5, 5);
        await page.screenshot({ path: path.join(output, `${sample}-${name}.png`), animations: "disabled", caret: "hide" });
        return value;
      };
      const started = performance.now();
      await page.goto(`${options.baseUrl}/market-data/kline?benchmark_symbol=510300.SS&symbol=510300.SS&interval=1d&signal_key=ema_cross_20_100`);
      await expect(page.getByTestId("kline-primary-chart").locator("canvas").first()).toBeVisible();
      await expect(page.getByRole("group", { name: "常规定投年化收益率", exact: true })).not.toContainText("计算中");
      await settle();
      const readyMs = performance.now() - started;
      const states = { initial: await snapshot("initial") };
      for (const [name, label] of [["year", "一年"], ["decade", "十年"]]) {
        await page.getByRole("button", { name: "时间范围", exact: true }).click();
        await page.getByRole("menuitem", { name: label, exact: true }).click();
        states[name] = await snapshot(name);
      }
      await page.getByRole("combobox", { name: "指标选择", exact: true }).click();
      await page.getByRole("option", { name: "趋势", exact: true }).click();
      states.trend = await snapshot("trend");
      const metrics = async () => Object.fromEntries((await cdp.send("Performance.getMetrics")).metrics.map(item => [item.name, item.value]));
      const before = await metrics();
      await cdp.send("Profiler.start");
      const box = await page.getByTestId("kline-primary-chart").boundingBox();
      const interactionStarted = performance.now();
      for (let i = 0; i < 120; i++) await page.mouse.move(box.x + 50 + (box.width - 130) * (i % 40) / 39, box.y + box.height * .6);
      await page.mouse.move(5, 5);
      for (let i = 0; i < 8; i++) {
        await page.getByRole("button", { name: "放大", exact: true }).click();
        await page.getByRole("button", { name: "缩小", exact: true }).click();
      }
      await settle();
      const interactionMs = performance.now() - interactionStarted;
      const profile = (await cdp.send("Profiler.stop")).profile;
      fs.writeFileSync(path.join(output, `${sample}-interaction.cpuprofile`), JSON.stringify(profile));
      const after = await metrics();
      await cdp.send("HeapProfiler.collectGarbage");
      const retainedHeapBytes = (await metrics()).JSHeapUsedSize;
      await page.getByRole("button", { name: "查看常规定投收益与执行明细", exact: true }).click();
      await expect(page.locator(".dca-research-panel")).toBeVisible();
      states.details = await snapshot("details");
      await page.keyboard.press("Escape");
      await page.setViewportSize({ width: 390, height: 1000 });
      await page.getByRole("button", { name: "展开数据面板", exact: true }).click();
      states.mobile = await snapshot("mobile");
      await Promise.all(captures);
      const result = { readyMs, interactionMs, scriptMs: (after.ScriptDuration - before.ScriptDuration) * 1000,
        taskMs: (after.TaskDuration - before.TaskDuration) * 1000, heapBytes: after.JSHeapUsedSize, retainedHeapBytes,
        requests, responses, states, errors };
      report.samples.push(result);
      if (errors.length) report.differences.push({ sample, errors });
      if (baseline) {
        const expected = baseline.samples[0];
        for (const [name, state] of Object.entries(states)) {
          // 路径的全历史点可以裁剪；像素一致性另以 PNG 比较验证。
          for (const key of ["layout", "text", "bars", "markers"]) {
            if (hash(state[key]) !== hash(expected.states[name][key])) report.differences.push({ sample, state: name, field: key });
          }
        }
        const expectedResponses = new Map(expected.responses.map(item => [item.key, item.hash]));
        for (const response of responses) if (expectedResponses.has(response.key) && expectedResponses.get(response.key) !== response.hash) report.differences.push({ sample, api: response.key });
      }
      console.log(JSON.stringify({ sample, readyMs, interactionMs, scriptMs: result.scriptMs, taskMs: result.taskMs, requests, errors }, null, 2));
      await context.close();
    }
  } finally {
    await browser.close();
    if (options.record) { fs.mkdirSync(path.dirname(path.resolve(options.record)), { recursive: true }); fs.writeFileSync(options.record, JSON.stringify(fixtures)); }
    report.medians = Object.fromEntries(["readyMs", "interactionMs", "scriptMs", "taskMs", "heapBytes", "retainedHeapBytes"].map(key => [key, median(report.samples.map(item => item[key]))]));
    fs.writeFileSync(path.join(output, "results.json"), JSON.stringify(report, null, 2));
  }
  if (report.differences.length) throw new Error(`结果不一致：${JSON.stringify(report.differences)}`);
}
main().catch(error => { console.error(error); process.exitCode = 1; });
