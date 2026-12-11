import { expect, test, type Page } from "@playwright/test";
import { mockWorkbenchSnapshot } from "./workbench-fixtures";

function mockDashboardSnapshot() {
  return {
    stats: {
      instrument_count: 1,
      total_bars: 1800,
      by_interval: [{ interval: "15m", bar_count: 1800 }],
      backtest_instrument_count: 1,
      backtest_total_bars: 1800,
      backtest_by_interval: [{ interval: "15m", bar_count: 1800 }],
      provider_summaries: [],
      recent_ingestion_jobs: [],
      recent_sync_runs: [],
      header_summary: {
        total_symbols: 1,
        active_job_count: 0,
        market_counts: [{ key: "HK", count: 1 }],
        provider_counts: [{ key: "yahoo", count: 1 }],
        job_status_counts: [],
        job_type_counts: [],
        data_profile_counts: [{ provider_key: "yahoo", adjustment_kind: "raw", source_kind: "market_data_series", count: 1 }],
        latest_completed_at: "2026-06-12 01:00:00+08:00",
        macro_summary: {
          series_count: 6,
          point_count: 2400,
          fx_series_count: 2,
          yield_series_count: 4,
          latest_data_date: "2026-06-12 00:00:00",
          latest_ingested_at: "2026-06-12 18:40:00+08:00",
          missing_count: 0,
          stale_count: 0,
          status: "ok",
          category_counts: [{ key: "yield", count: 4 }, { key: "fx", count: 2 }],
          source_counts: [{ key: "fred", count: 2 }, { key: "yahoo", count: 2 }, { key: "chinamoney", count: 2 }],
        },
      },
    },
    jobs: [],
    ingestion_jobs: [],
    reports: [
      {
        id: 7,
        job_id: 3,
        symbol: "1810.HK",
        name: "Xiaomi",
        exchange: "HK",
        asset_type: "equity",
        interval: "15m",
        strategy_kind: "grid",
        report_name: "grid-report",
        dataset_start: "2026-01-01 00:00:00",
        dataset_end: "2026-02-01 00:00:00",
        created_at: "2026-06-12 01:15:00+08:00",
        market_data_provider: "yahoo",
        market_data_adjustment_kind: "raw",
        data_source_kind: "market_data_series",
        data_source_label: "database://market_data_series/yahoo/1810.HK/15m/raw",
        summary_metrics: {
          validation: { NetReturnPct: 8.2, MaxDrawdownPct: 3.8, ClosedTrades: 6 },
          explainability: {
            indicator_specs: ["macd(12,26,9)", "ema20"],
            uses_fx: true,
            uses_rates: true,
            macro_series_used: ["USD_CNY", "US_10Y_YIELD"],
            sample_split: { validation_start: "2026-01-15" },
          },
        },
      },
    ],
    header_summary: {
      data: {
        total_symbols: 1,
        active_job_count: 0,
        market_counts: [{ key: "HK", count: 1 }],
        provider_counts: [{ key: "yahoo", count: 1 }],
        job_status_counts: [],
        job_type_counts: [],
        data_profile_counts: [{ provider_key: "yahoo", adjustment_kind: "raw", source_kind: "market_data_series", count: 1 }],
        latest_completed_at: "2026-06-12 01:00:00+08:00",
        macro_summary: {
          series_count: 6,
          point_count: 2400,
          fx_series_count: 2,
          yield_series_count: 4,
          latest_data_date: "2026-06-12 00:00:00",
          latest_ingested_at: "2026-06-12 18:40:00+08:00",
          missing_count: 0,
          stale_count: 0,
          status: "ok",
          category_counts: [{ key: "yield", count: 4 }, { key: "fx", count: 2 }],
          source_counts: [{ key: "fred", count: 2 }, { key: "yahoo", count: 2 }, { key: "chinamoney", count: 2 }],
        },
      },
      backtests: {
        total_count: 1,
        active_count: 0,
        completed_count: 1,
        failed_count: 0,
        status_counts: [{ key: "succeeded", count: 1 }],
        type_counts: [{ key: "backtest", count: 1 }],
        market_counts: [{ key: "HK", count: 1 }],
        interval_counts: [{ key: "15m", count: 1 }],
        strategy_counts: [{ key: "grid", count: 1 }],
        data_profile_counts: [{ provider_key: "yahoo", adjustment_kind: "raw", source_kind: "backtest_request", count: 1 }],
        latest_submitted_at: "2026-06-12 01:00:00+08:00",
        latest_completed_at: "2026-06-12 01:10:00+08:00",
        latest_failed_at: "",
      },
      reports: {
        total_count: 2,
        positive_count: 2,
        market_counts: [{ key: "HK", count: 2 }],
        asset_type_counts: [{ key: "equity", count: 2 }],
        interval_counts: [{ key: "15m", count: 2 }],
        strategy_counts: [{ key: "grid", count: 2 }],
        data_profile_counts: [{ provider_key: "yahoo", adjustment_kind: "raw", source_kind: "market_data_series", count: 2 }],
        latest_created_at: "2026-06-12 01:15:00+08:00",
      },
      generated_at: "2026-06-12 01:20:00+08:00",
    },
  };
}

