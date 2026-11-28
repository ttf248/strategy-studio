import { expect, test, type APIRequestContext } from "@playwright/test";
import { backendApiUrl } from "./support";

type MarketDataStats = {
  coverages: Array<{ symbol: string }>;
  provider_summaries: Array<{ provider_key: string }>;
};

type MarketDataOverview = {
  backtest_instrument_count: number;
  backtest_by_interval: Array<{ interval: string; bar_count: number }>;
};

type MarketDataPageSummary = MarketDataOverview & {
  header_summary: Record<string, unknown>;
  recent_ingestion_jobs: Record<string, unknown>[];
  management_overview: {
    price_summary: Record<string, unknown>;
    macro_summary: Record<string, unknown>;
    freshness_policy: Record<string, unknown>;
  };
};

type StrategyTemplate = {
  id: number;
  is_active: boolean;
};

type ReportSummary = {
  id: number;
  symbol: string;
  interval: string;
  strategy_kind: string;
  report_name: string;
  created_at: string;
  summary_metrics: Record<string, Record<string, unknown> | null>;
};

type DashboardSnapshot = {
  stats: MarketDataPageSummary;
  jobs: Record<string, unknown>[];
  reports: ReportSummary[];
  header_summary: Record<string, unknown>;
};

type WorkbenchSnapshot = DashboardSnapshot & {
  coverages: Record<string, unknown>[];
  backtest_coverages: Record<string, unknown>[];
  backtest_summary: Record<string, unknown>;
  report_summary: Record<string, unknown>;
  templates: StrategyTemplate[];
  strategy_capabilities: Record<string, unknown>[];
};

async function expectApiOk<T>(
  request: APIRequestContext,
  label: string,
  path: string,
): Promise<T> {
  const response = await request.get(backendApiUrl(path));
  expect(response.ok(), `${label} 接口不可用：${path}`).toBeTruthy();
  return (await response.json()) as T;
}

