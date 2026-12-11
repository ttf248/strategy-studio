import { expect, test } from "@playwright/test";
import { mockWorkbenchSnapshot, registerWorkbenchMocks } from "./workbench-fixtures";

test("工作台样本区展示 Yahoo 同步和可回测标的", async ({ page }) => {
  await registerWorkbenchMocks(page);

  await page.goto("/market-data");

  await expect(page.getByRole("heading", { name: "数据汇总" })).toBeVisible();
  const focusMetrics = page.getByLabel("行情核心指标");
  await expect(focusMetrics).toContainText("总合约");
  await expect(focusMetrics).toContainText("无日K合约");
  await expect(focusMetrics).toContainText("日 K 条数");
  await expect(focusMetrics).toContainText("宏观序列");
  await expect(focusMetrics).toContainText("数据健康度");
  // 分市场条仍保留 aria-label 供测试定位。
  const marketStrip = page.getByLabel("分市场行情汇总");
  await expect(marketStrip).toContainText("港股");
  await expect(marketStrip).toContainText("美股");
  const prepRegion = page.getByLabel("数据准备工作台");
  await expect(prepRegion).toBeVisible();
  // 数据准备工作台 v4 起补齐标题头，与"当前样本"卡片共享 mr-side-card-head 视觉骨架。
  await expect(
    prepRegion.getByRole("heading", { name: "数据准备工作台" }),
  ).toBeVisible();
  const poolBoard = page.getByLabel("合约池成员预览");
  await expect(poolBoard).toBeVisible();
  await expect(poolBoard).toContainText("SPY");
  await expect(poolBoard).toContainText("QQQ");
  // 默认进入合约池同步模式。
  // v4 起模式切换改用 antd Segmented，rc-segmented 内部用
  // <input type="radio"> + 自定义样式，Playwright 端用
  // .ant-segmented-item 类名定位 + .ant-segmented-item-selected
  // 断言选中态，避免依赖隐式 aria-checked。
  // v4 同步配置 stage 去掉了 v3 的 panel head 标题，
  // 模式名只通过 Segmented 表达，按钮 + Segmented 选中态一起断言。
  const segmented = page.locator(".ant-segmented");
  await expect(segmented.locator(".ant-segmented-item-selected")).toContainText("按合约池同步");
  await expect(prepRegion.getByRole("button", { name: "同步合约池并全量重算" })).toBeVisible();
  await segmented.locator(".ant-segmented-item", { hasText: "单合约同步" }).click();
  await expect(segmented.locator(".ant-segmented-item-selected")).toContainText("单合约同步");
  await expect(prepRegion.getByRole("button", { name: "同步价格并按配置重算", exact: true })).toBeVisible();
  const runtimeConfig = prepRegion.getByLabel("当前运行配置");
  await expect(runtimeConfig).toContainText("日 K");
  await expect(runtimeConfig).toContainText("指标 2 项");
  await expect(runtimeConfig).toContainText("信号 1 个");
  await expect(runtimeConfig).toContainText("strategy-studio.local.yaml");
  await runtimeConfig.getByText("指标 2 项", { exact: true }).hover();
  await expect(page.getByRole("tooltip")).toContainText("EMA");
  await expect(page.getByRole("tooltip")).toContainText("market_data_runtime.derivative.indicator_keys");
  // 切换到按市场批量同步模式
  await segmented.locator(".ant-segmented-item", { hasText: "按市场批量同步" }).click();
  await expect(segmented.locator(".ant-segmented-item-selected")).toContainText("按市场批量同步");
  await expect(prepRegion.getByRole("button", { name: "同步市场价格并全量重算", exact: true })).toBeVisible();
  // 切换到宏观全量同步模式
  await segmented.locator(".ant-segmented-item", { hasText: "宏观全量同步" }).click();
  await expect(segmented.locator(".ant-segmented-item-selected")).toContainText("宏观全量同步");
  await expect(prepRegion.getByRole("button", { name: "汇率全量同步", exact: true })).toBeVisible();
  await expect(prepRegion.getByRole("button", { name: "国债收益率全量同步", exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { name: "当前样本（1810.HK）" })).toBeVisible();
  await expect(page.getByText("诊断当前样本")).toBeVisible();
  await expect(page.getByText("进入 K 线页")).toBeVisible();
  await expect(page.getByRole("button", { name: "配置实验" })).toBeVisible();
  await expect(page.getByText("宏观环境（最新值）")).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "联立观察" })).toHaveCount(0);
  await expect(page.getByTestId("market-daily-preview-chart")).toHaveCount(0);
});

