import { expect, test } from "@playwright/test";
import { mockWorkbenchSnapshot, registerWorkbenchMocks } from "./workbench-fixtures";

async function confirmDelete(page: import("@playwright/test").Page) {
  const popconfirm = page.locator(".ant-popconfirm").last();
  await expect(popconfirm).toBeVisible();
  await popconfirm.getByRole("button", { name: /删\s*除|全部删除|强制停止/ }).click();
}

test("工作台报告删除会发出 DELETE /api/reports/:id", async ({ page }) => {
  await registerWorkbenchMocks(page);
  await page.route("**/api/reports/7", async (route) => {
    if (route.request().method() === "DELETE") {
      await route.fulfill({ json: { report_id: 7, job_id: 3, deleted: true, status: "deleted" } });
      return;
    }
    await route.fallback();
  });

  await page.goto("/reports");
  await page.getByRole("button", { name: "删除报告 #7" }).click();
  const requestPromise = page.waitForRequest((request) => request.method() === "DELETE" && new URL(request.url()).pathname === "/api/reports/7");
  await confirmDelete(page);
  expect(new URL((await requestPromise).url()).pathname).toBe("/api/reports/7");
});

test("工作台回测任务删除会发出 DELETE /api/backtests/:id", async ({ page }) => {
  await registerWorkbenchMocks(page, () => {
    const snapshot = mockWorkbenchSnapshot();
    const job = {
      id: 11,
      status: "succeeded",
      job_type: "backtest",
      request_payload: { symbol: "1810.HK", interval: "15m", strategy_kind: "grid" },
      progress_pct: 100,
      runtime_details: { stage_label: "结果已生成" },
      submitted_at: "2026-06-12 01:00:00+08:00",
      started_at: "2026-06-12 01:01:00+08:00",
      completed_at: "2026-06-12 01:10:00+08:00",
      error_message: "",
      reports: [{ id: 7, report_name: "grid-report", strategy_kind: "grid", interval: "15m" }],
    };
    return {
      ...snapshot,
      jobs: [job],
      backtest_summary: { ...snapshot.backtest_summary, total_count: 1, completed_count: 1 },
    };
  });
  await page.route("**/api/backtests/11", async (route) => {
    if (route.request().method() === "DELETE") {
      await route.fulfill({ json: { job_id: 11, deleted: true, deleted_report_count: 1, status: "deleted" } });
      return;
    }
    await route.fallback();
  });

  await page.goto("/backtests");
  await page.getByRole("button", { name: "删除任务 #11" }).last().click();
  const requestPromise = page.waitForRequest((request) => request.method() === "DELETE" && new URL(request.url()).pathname === "/api/backtests/11");
  await confirmDelete(page);
  expect(new URL((await requestPromise).url()).pathname).toBe("/api/backtests/11");
});

test("工作台导入任务删除和批量删除会调用任务清理接口", async ({ page }) => {
  const concurrentMessageWarnings: string[] = [];
  page.on("console", (entry) => {
    if (entry.text().includes("You are calling notice in render")) {
      concurrentMessageWarnings.push(entry.text());
    }
  });

  await registerWorkbenchMocks(page, () => {
    const snapshot = mockWorkbenchSnapshot();
    const ingestionJob = {
      id: 32,
      provider_key: "yahoo",
      provider_name: "Yahoo Finance",
      job_type: "yahoo_request",
      status: "cancel_requested",
      targets_total: 1,
      targets_completed: 0,
      rows_inserted: 0,
      rows_updated: 0,
      error_count: 0,
      requested_at: "2026-06-12 01:00:00+08:00",
      completed_at: "",
      error_message: "用户请求取消任务。",
      target_symbol: "1810.HK",
      target_symbol_set: "",
      interval: "1d",
      requested_via: "api",
      workflow_type: "single",
      summary_json: {},
    };
    return {
      ...snapshot,
      ingestion_jobs: [ingestionJob],
      header_summary: {
        ...snapshot.header_summary,
        data: { ...snapshot.header_summary.data, active_job_count: 1 },
      },
    };
  });
  await page.route("**/api/market-data/ingestion-jobs/32?force=true", async (route) => {
    if (route.request().method() === "DELETE") {
      await route.fulfill({
        json: {
          job_id: 32,
          deleted: true,
          deleted_job_count: 1,
          deleted_item_count: 1,
          status: "deleted",
          forced: true,
        },
      });
      return;
    }
    await route.fallback();
  });
  await page.route("**/api/market-data/ingestion-jobs/bulk-delete", async (route) => {
    await route.fulfill({
      json: {
        requested_count: 1,
        deleted_count: 1,
        deleted_job_count: 1,
        deleted_item_count: 1,
        force: true,
        delete_all: true,
        status: "deleted",
        results: [],
      },
    });
  });

  await page.goto("/market-data");
  await page.getByRole("article", { name: "焦点任务" }).getByRole("button", { name: "强制停止任务 #32" }).click();
  const deleteOnePromise = page.waitForRequest((request) => request.method() === "DELETE" && new URL(request.url()).pathname === "/api/market-data/ingestion-jobs/32");
  await confirmDelete(page);
  expect(new URL((await deleteOnePromise).url()).pathname).toBe("/api/market-data/ingestion-jobs/32");

  await page.getByTitle("清空全部任务").click();
  const bulkPromise = page.waitForRequest((request) => {
    if (request.method() !== "POST" || new URL(request.url()).pathname !== "/api/market-data/ingestion-jobs/bulk-delete") return false;
    const body = request.postDataJSON() as { delete_all?: boolean; force?: boolean };
    return body.delete_all === true && body.force === true;
  });
  await confirmDelete(page);
  expect(new URL((await bulkPromise).url()).pathname).toBe("/api/market-data/ingestion-jobs/bulk-delete");
  await expect(page.getByText("已清空 1 条任务")).toBeVisible();
  expect(concurrentMessageWarnings).toEqual([]);
});