async function registerShellMock(page: Page) {
  await page.route("**/api/dashboard/snapshot?job_limit=12&report_limit=12", async (route) => {
    await route.fulfill({ json: mockDashboardSnapshot() });
  });
}

test("报告详情可以带着当前报告进入对比区", async ({ page }) => {
  await registerShellMock(page);

  const reports = [
    {
      id: 7,
      job_id: 3,
      symbol: "1810.HK",
      name: "Xiaomi",
      exchange: "HK",
      asset_type: "equity",
      interval: "15m",
      strategy_kind: "grid",
      report_name: "grid-report",
      dataset_start: "2026-01-01 00:00:00",
      dataset_end: "2026-02-01 00:00:00",
      created_at: "2026-06-12 01:15:00+08:00",
      market_data_provider: "yahoo",
      market_data_adjustment_kind: "raw",
      data_source_kind: "market_data_series",
      data_source_label: "database://market_data_series/yahoo/1810.HK/15m/raw",
      summary_metrics: {
        validation: {
          NetReturnPct: 8.2,
          MaxDrawdownPct: 3.8,
          ClosedTrades: 6,
          FinalEquity: 108200,
          StrategyVsBuyHold: 1.5,
          BuyHoldReturnPct: 6.7,
          WinRatePct: 66.7,
        },
        explainability: {
          indicator_specs: ["macd(12,26,9)", "ema20"],
          uses_fx: true,
          uses_rates: true,
          macro_series_used: ["USD_CNY", "US_10Y_YIELD"],
          sample_split: { validation_start: "2026-01-15" },
        },
      },
    },
    {
      id: 8,
      job_id: 4,
      symbol: "1810.HK",
      name: "Xiaomi",
      exchange: "HK",
      asset_type: "equity",
      interval: "15m",
      strategy_kind: "grid",
      report_name: "grid-report-b",
      dataset_start: "2026-01-01 00:00:00",
      dataset_end: "2026-02-01 00:00:00",
      created_at: "2026-06-12 01:16:00+08:00",
      market_data_provider: "yahoo",
      market_data_adjustment_kind: "raw",
      data_source_kind: "market_data_series",
      data_source_label: "database://market_data_series/yahoo/1810.HK/15m/raw",
      summary_metrics: {
        validation: {
          NetReturnPct: 5.1,
          MaxDrawdownPct: 4.4,
          ClosedTrades: 5,
          FinalEquity: 105100,
          StrategyVsBuyHold: -1.6,
          BuyHoldReturnPct: 6.7,
          WinRatePct: 60,
        },
        explainability: {
          indicator_specs: ["ema55"],
          uses_fx: false,
          uses_rates: false,
          macro_series_used: [],
          sample_split: { validation_start: "2026-01-18" },
        },
      },
    },
  ];

  await page.route("**/api/workbench/snapshot**", async (route) => {
    const snapshot = mockWorkbenchSnapshot();
    await route.fulfill({
      json: {
        ...snapshot,
        reports,
        report_summary: {
          ...snapshot.report_summary,
          total_count: 2,
          positive_count: 2,
          latest_created_at: "2026-06-12 01:16:00+08:00",
        },
        header_summary: {
          ...snapshot.header_summary,
          reports: {
            ...snapshot.header_summary.reports,
            total_count: 2,
            positive_count: 2,
            latest_created_at: "2026-06-12 01:16:00+08:00",
          },
        },
      },
    });
  });

  await page.route("**/api/reports?limit=200", async (route) => {
    await route.fulfill({ json: reports });
  });
  await page.route("**/api/reports/summary", async (route) => {
    await route.fulfill({
      json: {
        total_count: 2,
        positive_count: 2,
        market_counts: [{ key: "HK", count: 2 }],
        asset_type_counts: [{ key: "equity", count: 2 }],
        interval_counts: [{ key: "15m", count: 2 }],
        strategy_counts: [{ key: "grid", count: 2 }],
        data_profile_counts: [{ provider_key: "yahoo", adjustment_kind: "raw", source_kind: "market_data_series", count: 2 }],
        latest_created_at: "2026-06-12 01:16:00+08:00",
      },
    });
  });
  await page.route("**/api/reports/7", async (route) => {
    await route.fulfill({
      json: {
        ...reports[0],
        parameters: {
          total_capital: 100000,
          max_position_ratio: 0.5,
          commission_bps: 2,
          slippage_bps: 1,
          take_profit_pct: 0.05,
          stop_loss_pct: 0.03,
          template_id: 5,
        },
        artifacts: {
          template_snapshot: {
            id: 5,
            template_name: "港股 15m 网格默认模板",
            description: "适合港股 15m 的默认研究模板",
          },
        },
        equity_curve: [
          { curve_time: "2026-01-02 09:45:00", equity: 100000, drawdown_pct: 0, return_pct: 0 },
          { curve_time: "2026-01-15 14:30:00", equity: 104500, drawdown_pct: -1.2, return_pct: 4.5 },
          { curve_time: "2026-02-01 15:45:00", equity: 108200, drawdown_pct: -0.8, return_pct: 8.2 },
        ],
        trades: [
          {
            TradeTime: "2026-01-05 10:00:00",
            Side: "buy",
            Price: 31.2,
            Units: 1000,
          },
        ],
        events: [
          {
            EventTime: "2026-01-05 09:45:00",
            EventType: "grid_sell",
            Price: 31.2,
          },
        ],
      },
    });
  });

  await page.goto("/reports/7");

  const detailResearchInputCard = page.locator("section").filter({ has: page.getByRole("heading", { name: "研究输入" }) }).first();

  await expect(page.getByRole("heading", { name: "回测报告 #7 · 港股 · 1810.HK" })).toBeVisible();
  await expect(page.getByLabel("报告复盘动作")).toBeVisible();
  await expect(page.getByRole("heading", { name: "复盘动作" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "研究输入" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "研究回看" })).toBeVisible();
  await expect(detailResearchInputCard).toContainText("美元兑人民币");
  await expect(detailResearchInputCard).toContainText("MACD(12,26,9) / EMA20");
  await expect(detailResearchInputCard).toContainText("2026-01-15");
  await expect(page.getByLabel("研究层状态")).toContainText("价格样本");
  await expect(page.getByLabel("研究层状态")).toContainText("指标派生");
  await expect(page.getByLabel("研究层状态")).toContainText("宏观环境");
  await expect(page.getByLabel("研究层状态")).toContainText("1810.HK · 15m");
  await expect(page.getByLabel("研究层状态")).toContainText("2 组已记录");
  await expect(page.getByLabel("报告复盘动作").getByRole("link", { name: "回到联立观察" })).toBeVisible();
  const researchReviewRegion = page.getByLabel("研究回看");
  await expect(researchReviewRegion.getByRole("link", { name: "回到价格结构" })).toHaveAttribute("href", /\/market-data\/kline\?symbol=1810\.HK&interval=15m/);
  await expect(researchReviewRegion.getByRole("link", { name: "回到宏观环境" })).toHaveAttribute("href", /\/market-data\/kline\?view=macro&macro=USD_CNY%2CUS_10Y_YIELD/);
  await expect(researchReviewRegion.getByRole("link", { name: "回到联立观察" })).toHaveAttribute("href", /\/market-data\/kline\?symbol=1810\.HK&interval=15m&view=overlay&macro=USD_CNY%2CUS_10Y_YIELD/);
  await expect(page.getByRole("link", { name: /带上最该比的结果继续判断|带入对比区继续判断/ }).first()).toBeVisible();
  await page.getByRole("link", { name: /带上最该比的结果继续判断|带入对比区继续判断/ }).first().click();

  await expect(page).toHaveURL(/\/reports\?/);
  await expect.poll(() => new URL(page.url()).searchParams.getAll("compare")).toContain("7");
  await expect.poll(() => new URL(page.url()).searchParams.get("keyword")).toBe("1810.HK");
  await expect.poll(() => new URL(page.url()).searchParams.get("interval")).toBe("15m");
  await expect(page.getByRole("heading", { name: "结果复盘" })).toBeVisible();
  await expect(page.getByLabel("结果复盘正文")).toBeVisible();
  await expect(page.getByText("对比面板")).toBeVisible();
  // 阶段 E 后对比面板默认折叠，需先展开才能看到完整对比 pills。
  await page.getByRole("button", { name: "展开" }).click();
  await expect(page.getByText(/#7 .*1810\.HK/)).toBeVisible();
});

test("结果页筛选条支持一键清空当前筛选", async ({ page }) => {
  await registerShellMock(page);

  const reports = [
    {
      id: 7,
      job_id: 3,
      symbol: "1810.HK",
      name: "Xiaomi",
      exchange: "HK",
      asset_type: "equity",
      interval: "15m",
      strategy_kind: "grid",
      report_name: "grid-report",
      dataset_start: "2026-01-01 00:00:00",
      dataset_end: "2026-02-01 00:00:00",
      created_at: "2026-06-12 01:15:00+08:00",
      market_data_provider: "yahoo",
      market_data_adjustment_kind: "raw",
      data_source_kind: "market_data_series",
      data_source_label: "database://market_data_series/yahoo/1810.HK/15m/raw",
      summary_metrics: {
        validation: {
          NetReturnPct: 8.2,
          MaxDrawdownPct: 3.8,
          ClosedTrades: 6,
          SharpeRatio: 1.2,
          WinRatePct: 66.7,
        },
        explainability: { indicator_specs: ["ema20"], uses_fx: false, uses_rates: false, macro_series_used: [] },
      },
    },
    {
      id: 8,
      job_id: 4,
      symbol: "SPY",
      name: "SPDR S&P 500 ETF",
      exchange: "US",
      asset_type: "equity",
      interval: "1d",
      strategy_kind: "dca",
      report_name: "dca-report",
      dataset_start: "2025-01-01 00:00:00",
      dataset_end: "2026-02-01 00:00:00",
      created_at: "2026-06-12 01:16:00+08:00",
      market_data_provider: "yahoo",
      market_data_adjustment_kind: "raw",
      data_source_kind: "market_data_series",
      data_source_label: "database://market_data_series/yahoo/SPY/1d/raw",
      summary_metrics: {
        validation: {
          NetReturnPct: 5.1,
          MaxDrawdownPct: 4.4,
          ClosedTrades: 5,
          SharpeRatio: 1.05,
          WinRatePct: 60,
        },
        explainability: { indicator_specs: ["macd(12,26,9)"], uses_fx: false, uses_rates: false, macro_series_used: [] },
      },
    },
  ];

  await page.route("**/api/reports?limit=200", async (route) => {
    await route.fulfill({ json: reports });
  });
  await page.route("**/api/reports/summary", async (route) => {
    await route.fulfill({
      json: {
        total_count: 2,
        positive_count: 2,
        market_counts: [{ key: "HK", count: 1 }, { key: "US", count: 1 }],
        asset_type_counts: [{ key: "equity", count: 2 }],
        interval_counts: [{ key: "15m", count: 1 }, { key: "1d", count: 1 }],
        strategy_counts: [{ key: "grid", count: 1 }, { key: "dca", count: 1 }],
        data_profile_counts: [{ provider_key: "yahoo", adjustment_kind: "raw", source_kind: "market_data_series", count: 2 }],
        latest_created_at: "2026-06-12 01:16:00+08:00",
      },
    });
  });
  await page.route("**/api/principal/favorites", async (route) => {
    await route.fulfill({ json: { favorite_report_ids: [] } });
  });

  await page.goto("/reports");

  const clearButton = page.getByRole("button", { name: "清空筛选" });
  const searchInput = page.getByPlaceholder("搜索报告名称或备注");

  await expect(clearButton).toBeDisabled();
  await searchInput.fill("1810.HK");
  await expect(clearButton).toBeEnabled();
  await clearButton.click();
  await expect(searchInput).toHaveValue("");
  await expect(clearButton).toBeDisabled();
});