test("市场合约行情面板限制高度并支持每页 10 条翻页", async ({ page }) => {
  await registerWorkbenchMocks(page);
  await page.route("**/api/market-data/market-tickers?**", async (route) => {
    const url = new URL(route.request().url());
    const pageIndex = Math.max(1, Number(url.searchParams.get("page") || "1"));
    const pageSize = Math.max(1, Number(url.searchParams.get("page_size") || "10"));
    const rows = Array.from({ length: 12 }, (_, index) => ({
      symbol: `US${String(index + 1).padStart(2, "0")}`,
      name: `US Instrument ${index + 1}`,
      exchange: "US",
      market: "US",
      interval: "1d",
      latest_bar_time: "2026-06-25 00:00:00",
      open: 100 + index,
      high: 101 + index,
      low: 99 + index,
      close: 100.5 + index,
      previous_close: 100 + index,
      change_pct: 0.5,
      latest_volume: 100000 + index,
      avg_volume_20d: 120000 + index,
      avg_turnover_20d: 5000000 + index,
      sample_size: 20,
      lookback: 20,
      last_ingested_at: "2026-06-25T10:00:00+08:00",
      intervals: ["1d", "15m", "1m"],
    }));
    const start = (pageIndex - 1) * pageSize;
    await route.fulfill({
      json: {
        items: rows.slice(start, start + pageSize),
        total_count: rows.length,
        page: pageIndex,
        page_size: pageSize,
      },
    });
  });

  await page.goto("/market-data");

  await page.locator(".ant-segmented-item", { hasText: "按市场批量同步" }).click();

  const tickerBoard = page.locator(".mr-ticker-board");
  await expect(tickerBoard).toContainText("当前第 1 / 2 页，每页 10 条");
  await expect(tickerBoard.locator(".mr-ticker-row-button")).toHaveCount(10);
  await expect(tickerBoard).toContainText("US01");
  await expect(tickerBoard).toContainText("US10");
  await expect(tickerBoard).not.toContainText("US11");

  await tickerBoard.getByRole("button", { name: "下一页" }).click();
  await expect(tickerBoard).toContainText("当前第 2 / 2 页，每页 10 条");
  await expect(tickerBoard.locator(".mr-ticker-row-button")).toHaveCount(2);
  await expect(tickerBoard).toContainText("US11");
  await expect(tickerBoard).toContainText("US12");
  await expect(tickerBoard.getByRole("button", { name: "下一页" })).toBeDisabled();

  // v5 起 mr-browse-row 改为 align-items: stretch，
  // 同步历史 sidebar 与市场合约行情面板底部对齐（差 ≤ 4px 容忍边框/阴影）。
  const tickerBox = await tickerBoard.boundingBox();
  const historyCard = page.getByRole("article", { name: "同步历史", exact: true });
  const historyBox = await historyCard.boundingBox();
  expect(tickerBox?.height).toBeGreaterThan(0);
  expect(historyBox?.height).toBeGreaterThan(0);
  expect(Math.abs((tickerBox?.height ?? 0) - (historyBox?.height ?? 0))).toBeLessThanOrEqual(4);
});