test("逐页主路径依赖的核心接口都可正常返回", async ({ request }) => {
  const overview = await expectApiOk<MarketDataOverview>(request, "行情轻量摘要", "/api/market-data/overview");
  expect(typeof overview.backtest_instrument_count, "行情轻量摘要必须返回可回测标的数量。").toBe("number");
  expect(Array.isArray(overview.backtest_by_interval), "行情轻量摘要必须返回可回测周期汇总。").toBeTruthy();

  const dashboardSnapshot = await expectApiOk<DashboardSnapshot>(request, "首页轻量快照", "/api/dashboard/snapshot?job_limit=8&report_limit=8");
  expect(typeof dashboardSnapshot.stats.backtest_instrument_count, "首页快照必须携带轻量行情摘要。").toBe("number");
  expect(Array.isArray(dashboardSnapshot.jobs), "首页快照必须携带最近任务数组。").toBeTruthy();
  expect(Array.isArray(dashboardSnapshot.reports), "首页快照必须携带最近报告数组。").toBeTruthy();
  expect(dashboardSnapshot.stats).toHaveProperty("header_summary");
  expect(dashboardSnapshot).toHaveProperty("header_summary");

  const workbenchSnapshot = await expectApiOk<WorkbenchSnapshot>(request, "研究工作台快照", "/api/workbench/snapshot?coverage_limit=20&job_limit=8&report_limit=8&template_limit=20");
  expect(Array.isArray(workbenchSnapshot.coverages), "工作台快照必须返回样本覆盖列表。").toBeTruthy();
  expect(Array.isArray(workbenchSnapshot.templates), "工作台快照必须返回模板列表。").toBeTruthy();
  expect(Array.isArray(workbenchSnapshot.strategy_capabilities), "工作台快照必须返回策略能力。").toBeTruthy();
  expect(workbenchSnapshot).toHaveProperty("backtest_summary");
  expect(workbenchSnapshot).toHaveProperty("report_summary");

  const stats = await expectApiOk<MarketDataStats>(request, "行情统计", "/api/market-data/stats");
  expect(Array.isArray(stats.coverages), "行情统计必须返回覆盖列表。").toBeTruthy();
  expect(Array.isArray(stats.provider_summaries), "行情统计必须返回渠道摘要。").toBeTruthy();

  const marketPageSummary = await expectApiOk<MarketDataPageSummary>(request, "行情页摘要", "/api/market-data/page-summary");
  expect(marketPageSummary).toHaveProperty("header_summary");
  expect(Array.isArray(marketPageSummary.recent_ingestion_jobs), "行情页摘要必须返回最近导入任务。").toBeTruthy();
  expect(marketPageSummary).toHaveProperty("management_overview");
  expect(marketPageSummary.management_overview).toHaveProperty("price_summary");
  expect(marketPageSummary.management_overview).toHaveProperty("macro_summary");
  const marketTickers = await expectApiOk<Record<string, unknown>>(request, "市场合约行情榜单", "/api/market-data/market-tickers?market=US&page=1&page_size=10");
  expect(Array.isArray(marketTickers.items), "市场合约行情榜单必须返回 items 数组。是否有数据由当前库决定。").toBeTruthy();
  expect(typeof marketTickers.total_count === "number", "市场合约行情榜单必须返回 total_count。").toBeTruthy();
  const templates = await expectApiOk<StrategyTemplate[]>(request, "模板列表", "/api/templates");
  expect(Array.isArray(templates), "模板列表必须返回数组。").toBeTruthy();
  expect(templates.filter((item) => item.is_active).length, "当前至少需要 1 个启用模板供页面主路径使用。").toBeGreaterThan(0);

  const activeTemplates = await expectApiOk<StrategyTemplate[]>(request, "启用模板列表", "/api/templates?active_only=true");
  expect(Array.isArray(activeTemplates), "启用模板接口必须返回数组。").toBeTruthy();

  const backtests = await expectApiOk<Record<string, unknown>[]>(request, "回测任务列表", "/api/backtests?limit=100");
  expect(Array.isArray(backtests), "回测任务列表必须返回数组。").toBeTruthy();
  const backtestSummary = await expectApiOk<Record<string, unknown>>(request, "回测任务摘要", "/api/backtests/summary");
  expect(backtestSummary).toHaveProperty("status_counts");
  expect(backtestSummary).toHaveProperty("market_counts");

  const reports = await expectApiOk<ReportSummary[]>(request, "报告列表", "/api/reports?limit=200");
  const context = await expectApiOk<Record<string, unknown>[]>(request, "模板报告上下文", "/api/templates/report-context");
  expect(context).toEqual(reports.map(report => ({
    id: report.id, symbol: report.symbol, interval: report.interval, strategy_kind: report.strategy_kind,
    report_name: report.report_name, created_at: report.created_at,
    validation_net_return_pct: report.summary_metrics?.validation?.NetReturnPct ?? null,
  })));
  const contextViaFrontend = await request.get("/api/templates/report-context");
  expect(contextViaFrontend.ok(), "模板报告上下文的前端同源代理必须连接当前后端。").toBeTruthy();
  expect(await contextViaFrontend.json()).toEqual(context);
  expect(Array.isArray(reports), "报告列表必须返回数组。").toBeTruthy();
  const reportSummary = await expectApiOk<Record<string, unknown>>(request, "报告摘要", "/api/reports/summary");
  expect(reportSummary).toHaveProperty("market_counts");
  expect(reportSummary).toHaveProperty("data_profile_counts");

  const macroSeries = await expectApiOk<Record<string, unknown>[]>(request, "宏观序列目录", "/api/macro-data/series");
  expect(Array.isArray(macroSeries), "宏观序列目录必须返回数组。").toBeTruthy();
  const macroSummary = await expectApiOk<Record<string, unknown>>(request, "宏观摘要", "/api/macro-data/chart-summary");
  expect(macroSummary).toHaveProperty("series_count");
  expect(macroSummary).toHaveProperty("point_count");

  const platformStatus = await expectApiOk<Record<string, unknown>>(request, "平台状态", "/api/platform/status");
  expect(platformStatus).toHaveProperty("api");
  expect(platformStatus).toHaveProperty("frontend");
  expect(platformStatus).toHaveProperty("database");
  expect(platformStatus).toHaveProperty("market_data_runtime");
  const runtime = platformStatus.market_data_runtime as Record<string, unknown>;
  expect(runtime).toHaveProperty("yahoo");
  expect(runtime).not.toHaveProperty("tdx");
  expect(runtime).not.toHaveProperty("tushare");

  const processes = await expectApiOk<Record<string, unknown>[]>(request, "本机服务列表", "/api/platform/processes");
  expect(Array.isArray(processes), "本机服务列表必须返回数组。").toBeTruthy();

  const logs = await expectApiOk<{ service: string; lines: string[] }>(request, "平台日志", "/api/platform/logs?service=api&limit=20");
  expect(logs.service, "平台日志必须返回服务名。").toBe("api");
  expect(Array.isArray(logs.lines), "平台日志必须返回日志行数组。").toBeTruthy();

  const focusSymbol = stats.coverages[0]?.symbol;
  if (focusSymbol) {
    const encodedSymbol = encodeURIComponent(focusSymbol);

    const providerSeries = await expectApiOk<Record<string, unknown>[]>(
      request,
      "统一行情序列",
      `/api/market-data/provider-series?provider=yahoo&symbol=${encodedSymbol}&limit=20`,
    );
    expect(Array.isArray(providerSeries), "统一行情序列必须返回数组。").toBeTruthy();

    const symbolDiagnostics = await expectApiOk<Record<string, unknown>>(
      request,
      "标的诊断",
      `/api/market-data/symbol-diagnostics?symbol=${encodedSymbol}&limit=12`,
    );
    expect(symbolDiagnostics).toHaveProperty("symbol");
    expect(symbolDiagnostics).toHaveProperty("summary");
  }

  for (const retiredPath of [
    "/api/market-data/corporate-actions?provider=tushare&limit=20",
    "/api/market-data/adjustment-segments?provider=tdx_qfq&limit=20",
    "/api/market-data/source-file-manifests?provider=tdx&limit=20",
  ]) {
    const retiredResponse = await request.get(backendApiUrl(retiredPath));
    expect(retiredResponse.status(), `已停用接口应返回 404：${retiredPath}`).toBe(404);
  }

  if (reports.length > 0) {
    const reportDetail = await expectApiOk<Record<string, unknown>>(request, "报告详情", `/api/reports/${reports[0].id}`);
    expect(reportDetail).toHaveProperty("id");
    expect(reportDetail).toHaveProperty("equity_curve");
  }
});
