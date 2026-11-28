// 用真实只读快照的前后完整响应复核行情、回测和首页；其他接口使用固定 fixture。
require("./register-unit-tests.cjs");
const fs = require("node:fs");
const path = require("node:path");
const assert = require("node:assert/strict");
const crypto = require("node:crypto");
const { chromium, expect } = require("@playwright/test");
const { registerWorkbenchMocks } = require("../tests/smoke/workbench-fixtures.ts");
const sha = value => crypto.createHash("sha256").update(value).digest("hex");

async function main() {
  const args = { "--base-url": "http://127.0.0.1:3000" };
  for (let index = 2; index < process.argv.length; index += 2) {
    assert(["--base-url", "--responses", "--output", "--compare", "--clock"].includes(process.argv[index]) && process.argv[index + 1], "参数无效");
    args[process.argv[index]] = process.argv[index + 1];
  }
  assert(args["--responses"] && args["--output"] && args["--clock"] && Number.isFinite(Date.parse(args["--clock"])), "需要 responses、output 和有效 clock");
  const payload = JSON.parse(fs.readFileSync(args["--responses"], "utf8"));
  for (const key of ["overview", "servicePage", "compact", "full", "shell"]) assert(payload[key], `缺少 ${key}`);
  fs.mkdirSync(args["--output"], { recursive: true });
  const browser = await chromium.launch();
  const records = {};
  try {
    for (const width of [1600, 390]) {
      for (const routePath of ["/market-data", "/backtests", "/", "/dashboard"]) {
        const context = await browser.newContext({ baseURL: args["--base-url"], viewport: { width, height: 1000 }, reducedMotion: "reduce" });
        try {
          const page = await context.newPage();
          const errors = [], pending = [], responses = {}, counts = {}, states = {}, rawInputNames = {};
          page.on("pageerror", error => errors.push(error.message));
          page.on("console", message => { if (message.type() === "error") errors.push(message.text()); });
          page.on("response", response => {
            const url = new URL(response.url());
            if (!url.pathname.startsWith("/api/")) return;
            const key = `${response.request().method()} ${url.pathname}${url.search}`;
            counts[key] = (counts[key] ?? 0) + 1;
            pending.push(response.body().then(body => {
              responses[key] ??= [];
              responses[key].push({ status: response.status(), bytes: body.length, sha256: sha(body) });
            }).catch(error => errors.push(error.message)));
          });
          await page.clock.setFixedTime(new Date(args["--clock"]));
          await page.route("**/api/**", route => { errors.push(`未覆盖接口：${route.request().url()}`); return route.fulfill({ status: 501, json: { detail: "uncovered fixture" } }); });
          await registerWorkbenchMocks(page, () => payload.full);
          await page.route("**/api/workbench/snapshot**", route => route.fulfill({ json: new URL(route.request().url()).searchParams.get("compact") === "true" ? payload.compact : payload.full }));
          await page.route("**/api/dashboard/snapshot**", route => route.fulfill({ json: payload.shell }));
          await page.route("**/api/market-data/page-summary", route => route.fulfill({ json: payload.servicePage }));
          await page.route("**/api/market-data/overview", route => route.fulfill({ json: payload.overview }));
          await page.route("**/api/market-data/coverages", route => route.fulfill({ json: payload.servicePage.coverages }));
          const capture = async name => {
            await page.mouse.move(0, 0);
            await page.waitForTimeout(250);
            await page.evaluate(async () => {
              await document.fonts.ready;
              for (let attempt = 0; attempt < 10; attempt++) {
                await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
                const animations = [...document.querySelectorAll(".ant-segmented")].flatMap(node => node.getAnimations({ subtree: true })).filter(animation => animation.playState === "running" || animation.pending);
                if (!animations.length) return;
                await Promise.all(animations.map(animation => animation.finished));
              }
              throw new Error("同步模式过渡尚未结束");
            });
            const value = await page.locator("main.app-main-v2").evaluate(node => {
              const fields = [...node.querySelectorAll("input,textarea,select")].filter(node => node.getClientRects().length), groups = new Map();
              return { state: {
                text: node.innerText,
                links: [...node.querySelectorAll("a")].map(node => [node.innerText, node.getAttribute("href")]),
                buttons: [...node.querySelectorAll("button")].filter(node => node.getClientRects().length).map(node => [node.innerText, node.disabled]),
                inputs: fields.map(node => {
                  const radio = node.getAttribute("type") === "radio", rawName = node.getAttribute("name"), key = rawName ?? Symbol();
                  if (radio && !groups.has(key)) groups.set(key, groups.size);
                  return { tag: node.tagName, name: radio ? null : rawName, radioGroup: radio ? groups.get(key) : null, type: node.getAttribute("type"), placeholder: node.getAttribute("placeholder"), value: node.value, checked: "checked" in node ? node.checked : null, disabled: node.disabled, readOnly: "readOnly" in node ? node.readOnly : null };
                }),
                boxes: [...node.querySelectorAll("section,article,aside")].filter(node => node.getClientRects().length).map(node => { const box = node.getBoundingClientRect(); return { className: node.className, x: box.x, y: box.y, width: box.width, height: box.height }; }),
              }, inputNames: fields.map(node => node.getAttribute("name")) };
            });
            states[name] = value.state; rawInputNames[name] = value.inputNames;
            await page.screenshot({ path: path.join(args["--output"], `${width}-${routePath.replaceAll("/", "") || "home"}-${name}.png`), fullPage: true, animations: "disabled" });
          };
          await page.goto(routePath);
          if (routePath === "/market-data") await expect(page.getByLabel("行情核心指标")).toBeVisible();
          else if (routePath === "/backtests") await expect(page.getByRole("region", { name: "回测实验正文", exact: true })).toBeVisible();
          else await expect(page.getByRole("region", { name: "工作台详情", exact: true })).toBeVisible();
          await page.waitForTimeout(3500);
          await capture("default");
          if (routePath === "/market-data") {
            for (const [label, name] of [["单合约同步", "single"], ["按市场批量同步", "market"], ["宏观全量同步", "macro"]]) {
              await page.locator(".ant-segmented-item", { hasText: label }).click();
              await capture(name);
            }
          } else if (routePath === "/backtests") {
            await page.getByRole("tab", { name: "批量回测" }).click();
            await expect(page.getByRole("heading", { name: "批量回测", exact: true })).toBeVisible();
            await capture("batch");
          }
          await Promise.all(pending);
          assert.deepEqual(errors, []);
          const signatures = Object.fromEntries(Object.entries(responses).sort().map(([key, values]) => [key, [...new Map(values.map(value => [JSON.stringify(value), value])).values()].sort((a, b) => a.sha256.localeCompare(b.sha256))]));
          records[`${width}-${routePath}`] = { states, rawInputNames, signatures, counts };
          console.log(JSON.stringify({ width, routePath, states: Object.keys(states) }));
        } finally { await context.close(); }
      }
    }
  } finally { await browser.close(); }
  if (args["--compare"]) {
    const before = JSON.parse(fs.readFileSync(path.join(args["--compare"], "states.json"), "utf8"));
    assert.deepEqual(Object.keys(before), Object.keys(records));
    for (const [key, value] of Object.entries(records)) {
      assert.deepEqual(value.states, before[key].states, `${key} 状态变化`);
      assert.deepEqual(value.signatures, before[key].signatures, `${key} 完整响应变化`);
    }
  }
  fs.writeFileSync(path.join(args["--output"], "states.json"), JSON.stringify(records, null, 2));
}
main().catch(error => { console.error(error); process.exitCode = 1; });