test("数据管理页默认按合约池提交同步", async ({ page }) => {
  await registerWorkbenchMocks(page);
  await page.route("**/api/market-data/sync", async (route) => {
    await route.fulfill({
      json: {
        provider: "yahoo",
        mode: "pipeline",
        ingestion_job_id: 61,
        status: "queued",
        target_symbol_set: "nasdaq_100",
        interval: "all",
        requested_via: "api",
      },
    });
  });

  await page.goto("/market-data");
  const prepRegion = page.getByLabel("数据准备工作台");
  await expect(page.locator(".ant-segmented-item-selected")).toContainText("按合约池同步");
  const requestPromise = page.waitForRequest((request) => (
    request.method() === "POST" && new URL(request.url()).pathname === "/api/market-data/sync"
  ));
  await prepRegion.getByRole("button", { name: "同步合约池并全量重算" }).click();

  const payload = (await requestPromise).postDataJSON() as Record<string, unknown>;
  expect(payload).toMatchObject({
    provider: "yahoo",
    mode: "pipeline",
    interval: "all",
    symbol_set: "nasdaq_100",
  });
  expect(payload.market).toBeUndefined();
  expect(payload.symbol).toBeUndefined();
  await expect(page.getByText(/已提交合约池价格同步.*纳斯达克 100/)).toBeVisible();
});

test("合约池管理面板可以创建自定义池", async ({ page }) => {
  await registerWorkbenchMocks(page);
  const consoleMessages: string[] = [];
  page.on("console", (message) => {
    if (message.type() === "warning" || message.type() === "error") {
      consoleMessages.push(`${message.type()}: ${message.text()}`);
    }
  });
  let createPayload: Record<string, unknown> | null = null;
  await page.route("**/api/symbol-pools", async (route) => {
    if (route.request().method() !== "POST") {
      await route.fallback();
      return;
    }
    createPayload = route.request().postDataJSON() as Record<string, unknown>;
    await route.fulfill({
      status: 201,
      json: {
        key: "ai_focus",
        pool_key: "ai_focus",
        label: "AI 主题池",
        name: "AI 主题池",
        description: "AI 研究样本",
        market_code: "US",
        index_provider: "",
        source_name: "",
        source_url: "",
        source_date: null,
        symbol_count: 0,
        is_default: false,
        is_active: true,
        is_managed: false,
        members: [],
      },
    });
  });

  await page.goto("/market-data");
  await page.getByRole("button", { name: /管理合约池/ }).first().click();
  await expect(page.getByText("合约池管理", { exact: true }).first()).toBeVisible();
  await page.getByRole("button", { name: "新建" }).click();
  const dialog = page.getByRole("dialog", { name: "新建合约池" });
  await dialog.getByLabel("合约池 key").fill("ai_focus");
  await dialog.getByLabel("合约池名称").fill("AI 主题池");
  await dialog.getByLabel("合约池说明").fill("AI 研究样本");
  // Ant Design 中文按钮的无障碍名称会包含字符间空格。
  await dialog.getByRole("button", { name: /创\s*建/ }).click();

  await expect.poll(() => createPayload).not.toBeNull();
  await expect(dialog).toBeHidden();
  await page.waitForTimeout(100);
  expect(createPayload).toMatchObject({
    pool_key: "ai_focus",
    name: "AI 主题池",
    description: "AI 研究样本",
    is_active: true,
    members: [],
  });
  const useFormWarnings = consoleMessages.filter((line) => line.includes("useForm"));
  expect(useFormWarnings, useFormWarnings.join("\n")).toEqual([]);
});

