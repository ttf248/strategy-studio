// 用任务读取前后的完整响应驱动生产页面，核对卡片、表格、过滤与删除预览。
require("./register-unit-tests.cjs");
const fs = require("node:fs");
const path = require("node:path");
const assert = require("node:assert/strict");
const { chromium, expect } = require("@playwright/test");
const { mockWorkbenchSnapshot, registerWorkbenchMocks } = require("../tests/smoke/workbench-fixtures.ts");

async function main() {
  const args = { "--base-url": "http://127.0.0.1:3000", "--case": "typical" };
  for (let i = 2; i < process.argv.length; i += 2) {
    assert(["--base-url", "--responses", "--case", "--output", "--compare"].includes(process.argv[i]) && process.argv[i + 1], "未知或不完整的参数");
    args[process.argv[i]] = process.argv[i + 1];
  }
  assert(args["--responses"] && args["--output"] && ["typical", "empty", "queued-tail"].includes(args["--case"]), "需要 responses、output 和有效 case");
  const jobs = JSON.parse(fs.readFileSync(args["--responses"], "utf8")).cases[args["--case"]].result;
  const snapshot = mockWorkbenchSnapshot();
  snapshot.jobs = jobs;
  snapshot.backtest_summary.total_count = jobs.length;
  snapshot.backtest_summary.active_count = jobs.filter(job => ["queued", "running", "cancel_requested"].includes(job.status)).length;
  snapshot.backtest_summary.status_counts = [...new Set(jobs.map(job => job.status))].map(key => ({ key, count: jobs.filter(job => job.status === key).length }));
  snapshot.header_summary.backtests = snapshot.backtest_summary;
  const activeCount = snapshot.backtest_summary.active_count;
  const completedCount = jobs.filter(job => job.status === "succeeded").length;
  const failedCount = jobs.filter(job => ["failed", "cancelled"].includes(job.status)).length;
  const output = path.resolve(args["--output"]);
  fs.mkdirSync(output, { recursive: true });
  const states = {};
  const browser = await chromium.launch({ headless: true });
  try {
    for (const width of [390, 1600]) {
      for (const routePath of args["--case"] === "empty" ? ["/backtests"] : ["/backtests", "/", "/dashboard"]) {
        const context = await browser.newContext({ viewport: { width, height: 1000 }, reducedMotion: "reduce" });
        const page = await context.newPage();
        const errors = [];
        const requests = new Set();
        page.on("pageerror", error => errors.push(error.message));
        page.on("request", request => {
          const url = new URL(request.url());
          if (url.pathname.startsWith("/api/")) {
            requests.add(`${request.method()} ${url.pathname}${url.search}`);
            // 壳层资金快照用 POST 传入报告 ID，由既有 fixture 拦截；任务写入均禁止。
            if (request.method() !== "GET" && !(request.method() === "POST" && url.pathname === "/api/principal/portfolio/snapshot")) {
              errors.push(`意外写入：${request.method()} ${url.pathname}`);
            }
          }
        });
        await page.clock.setFixedTime(new Date("2026-10-26T00:00:00Z"));
        await page.route("**/api/**", async route => {
          errors.push(`未覆盖的请求：${route.request().url()}`);
          await route.fulfill({ status: 501, json: { detail: "验证请求未覆盖" } });
        });
        await registerWorkbenchMocks(page, () => snapshot);
        const capture = async name => {
          await page.evaluate(() => document.fonts.ready);
          await page.mouse.move(0, 0);
          const key = `${width}-${routePath.replaceAll("/", "") || "home"}-${name}`;
          states[key] = await page.locator("main").evaluate(node => ({
            text: node.innerText,
            links: [...node.querySelectorAll("a")].map(link => [link.innerText, link.getAttribute("href")]),
            buttons: [...node.querySelectorAll("button")].filter(button => button.getClientRects().length).map(button => [button.innerText, button.disabled]),
            boxes: [...node.querySelectorAll("section, article, aside")].filter(element => element.getClientRects().length).map(element => {
              const { x, y, width, height } = element.getBoundingClientRect();
              return { className: element.className, x, y, width, height };
            }),
          }));
          await page.screenshot({ path: path.join(output, `${key}.png`), animations: "disabled", fullPage: true });
        };
        await page.goto(`${args["--base-url"]}${routePath}`);
        if (routePath === "/backtests") {
          const records = page.getByRole("region", { name: "运行记录", exact: true });
          await expect(records).toBeVisible();
          if (!jobs.length) await expect(records.getByText("还没有回测任务", { exact: true })).toBeVisible();
          else await expect(records.locator(".bt-job-card")).toHaveCount([activeCount, completedCount, failedCount].reduce((sum, count) => sum + Math.min(2, count), 0));
          // 顶栏延迟快照与进度动画完成后再比较。
          await page.waitForTimeout(1800);
          await capture("overview");
          if (jobs.length) {
            const tabs = records.getByRole("tablist", { name: "任务状态过滤" });
            for (const [label, count] of [["运行中", Math.min(2, activeCount)], ["已完成", Math.min(2, completedCount)], ["失败", Math.min(2, failedCount)]]) {
              await tabs.getByRole("tab", { name: new RegExp(`^${label}`) }).click();
              await expect(records.locator(".bt-job-card")).toHaveCount(count);
              await capture(label);
            }
            await tabs.getByRole("tab", { name: /^全部/ }).click();
            await records.getByRole("button", { name: /展开完整记录/ }).click();
            const rows = records.locator("tbody tr.ant-table-row");
            await expect(rows).toHaveCount(10);
            const firstJobs = [...jobs].sort((a, b) => b.id - a.id).slice(0, 10);
            for (let i = 0; i < firstJobs.length; i++) {
              await expect(rows.nth(i).locator("td").first()).toHaveText(`#${firstJobs[i].id}`);
              const cancel = rows.nth(i).getByRole("button", { name: /取\s*消$/ });
              const retry = rows.nth(i).getByRole("button", { name: /重\s*跑$/ });
              if (["queued", "running"].includes(firstJobs[i].status)) await expect(cancel).toBeEnabled();
              else await expect(cancel).toBeDisabled();
              if (["failed", "cancelled"].includes(firstJobs[i].status)) await expect(retry).toBeEnabled();
              else await expect(retry).toBeDisabled();
            }
            await capture("expanded");
            await records.getByRole("button", { name: /一键删除$/ }).click();
            const popup = page.locator(".ant-popconfirm:visible");
            await expect(popup).toBeVisible();
            await expect(popup).toHaveCSS("opacity", "1");
            await expect(popup).not.toHaveClass(/ant-zoom-big-(appear|enter|leave)/);
            await expect(popup).toContainText("关联报告会一并删除");
            await capture("delete-preview");
            await popup.getByRole("button", { name: /^取\s*消$/ }).click();
            await expect(popup).toBeHidden();
          }
        } else {
          await expect(page.getByRole("region", { name: "工作台决策板", exact: true })).toBeVisible();
          // 初始骨架也有刷新入口；必须等完整工作台渲染后再操作、采集。
          await expect(page.getByRole("region", { name: "工作台详情", exact: true })).toBeVisible();
          await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
          await page.getByRole("button", { name: "刷新工作台快照", exact: true }).click();
          await expect(page.getByRole("region", { name: "工作台详情", exact: true })).toBeVisible();
          await expect(page.getByRole("region", { name: "快速开始", exact: true })).toHaveCount(0);
          await page.waitForTimeout(1800);
          await capture("overview");
        }
        assert.deepEqual(errors, []);
        states[`${width}-${routePath}-requests`] = [...requests].sort();
        await context.close();
      }
    }
  } finally { await browser.close(); }
  fs.writeFileSync(path.join(output, "states.json"), JSON.stringify(states, null, 2));
  if (args["--compare"]) assert.deepEqual(states, JSON.parse(fs.readFileSync(path.join(args["--compare"], "states.json"), "utf8")));
  console.log(JSON.stringify({ screenshots: Object.keys(states).filter(key => !key.endsWith("-requests")).length, differences: 0 }));
}
main().catch(error => { console.error(error); process.exitCode = 1; });
