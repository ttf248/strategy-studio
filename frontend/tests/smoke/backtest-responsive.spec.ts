import { expect, test, type Locator } from "@playwright/test";
import { mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { mockWorkbenchSnapshot, registerWorkbenchMocks, type WorkbenchJob } from "./workbench-fixtures";

const statuses = ["succeeded", "failed", "cancelled", "running", "cancel_requested", "queued"];
const jobs: WorkbenchJob[] = Array.from({ length: 30 }, (_, index) => ({
  id: index + 1, status: statuses[index % statuses.length], job_type: "backtest",
  request_payload: { symbol: "SPY", interval: "1d", strategy_kind: "dca" },
  progress_pct: index % statuses.length >= 3 ? 50 : 100,
  runtime_details: { elapsed_seconds: 90, stage_label: "布局验证" },
  submitted_at: "2026-01-01 00:00:00+00:00", started_at: "", completed_at: "",
  error_message: index % statuses.length === 1 ? "样本任务失败" : "",
  reports: index % statuses.length === 0 ? [{ id: 7, report_name: "布局样本", strategy_kind: "dca", interval: "1d", backtest_mode: "strategy", signal_key: "" }] : [],
}));

for (const width of [320, 390, 768, 1600]) {
  for (const mode of ["grid", "dca", "long-signal"]) {
    test(`回测 ${mode} ${width}px 表格局部滚动且任务操作可达`, async ({ page }) => {
      await page.setViewportSize({ width, height: 1000 });
      await page.clock.setFixedTime(new Date("2026-10-26T00:00:00Z"));
      const visibleJobs = mode === "long-signal" ? jobs.map(job => ({
        ...job, request_payload: { ...job.request_payload, symbol: "LONG_SYMBOL_".repeat(5), backtest_mode: "signal", signal_key: "long_signal_".repeat(5) },
        error_message: job.error_message ? "TracebackToken_".repeat(12) : "",
      })) : jobs;
      const snapshot = mockWorkbenchSnapshot({ jobs: visibleJobs });
      snapshot.backtest_summary.total_count = jobs.length;
      snapshot.backtest_summary.active_count = 15;
      snapshot.backtest_summary.status_counts = statuses.map(key => ({ key, count: 5 }));
      snapshot.header_summary.backtests = snapshot.backtest_summary;
      await registerWorkbenchMocks(page, () => snapshot);
      const errors: string[] = [];
      const requests = new Set<string>();
      const states: Record<string, unknown> = {};
      page.on("pageerror", error => errors.push(error.message));
      page.on("request", request => {
        const url = new URL(request.url());
        if (!url.pathname.startsWith("/api/")) return;
        requests.add(`${request.method()} ${url.pathname}${url.search}`);
        if (request.method() !== "GET") errors.push(`意外写入 ${request.method()} ${url.pathname}`);
      });
      const capture = async (name: string) => {
        await page.locator("h1").click();
        await page.mouse.move(0, 0);
        await page.evaluate(() => document.fonts.ready);
        states[name] = await page.locator("main").evaluate(node => ({
          viewport: innerWidth, bodyWidth: document.body.scrollWidth, documentWidth: document.documentElement.scrollWidth,
          text: (node as HTMLElement).innerText,
          links: [...node.querySelectorAll("a")].map(link => [link.innerText, link.getAttribute("href")]),
          buttons: [...node.querySelectorAll("button")].filter(button => button.getClientRects().length).map(button => [button.innerText, button.disabled]),
          scrollPositions: [...node.querySelectorAll(".table-clean-wrapper, .bt-jobs-table-wrap")].map(element => ({ className: element.className, left: element.scrollLeft })),
          boxes: [...node.querySelectorAll("section, article, aside")].filter(element => element.getClientRects().length).map(element => {
            const { x, y, width, height } = element.getBoundingClientRect();
            return { className: element.className, x, y, width, height };
          }),
        }));
        expect.soft((states[name] as { scrollPositions: Array<{ left: number }> }).scrollPositions.every(position => position.left === 0), "采集时表格应回到最左侧").toBeTruthy();
        const directory = process.env.BACKTEST_RESPONSIVE_CAPTURE_DIR;
        if (directory) {
          mkdirSync(directory, { recursive: true });
          const image = await page.screenshot({ path: join(directory, `${width}-${mode}-${name}.png`), fullPage: true, animations: "disabled" });
          expect.soft(image.readUInt32BE(16), "完整截图应与屏幕等宽").toBe(width);
        }
      };
      const assertFits = async () => {
        const sizes = await page.evaluate(() => ({ viewport: innerWidth, body: document.body.scrollWidth, root: document.documentElement.scrollWidth }));
        expect.soft(sizes.body, "页面内容不应被全局 hidden 截掉").toBeLessThanOrEqual(sizes.viewport + 1);
        expect.soft(sizes.root).toBeLessThanOrEqual(sizes.viewport + 1);
      };
      const checkHorizontalScroll = async (wrapper: Locator, lastHeader: Locator) => {
        const dimensions = await wrapper.evaluate(element => ({ width: element.clientWidth, content: element.scrollWidth, overflow: getComputedStyle(element).overflowX }));
        if (dimensions.content > dimensions.width + 1) {
          expect.soft(dimensions.overflow).toMatch(/^(auto|scroll)$/);
          await wrapper.evaluate(element => element.scrollIntoView({ block: "start", inline: "nearest" }));
          await wrapper.focus();
          await expect.soft(wrapper).toBeFocused({ timeout: 2000 });
          await page.keyboard.press("ArrowRight");
          await expect.configure({ soft: true }).poll(() => wrapper.evaluate(element => element.scrollLeft), { timeout: 2000 }).toBeGreaterThan(0);
          // 原生方向键滚动会继续插值；先等连续三帧稳定，再验证右侧列及复位。
          await wrapper.evaluate(async element => {
            let previous = element.scrollLeft;
            let stableFrames = 0;
            for (let frame = 0; frame < 60 && stableFrames < 3; frame++) {
              await new Promise<void>(resolve => requestAnimationFrame(() => resolve()));
              const current = element.scrollLeft;
              stableFrames = current === previous ? stableFrames + 1 : 0;
              previous = current;
            }
          });
          await wrapper.evaluate(element => { element.scrollLeft = element.scrollWidth; });
          await expect.soft(lastHeader).toBeInViewport({ timeout: 2000 });
          await wrapper.evaluate(element => { element.scrollLeft = 0; });
        }
        await assertFits();
      };
      await page.goto(mode === "dca" ? "/backtests?symbol=SPY&interval=1d&strategy_kind=dca&template_id=8" : "/backtests");
      const preview = page.locator(".bt-batch-board");
      await expect(preview.locator("tbody tr")).toHaveCount(4);
      const records = page.getByRole("region", { name: "运行记录", exact: true });
      await expect(records.locator(".bt-job-card")).toHaveCount(6);
      await page.waitForTimeout(1800);
      await assertFits();
      await checkHorizontalScroll(preview.locator(".table-clean-wrapper"), preview.locator("th").last());
      await capture("overview");

      await records.getByRole("button", { name: /展开完整记录/ }).click();
      const table = records.locator(".bt-jobs-table-wrap");
      const rows = table.locator("tbody tr.ant-table-row");
      await expect(rows).toHaveCount(10);
      await checkHorizontalScroll(table, table.locator("th").last());
      await expect(rows.first().locator("td").first()).toHaveText("#30");
      await expect(rows.first().getByRole("button", { name: /取\s*消$/ })).toBeEnabled();
      await expect(rows.first().getByRole("button", { name: /重\s*跑$/ })).toBeDisabled();
      await capture("expanded");

      await table.locator('.ant-pagination-item[title="2"]').click();
      await expect(rows.first().locator("td").first()).toHaveText("#20");
      await expect(rows.first().getByRole("button", { name: /重\s*跑$/ })).toBeEnabled();
      await expect(rows.first().getByRole("button", { name: /取\s*消$/ })).toBeDisabled();
      await rows.first().getByRole("button", { name: "删除任务 #20", exact: true }).click();
      const popup = page.locator(".ant-popconfirm:visible");
      await expect(popup).toContainText("删除任务 #20");
      await expect(popup).toHaveCSS("opacity", "1");
      await expect(popup).not.toHaveClass(/ant-zoom-big-(appear|enter|leave)/);
      await popup.getByRole("button", { name: /^取\s*消$/ }).click();
      await expect(popup).toBeHidden();
      await assertFits();
      await table.evaluate(element => { element.scrollLeft = 0; });
      await capture("page-two");
      expect(errors).toEqual([]);
      const directory = process.env.BACKTEST_RESPONSIVE_CAPTURE_DIR;
      if (directory) writeFileSync(join(directory, `${width}-${mode}-states.json`), JSON.stringify({ states, requests: [...requests].sort() }, null, 2));
    });
  }
}