test("新建合约池支持导入 Yahoo 富报价 CSV 并提交成员列表", async ({ page }) => {
  await registerWorkbenchMocks(page);
  const consoleMessages: string[] = [];
  page.on("console", (message) => {
    if (message.type() === "warning" || message.type() === "error") {
      consoleMessages.push(`${message.type()}: ${message.text()}`);
    }
  });

  const csvFixture = [
    '"代码","名称","市场","最新价"',
    '"03888.HK","金山软件","港股","25.200"',
    '"600999.SH","招商证券","上海","18.94"',
    '".SPX.US","标普500指数","美股","7443.28"',
    '"AAPL.US","苹果","美股","326.590"',
  ].join("\n");

  let createPayload: { members?: Array<{ symbol: string; market_code: string }> } | null = null;
  await page.route("**/api/symbol-pools", async (route) => {
    if (route.request().method() !== "POST") {
      await route.fallback();
      return;
    }
    createPayload = route.request().postDataJSON() as typeof createPayload;
    await route.fulfill({
      status: 201,
      json: {
        key: "csv_pool",
        pool_key: "csv_pool",
        label: "CSV 测试池",
        name: "CSV 测试池",
        description: "",
        market_code: "",
        index_provider: "",
        source_name: "",
        source_url: "",
        source_date: null,
        symbol_count: 3,
        is_default: false,
        is_active: true,
        is_managed: false,
        members: [],
      },
    });
  });

  await page.goto("/market-data");
  await page.getByRole("button", { name: /管理合约池/ }).first().click();
  await expect(page.getByText("合约池管理", { exact: true }).first()).toBeVisible();
  await page.getByRole("button", { name: "新建" }).click();

  const dialog = page.getByRole("dialog", { name: "新建合约池" });
  await dialog.getByLabel("合约池 key").fill("csv_pool");
  await dialog.getByLabel("合约池名称").fill("CSV 测试池");
  await dialog.getByRole("tab", { name: /导入 CSV/ }).click();

  const csvTab = dialog.getByRole("tabpanel", { name: /导入 CSV/ });
  const fileInput = csvTab.locator("input[type=file]");
  await fileInput.setInputFiles({
    name: "yahoo-quote-sample.csv",
    mimeType: "text/csv",
    buffer: Buffer.from(csvFixture, "utf-8"),
  });

  await expect(csvTab.getByText("03888.HK")).toBeVisible();
  await expect(csvTab.getByText("600999.SH")).toBeVisible();
  await expect(csvTab.getByText(".SPX.US")).toBeVisible();
  await expect(csvTab.getByText("指数").first()).toBeVisible();

  await expect(csvTab.getByText(/将导入\s*3\s*个成员/)).toBeVisible();

  await dialog.getByRole("button", { name: /创\s*建/ }).click();

  await expect.poll(() => createPayload).not.toBeNull();
  await expect(dialog).toBeHidden();
  await page.waitForTimeout(100);
  const payload = createPayload as unknown as { members?: Array<{ symbol: string; market_code: string }> };
  expect(payload.members?.map((item) => item.symbol)).toEqual([
    "03888.HK",
    "600999.SH",
    "AAPL.US",
  ]);
  expect(payload.members?.map((item) => item.market_code)).toEqual(["HK", "CN", "US"]);
  const useFormWarnings = consoleMessages.filter((line) => line.includes("useForm"));
  expect(useFormWarnings, useFormWarnings.join("\n")).toEqual([]);
});

test("工作台同步当前标的会发出 POST /api/market-data/sync", async ({ page }) => {
  await registerWorkbenchMocks(page);

  await page.route("**/api/market-data/sync", async (route) => {
    await route.fulfill({
      json: {
        provider: "yahoo",
        mode: "pipeline",
        ingestion_job_id: 41,
        status: "queued",
        target_symbol: "1810.HK",
        interval: "all",
        requested_via: "api",
      },
    });
  });

  await page.goto("/market-data?symbol=1810.HK&interval=1d");

  const prepRegion = page.getByLabel("数据准备工作台");
  await page.locator(".ant-segmented-item", { hasText: "单合约同步" }).click();
  const syncRequestPromise = page.waitForRequest((request) => {
    return request.method() === "POST" && new URL(request.url()).pathname === "/api/market-data/sync";
  });
  await prepRegion.getByRole("button", { name: "同步价格并按配置重算", exact: true }).click();

  const syncRequest = await syncRequestPromise;
  const payload = syncRequest.postDataJSON() as {
    provider?: string;
    mode?: string;
    symbol?: string;
    interval?: string;
  };
  expect(payload.provider).toBe("yahoo");
  expect(payload.mode).toBe("pipeline");
  expect(payload.symbol).toBe("1810.HK");
  expect(payload.interval).toBe("all");

  await expect(page.getByText(/已提交单标的价格同步.*1810\.HK/)).toBeVisible();
});

