import { expect, test } from "@playwright/test";
import { mockWorkbenchSnapshot, registerWorkbenchMocks } from "./workbench-fixtures";

test("研究工作台可以完成选样本、选模板并提交回测", async ({ page }) => {
  let submittedJob:
    | {
        id: number;
        status: string;
        job_type: string;
        request_payload: Record<string, unknown>;
        progress_pct: number;
        runtime_details: Record<string, unknown>;
        submitted_at: string;
        started_at: string;
        completed_at: string;
        error_message: string;
        reports: Array<Record<string, unknown>>;
      }
    | null = null;

  await registerWorkbenchMocks(page, () => {
    const snapshot = mockWorkbenchSnapshot();
    if (!submittedJob) return snapshot;
    return {
      ...snapshot,
      jobs: [submittedJob],
      backtest_summary: {
        ...snapshot.backtest_summary,
        total_count: 1,
        active_count: 1,
        status_counts: [{ key: "queued", count: 1 }],
      },
      header_summary: {
        ...snapshot.header_summary,
        backtests: {
          ...snapshot.header_summary.backtests,
          total_count: 1,
          active_count: 1,
          status_counts: [{ key: "queued", count: 1 }],
        },
      },
    };
  });

  await page.route("**/api/backtests", async (route) => {
    if (route.request().method() !== "POST") {
      await route.fallback();
      return;
    }
    const payload = route.request().postDataJSON() as Record<string, unknown>;
    submittedJob = {
      id: 31,
      status: "queued",
      job_type: "backtest",
      request_payload: payload,
      progress_pct: 0,
      runtime_details: { stage_label: "等待执行" },
      submitted_at: "2026-06-12 01:30:00+08:00",
      started_at: "",
      completed_at: "",
      error_message: "",
      reports: [],
    };
    await route.fulfill({ json: { job_id: 31 } });
  });

  await page.goto("/backtests?symbol=SPY&interval=1d&strategy_kind=dca&template_id=8");

  await expect(page.getByRole("tab", { name: "单标的回测" })).toBeVisible();
  await expect(page.getByRole("tab", { name: "策略回测" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "配置实验" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "运行记录" })).toBeVisible();
  await expect(page.getByRole("button", { name: "开始回测" })).toBeVisible();

  const symbolInput = page.getByPlaceholder(/搜索 1d 可回测合约/);
  await symbolInput.fill("SPY");
  await symbolInput.press("ArrowDown");
  await symbolInput.press("Enter");

  const submitRequestPromise = page.waitForRequest((request) => {
    return request.method() === "POST" && new URL(request.url()).pathname === "/api/backtests";
  });
  await page.getByRole("button", { name: "开始回测" }).click();

  const submitRequest = await submitRequestPromise;
  const submitPayload = submitRequest.postDataJSON() as {
    symbol?: string;
    interval?: string;
    strategy_kind?: string;
    template_id?: number;
    market_data_provider?: string;
    market_data_adjustment_kind?: string;
    validation_start?: string;
    commission_bps?: number;
    slippage_bps?: number;
    stop_loss_pct?: number;
    cooldown_bars?: number;
    benchmark?: string;
    left_side_policy?: string;
    force_exit_loss_pct?: number;
    parameter_space?: Record<string, unknown>;
  };
  expect(submitPayload.symbol).toBe("SPY");
  expect(submitPayload.interval).toBe("1d");
  expect(submitPayload.strategy_kind).toBe("dca");
  expect(submitPayload.template_id).toBe(8);
  expect(submitPayload.market_data_provider).toBe("yahoo");
  expect(submitPayload.market_data_adjustment_kind).toBe("raw");
  expect(submitPayload.validation_start).toBeUndefined();
  expect(submitPayload.commission_bps).toBe(1);
  expect(submitPayload.slippage_bps).toBe(0.5);
  expect(submitPayload.stop_loss_pct).toBe(0.2);
  expect(submitPayload.cooldown_bars).toBe(5);
  expect(submitPayload.benchmark).toBe("buy_hold");
  expect(submitPayload.left_side_policy).toBe("both");
  expect(submitPayload.force_exit_loss_pct).toBe(0.05);
  expect(submitPayload.parameter_space).toEqual({
    investment_amount: [5000, 10000],
    frequency: ["weekly"],
    day_rule: ["first_trading_day"],
    max_position_ratio: [0.9],
  });

  await expect(page.getByText(/任务已提交，编号 #31/)).toBeVisible();
  await expect(page.getByLabel("运行记录").getByText("任务 #31")).toBeVisible();
  await expect(page.getByText("等待执行").first()).toBeVisible();
});

test("批量回测可以按信号和最近半年提交", async ({ page }) => {
  await registerWorkbenchMocks(page);
  await page.route("**/api/market-data/signals/catalog", async (route) => {
    await route.fulfill({
      json: [{
        key: "composite_daily_signal",
        display_name: "综合日线信号",
        category: "composite",
        supported_intervals: ["1d"],
        default_parameters: { score_threshold: 2 },
        output_series: ["score"],
        event_types: ["buy", "sell"],
        description: "综合趋势与突破事件。",
        logic_summary: "多信号打分。",
        algorithm_basis: "技术指标合成。",
        usage_notes: "用于日线研究。",
        risk_notes: "需注意震荡市。",
        reference_notes: "内部口径。",
      }],
    });
  });
  await page.route("**/api/market-data/market-universe?**", async (route) => {
    await route.fulfill({
      json: {
        market: "HK",
        total_count: 2,
        freshness: { market_code: "HK", count: 2, refreshed_at: "2026-06-27T10:00:00+08:00", age_days: 0, is_stale: false },
        entries: [
          { symbol: "0700.HK", name: "腾讯控股", exchange: "HKG" },
          { symbol: "1810.HK", name: "小米集团", exchange: "HKG" },
        ],
      },
    });
  });
  await page.route("**/api/backtests/market", async (route) => {
    await route.fulfill({ json: { id: 88, runs: [{ id: 1 }, { id: 2 }] } });
  });

  await page.goto("/backtests");
  await page.getByRole("tab", { name: "批量回测" }).click();
  await expect(page.getByRole("heading", { name: "配置实验 · 批量" })).toBeVisible();
  await page.getByRole("tab", { name: "信号回测" }).click();

  const timeField = page.getByText("回测时间", { exact: true }).locator("..");
  await timeField.getByRole("combobox").click();
  await page.locator(".ant-select-dropdown:visible").getByText("最近半年", { exact: true }).click();

  const submitRequestPromise = page.waitForRequest((request) => (
    request.method() === "POST" && new URL(request.url()).pathname === "/api/backtests/market"
  ));
  await page.getByRole("button", { name: "提交批量回测" }).click();
  const payload = (await submitRequestPromise).postDataJSON() as Record<string, unknown>;

  expect(payload.backtest_mode).toBe("signal");
  expect(payload.strategy_kind).toBe("signal_event");
  expect(payload.signal_key).toBe("composite_daily_signal");
  expect(payload.entry_event_types).toEqual(["buy"]);
  expect(payload.exit_event_types).toEqual(["sell"]);
  expect(payload.interval).toBe("1d");
  expect(payload.validation_start).toMatch(/^\d{4}-\d{2}-\d{2}$/);
  expect(payload.validation_end).toMatch(/^\d{4}-\d{2}-\d{2}$/);
  const rangeDays = (
    Date.parse(`${payload.validation_end}T00:00:00Z`)
    - Date.parse(`${payload.validation_start}T00:00:00Z`)
  ) / 86_400_000;
  expect(rangeDays).toBeGreaterThanOrEqual(181);
  expect(rangeDays).toBeLessThanOrEqual(184);
});

test("报告中心重跑会把研究输入带回回测实验页", async ({ page }) => {
  await registerWorkbenchMocks(page);

  await page.goto("/reports");
  const resultsRegion = page.getByLabel("结果复盘正文");
  await expect(page.getByRole("heading", { name: "结果复盘" })).toBeVisible();
  await expect(resultsRegion).toBeVisible();

  await page.getByRole("button", { name: "按此配置重跑" }).click();

  await expect(page).toHaveURL(/\/backtests\?/);
  await expect(page.getByRole("tab", { name: "单标的回测" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "配置实验" })).toBeVisible();
  await expect(page.getByRole("button", { name: "开始回测" })).toBeVisible();
});
