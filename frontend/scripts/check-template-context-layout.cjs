// 读取前后的实际响应驱动对应前端，核对模板报告关联、操作和布局。
const fs = require("node:fs");
const path = require("node:path");
const assert = require("node:assert/strict");
const { chromium, expect } = require("@playwright/test");
const fixture = require("../tests/fixtures/template-context.json");

async function main() {
  const args = { "--base-url": "http://127.0.0.1:3000", "--case": "large" };
  for (let i = 2; i < process.argv.length; i += 2) {
    assert(["--base-url", "--phase", "--responses", "--case", "--output", "--compare"].includes(process.argv[i]) && process.argv[i + 1], "未知或不完整的参数");
    args[process.argv[i]] = process.argv[i + 1];
  }
  assert(["full", "context"].includes(args["--phase"]) && args["--responses"] && args["--output"], "必须提供 phase、responses 和 output");
  const rows = JSON.parse(fs.readFileSync(args["--responses"], "utf8")).cases[args["--case"]].result;
  const reports = args["--phase"] === "full" ? rows.map(row => ({ ...row,
    validation_net_return_pct: row.summary_metrics?.validation?.NetReturnPct ?? null })) : rows;
  const templates = [fixture.template, { ...fixture.template, id: 9002, interval: "1d", template_key: "context-grid-1d", template_name: "日线网格样本" }];
  const output = path.resolve(args["--output"]);
  fs.mkdirSync(output, { recursive: true });
  const states = {};
  const transport = {};
  const browser = await chromium.launch({ headless: true });
  try {
    for (const width of [390, 1600]) {
      const context = await browser.newContext({ viewport: { width, height: 1000 }, reducedMotion: "reduce" });
      const page = await context.newPage();
      const errors = [];
      const requests = [];
      page.on("pageerror", error => errors.push(error.message));
      await page.clock.setFixedTime(new Date("2026-10-26T00:00:00Z"));
      await page.route("**/api/**", async route => {
        const url = new URL(route.request().url());
        requests.push(`${route.request().method()} ${url.pathname}${url.search}`);
        const isReportRead = args["--phase"] === "full"
          ? url.pathname === "/api/reports" && url.search === "?limit=200"
          : url.pathname === "/api/templates/report-context" && !url.search;
        const data = url.pathname === "/api/templates" ? templates : isReportRead ? rows : undefined;
        if (data === undefined || route.request().method() !== "GET") {
          errors.push(`未覆盖的请求：${route.request().method()} ${url.pathname}${url.search}`);
          await route.fulfill({ status: 501, json: { detail: "未覆盖的验证请求" } });
        } else await route.fulfill({ json: data });
      });
      const capture = async name => {
        await page.evaluate(() => document.fonts.ready);
        await page.mouse.move(0, 0);
        states[`${width}-${name}`] = await page.locator("main").evaluate(node => ({
          text: node.innerText,
          links: Array.from(node.querySelectorAll("a")).map(link => [link.innerText, link.getAttribute("href")]),
          buttons: Array.from(node.querySelectorAll("button")).filter(button => button.getClientRects().length).map(button => [button.innerText, button.getAttribute("aria-label"), button.disabled]),
          boxes: Array.from(node.querySelectorAll(".page-hero, .template-studio-board, .ts-library-panel, .ts-detail-card, .ts-parameter-table")).map(element => {
            const { x, y, width, height } = element.getBoundingClientRect();
            return { className: element.className, x, y, width, height };
          }),
        }));
        assert(states[`${width}-${name}`].boxes.length > 5, "未采集到业务布局");
        await page.screenshot({ path: path.join(output, `0-${width}-${name}.png`), fullPage: true, animations: "disabled" });
      };
      await page.goto(`${args["--base-url"]}/templates`);
      await expect(page.getByRole("region", { name: "模板研究正文", exact: true })).toBeVisible();
      for (const template of templates) {
        const matching = reports.filter(row => row.strategy_kind === template.strategy_kind && row.interval === template.interval);
        const recent = [...matching].sort((a, b) => b.created_at.localeCompare(a.created_at)).slice(0, 4);
        const symbols = [...new Set(matching.map(row => row.symbol))].slice(0, 6);
        const card = page.locator(".ts-library-card").filter({ hasText: template.template_name });
        await card.locator(".ts-library-card-main").click();
        // 空样本也必须等到关联读取完成，不能把尚未加载误当成空目录。
        await expect.poll(() => requests.filter(request => /GET \/api\/(reports\?|templates\/report-context)/.test(request)).length).toBe(1);
        await page.waitForFunction(reportPath => window.__STRATEGY_STUDIO_API_STATS__?.byPath?.[reportPath]?.count === 1,
          args["--phase"] === "full" ? "/api/reports" : "/api/templates/report-context");
        await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
        if (recent.length) {
          await expect(card.locator(".ts-library-card-meta")).toContainText(`${matching.length} 份报告`);
          await expect(page.locator(".ts-report-row strong")).toHaveText(recent.map(row => row.report_name || `报告 #${row.id}`));
          await expect(page.locator(".ts-report-row > .tag-pill")).toHaveText(recent.map(row => `${Number(row.validation_net_return_pct ?? 0).toFixed(2)}%`));
        } else {
          await expect(page.locator(".ts-report-row")).toHaveCount(0);
          await expect(page.getByText("暂无同策略同周期的实验报告，先发起一轮回测看看效果。", { exact: true })).toBeVisible();
        }
        await expect(page.locator(".ts-symbol-card .ts-tag-row .tag-pill")).toHaveText(symbols);
        await capture(`${template.interval}-overview`);
        await card.hover();
        await card.getByRole("button", { name: "删除模板", exact: true }).click();
        const popup = page.locator(".ant-popconfirm:visible");
        await expect(popup).toBeVisible();
        await expect(popup).toHaveCSS("opacity", "1");
        await expect(popup).not.toHaveClass(/ant-zoom-big-(appear|enter|leave)/);
        const preview = matching.slice(0, 5).map(row => `#${row.id} ${row.report_name || row.symbol || ""}`.trim()).join("、");
        if (matching.length) await expect(popup).toContainText(preview);
        else await expect(popup).toContainText("未发现同策略同周期的报告引用");
        await capture(`${template.interval}-delete`);
        await popup.getByRole("button", { name: /^取\s*消$/ }).click();
      }
      assert.deepEqual(errors, []);
      // 唯一变化的请求路径另存，页面状态比较保持原值。
      states[`${width}-runtime`] = { errors, reportReads: requests.filter(request => /GET \/api\/(reports\?|templates\/report-context)/.test(request)).length,
        templateReads: requests.filter(request => request === "GET /api/templates").length };
      transport[width] = requests;
      await context.close();
    }
  } finally {
    await browser.close();
  }
  fs.writeFileSync(path.join(output, "states.json"), JSON.stringify(states, null, 2));
  fs.writeFileSync(path.join(output, "requests.json"), JSON.stringify(transport, null, 2));
  if (args["--compare"]) assert.deepEqual(states, JSON.parse(fs.readFileSync(path.join(args["--compare"], "states.json"), "utf8")));
  console.log(JSON.stringify({ screenshots: 8, states: Object.keys(states).length, differences: 0 }));
}

main().catch(error => { console.error(error); process.exitCode = 1; });