test("工作台按市场批量同步会提交 market 字段", async ({ page }) => {
  await registerWorkbenchMocks(page);

  await page.route("**/api/market-data/sync", async (route) => {
    await route.fulfill({
      json: {
        provider: "yahoo",
        mode: "pipeline",
        ingestion_job_id: 55,
        status: "queued",
        target_symbol: "",
        interval: "all",
        requested_via: "api",
        market: "HK",
      },
    });
  });

  await page.goto("/market-data");

  const prepRegion = page.getByLabel("数据准备工作台");
  await page.locator(".ant-segmented-item", { hasText: "按市场批量同步" }).click();
  const syncRequestPromise = page.waitForRequest((request) => {
    return request.method() === "POST" && new URL(request.url()).pathname === "/api/market-data/sync";
  });
  await prepRegion.getByRole("button", { name: "同步市场价格并全量重算", exact: true }).click();

  const syncRequest = await syncRequestPromise;
  const payload = syncRequest.postDataJSON() as {
    mode?: string;
    interval?: string;
    market?: string;
  };
  expect(payload.mode).toBe("pipeline");
  expect(payload.interval).toBe("all");
  expect(payload.market).toBe("US");
});

test("工作台宏观全量同步会命中批量接口", async ({ page }) => {
  await registerWorkbenchMocks(page);
  await page.goto("/market-data");

  const prepRegion = page.getByLabel("数据准备工作台");
  await page.locator(".ant-segmented-item", { hasText: "宏观全量同步" }).click();
  const syncRequestPromise = page.waitForRequest((request) => {
    return request.method() === "POST" && new URL(request.url()).pathname === "/api/macro-data/sync-batch";
  });
  await prepRegion.getByRole("button", { name: "汇率全量同步", exact: true }).click();

  const syncRequest = await syncRequestPromise;
  expect(syncRequest.postDataJSON()).toEqual({ category: "fx" });
});

test("工作台按市场同步在码表已就绪时会直接提交同步任务", async ({ page }) => {
  await registerWorkbenchMocks(page);
  await page.goto("/market-data");

  const prepRegion = page.getByLabel("数据准备工作台");
  await page.locator(".ant-segmented-item", { hasText: "按市场批量同步" }).click();
  const syncRequestPromise = page.waitForRequest(
    (request) => request.method() === "POST" && new URL(request.url()).pathname === "/api/market-data/sync",
  );
  await prepRegion.getByRole("button", { name: "同步市场价格并全量重算", exact: true }).click();

  const syncRequest = await syncRequestPromise;
  expect((syncRequest.postDataJSON() as { market?: string }).market).toBe("US");
});

test("工作台按市场同步在码表为空时会提示先拉取市场合约代码", async ({ page }) => {
  await registerWorkbenchMocks(page);
  await page.route("**/api/market-data/market-universe/freshness?market=all", async (route) => {
    await route.fulfill({
      json: {
        items: [
          { market_code: "US", count: 0, refreshed_at: null, age_days: null, is_stale: true },
          { market_code: "HK", count: 0, refreshed_at: null, age_days: null, is_stale: true },
          { market_code: "CN", count: 0, refreshed_at: null, age_days: null, is_stale: true },
          { market_code: "JP", count: 0, refreshed_at: null, age_days: null, is_stale: true },
        ],
      },
    });
  });

  await page.goto("/market-data");
  const prepRegion = page.getByLabel("数据准备工作台");
  await page.locator(".ant-segmented-item", { hasText: "按市场批量同步" }).click();

  let refreshCalled = false;
  let syncCalled = false;
  await page.route("**/api/market-data/market-universe/refresh/enqueue", async (route) => {
    refreshCalled = true;
    await route.fulfill({ json: {} });
  });
  await page.route("**/api/market-data/sync", async (route) => {
    syncCalled = true;
    await route.fulfill({ json: {} });
  });

  await prepRegion.getByRole("button", { name: "同步市场价格并全量重算", exact: true }).click();
  await expect(page.getByText('US 还没有市场合约代码，请先点击“拉取市场合约代码”')).toBeVisible();
  expect(refreshCalled).toBe(false);
  expect(syncCalled).toBe(false);
});

test("工作台拉取市场合约代码会直接调用刷新接口", async ({ page }) => {
  await registerWorkbenchMocks(page);
  await page.route("**/api/market-data/market-universe/refresh/enqueue", async (route) => {
    await route.fulfill({
      json: {
        ingestion_job_id: 77,
      },
    });
  });
  await page.goto("/market-data");
  const prepRegion = page.getByLabel("数据准备工作台");
  await page.locator(".ant-segmented-item", { hasText: "按市场批量同步" }).click();

  const refreshRequestPromise = page.waitForRequest(
    (request) =>
      request.method() === "POST" &&
      new URL(request.url()).pathname === "/api/market-data/market-universe/refresh/enqueue",
  );
  await prepRegion.getByRole("button", { name: "拉取市场合约代码" }).click();
  const refreshRequest = await refreshRequestPromise;
  const payload = refreshRequest.postDataJSON() as { market?: string };
  expect(payload.market).toBe("US");
  await expect(page.getByText(/US 市场合约代码拉取已提交，任务编号 #77/)).toBeVisible();
});

test("工作台按市场下拉会展示市场与合约数量", async ({ page }) => {
  await registerWorkbenchMocks(page);
  await page.goto("/market-data");
  const prepRegion = page.getByLabel("数据准备工作台");
  await page.locator(".ant-segmented-item", { hasText: "按市场批量同步" }).click();
  await expect(prepRegion.getByText("美股 · 35")).toBeVisible();
  await expect(prepRegion).not.toContainText("当前批量维度");
  await expect(prepRegion).not.toContainText("目标数量");
  await expect(prepRegion).not.toContainText("码表更新时间");
  await expect(prepRegion).not.toContainText("默认样本池");
});

test("排队中的市场合约刷新任务不应显示完成态零结果", async ({ page }) => {
  await registerWorkbenchMocks(page, () => {
    const snapshot = mockWorkbenchSnapshot();
    snapshot.ingestion_jobs = [
      {
        id: 316,
        provider_key: "yahoo",
        provider_name: "Yahoo Finance",
        job_type: "market_universe_refresh",
        status: "queued",
        targets_total: 1,
        targets_completed: 0,
        rows_inserted: 0,
        rows_updated: 0,
        error_count: 0,
        requested_at: "2026-06-25T13:19:28+08:00",
        completed_at: "",
        error_message: "",
        target_symbol: "",
        target_symbol_set: "",
        interval: "all",
        requested_via: "api",
        workflow_type: "single",
        summary_json: {
          requested_market: "US",
          queued_request: true,
          refresh_kind: "market_universe",
        },
      },
    ];
    snapshot.stats.recent_ingestion_jobs = snapshot.ingestion_jobs;
    return snapshot;
  });
  await page.goto("/market-data");
  const historyCard = page.getByRole("article", { name: "同步历史", exact: true });
  await expect(historyCard).toContainText("美股 市场合约代码拉取已提交");
  await expect(historyCard).not.toContainText("0 条原始候选");
});

test("工作台同步历史会展示市场合约刷新任务记录和结果", async ({ page }) => {
  await registerWorkbenchMocks(page, () => registerSnapshotWithRefreshJob());
  await page.goto("/market-data");
  const historyCard = page.getByRole("article", { name: "同步历史", exact: true });
  await expect(historyCard).toContainText("港股 市场合约代码已拉取 512 条，写入 510 条");
  await expect(historyCard).toContainText("写入 510");
});

function registerSnapshotWithRefreshJob() {
  const snapshot = mockWorkbenchSnapshot();
  snapshot.ingestion_jobs = [
    {
      id: 88,
      provider_key: "yahoo",
      provider_name: "Yahoo Finance",
      job_type: "market_universe_refresh",
      status: "completed",
      targets_total: 1,
      targets_completed: 1,
      rows_inserted: 510,
      rows_updated: 2,
      error_count: 0,
      requested_at: "2026-06-25T10:00:00+08:00",
      completed_at: "2026-06-25T10:01:20+08:00",
      error_message: "",
      target_symbol: "",
      target_symbol_set: "",
      interval: "all",
      requested_via: "api",
      workflow_type: "single",
      summary_json: {
        requested_market: "HK",
        fetched: 512,
        inserted: 510,
        updated: 2,
      },
    },
  ];
  snapshot.stats.recent_ingestion_jobs = snapshot.ingestion_jobs;
  return snapshot;
}

test("数据无变化的子任务在已完成 tab 可见", async ({ page }) => {
  // 复现 Bug B：sync.py:2396 在 series_inserted/updated/deleted 全为 0 时落 status="completed"，
  // 而非 "succeeded"；前端 filter 之前只接受 "succeeded"，导致无新增数据的子任务从已完成 tab 消失。
  await registerWorkbenchMocks(page, () => {
    const snapshot = mockWorkbenchSnapshot();
    snapshot.ingestion_jobs = [
      {
        id: 501,
        provider_key: "yahoo",
        provider_name: "Yahoo Finance",
        job_type: "yahoo_pipeline",
        status: "completed",
        targets_total: 1,
        targets_completed: 1,
        rows_inserted: 0,
        rows_updated: 0,
        error_count: 0,
        requested_at: "2026-06-25T11:00:00+08:00",
        completed_at: "2026-06-25T11:00:30+08:00",
        error_message: "",
        target_symbol: "SPY",
        target_symbol_set: "",
        interval: "1d",
        requested_via: "api",
        workflow_type: "pipeline",
        summary_json: { target_symbol: "SPY" },
      },
      {
        id: 502,
        provider_key: "yahoo",
        provider_name: "Yahoo Finance",
        job_type: "yahoo_pipeline",
        status: "skipped",
        targets_total: 1,
        targets_completed: 0,
        rows_inserted: 0,
        rows_updated: 0,
        error_count: 0,
        requested_at: "2026-06-25T11:01:00+08:00",
        completed_at: "2026-06-25T11:01:10+08:00",
        error_message: "",
        target_symbol: "QQQ",
        target_symbol_set: "",
        interval: "1d",
        requested_via: "api",
        workflow_type: "pipeline",
        summary_json: { target_symbol: "QQQ", skip_reason: "no minute series" },
      },
    ];
    snapshot.stats.recent_ingestion_jobs = snapshot.ingestion_jobs;
    return snapshot;
  });
  await page.goto("/market-data");
  const historyCard = page.getByRole("article", { name: "同步历史", exact: true });
  // 全部 tab 两条都已渲染
  await expect(historyCard).toContainText("#501");
  await expect(historyCard).toContainText("#502");
  // 切到已完成 tab：completed 与 skipped 都应可见，不能再像修复前那样从列表消失
  await historyCard.getByRole("tab", { name: /已完成/ }).click();
  await expect(historyCard).toContainText("#501");
  await expect(historyCard).toContainText("#502");
  // 已完成 tab 的计数应等于 2（覆盖 completed + skipped）
  const completedTab = historyCard.getByRole("tab", { name: /已完成/ });
  await expect(completedTab).toContainText("2");
});

test("合约池父任务在子任务开始前就出现在运行中 tab", async ({ page }) => {
  // 复现 waiting 状态父任务被 ACTIVE_INGESTION_JOB_STATUSES 排除在外的隐性 bug：
  // 合约池同步提交后，父任务先以 "waiting" 入库，第一条子任务开始执行前会瞬时处于
  // "waiting" 状态；此时前端「运行中」tab 必须能看到它，否则父任务会"消失"几秒。
  await registerWorkbenchMocks(page, () => {
    const snapshot = mockWorkbenchSnapshot();
    snapshot.ingestion_jobs = [
      {
        id: 600,
        provider_key: "yahoo",
        provider_name: "Yahoo Finance",
        job_type: "yahoo_pipeline_batch",
        status: "waiting",
        targets_total: 100,
        targets_completed: 0,
        rows_inserted: 0,
        rows_updated: 0,
        error_count: 0,
        requested_at: "2026-06-25T12:00:00+08:00",
        completed_at: "",
        error_message: "",
        target_symbol: "",
        target_symbol_set: "nasdaq_100",
        interval: "all",
        requested_via: "api",
        workflow_type: "pipeline",
        summary_json: { symbols_total: 100, symbols_processed: 0, progress_pct: 0 },
      },
    ];
    snapshot.stats.recent_ingestion_jobs = snapshot.ingestion_jobs;
    return snapshot;
  });
  await page.goto("/market-data");
  const historyCard = page.getByRole("article", { name: "同步历史", exact: true });
  // 默认 activeJobCount > 0，header 应该展示"1 运行中"
  await expect(historyCard).toContainText("1 运行中");
  // 切到运行中 tab，父任务必须可见
  await historyCard.getByRole("tab", { name: /运行中/ }).click();
  await expect(historyCard).toContainText("#600");
  await expect(historyCard).toContainText("nasdaq_100");
});

test("合约池父任务卡片展示总进度并支持展开子任务", async ({ page }) => {
  // 复现 Bug A：list_recent_ingestion_jobs 之前按 requested_at desc + limit=12 排序，
  // 父任务在 limit 内被同批次子任务挤掉，前端「同步历史」看不到合约池总进度。
  // 修复后：(parent_job_id IS NULL) DESC 排序让父任务优先，limit 提到 30，
  // 前端 groupJobsByParent 把子任务折叠在父任务卡片下，可点击展开。
  await registerWorkbenchMocks(page, () => {
    const snapshot = mockWorkbenchSnapshot();
    const children = Array.from({ length: 3 }, (_, index) => ({
      id: 700 + index,
      parent_job_id: 710,
      provider_key: "yahoo",
      provider_name: "Yahoo Finance",
      job_type: "yahoo_pipeline",
      status: index === 0 ? "succeeded" : index === 1 ? "running" : "queued",
      targets_total: 1,
      targets_completed: index === 0 ? 1 : 0,
      rows_inserted: index === 0 ? 240 : 0,
      rows_updated: 0,
      error_count: 0,
      requested_at: "2026-06-25T13:00:00+08:00",
      completed_at: index === 0 ? "2026-06-25T13:00:30+08:00" : "",
      error_message: "",
      target_symbol: `SYM${index + 1}`,
      target_symbol_set: "",
      interval: "1d",
      requested_via: "api",
      workflow_type: "pipeline",
      summary_json: { target_symbol: `SYM${index + 1}` },
    }));
    snapshot.ingestion_jobs = [
      {
        id: 710,
        parent_job_id: null,
        provider_key: "yahoo",
        provider_name: "Yahoo Finance",
        job_type: "yahoo_pipeline_batch",
        status: "running",
        targets_total: 3,
        targets_completed: 1,
        rows_inserted: 240,
        rows_updated: 0,
        error_count: 0,
        requested_at: "2026-06-25T13:00:00+08:00",
        completed_at: "",
        error_message: "",
        target_symbol: "",
        target_symbol_set: "nasdaq_100",
        interval: "all",
        requested_via: "api",
        workflow_type: "pipeline",
        summary_json: {
          child_ingestion_job_ids: children.map((item) => item.id),
          symbols_total: 3,
          symbols_processed: 1,
          progress_pct: 33,
          current_symbol: "SYM1",
        },
      },
      ...children,
    ];
    snapshot.stats.recent_ingestion_jobs = snapshot.ingestion_jobs;
    return snapshot;
  });
  await page.goto("/market-data");
  const historyCard = page.getByRole("article", { name: "同步历史", exact: true });
  const focusCard = page.getByLabel("焦点任务");
  await expect(focusCard).toContainText("焦点任务 #710");
  await expect(focusCard).toContainText("33%");
  await expect(historyCard).toContainText("1 运行中");
  // 父任务卡片：显示"已处理 1 / 3"+ 33% 进度
  await expect(historyCard).toContainText("#710");
  await expect(historyCard).toContainText("已处理 1 / 3");
  await expect(historyCard).toContainText("33%");
  // 默认子任务折叠,展开按钮可见
  const expandButton = historyCard.getByRole("button", { name: /展开 3 个子任务/ });
  await expect(expandButton).toBeVisible();
  await expect(historyCard).not.toContainText("SYM2");
  // 展开后子任务可见
  await expandButton.click();
  await expect(historyCard).toContainText("SYM1");
  await expect(historyCard).toContainText("SYM2");
  await expect(historyCard).toContainText("SYM3");
  // 切到「已完成」tab,因为有 1 个 succeeded 子任务,父任务分组仍可见
  await historyCard.getByRole("tab", { name: /已完成/ }).click();
  await expect(historyCard).toContainText("#710");
});
