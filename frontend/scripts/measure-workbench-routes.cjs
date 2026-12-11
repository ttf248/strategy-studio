const { chromium } = require("playwright");

const DEFAULT_ROUTES = [
  { path: "/", role: "region", name: "策略研究工作台" },
  { path: "/dashboard", role: "region", name: "策略研究工作台" },
  { path: "/signals", role: "region", name: "信号筛选与方案" },
  { path: "/market-data", role: "heading", name: "数据汇总" },
  { path: "/backtests", role: "region", name: "回测实验正文" },
  { path: "/experiments", role: "heading", name: "实验批次" },
  { path: "/reports", role: "region", name: "结果复盘正文" },
  { path: "/reports/745", role: "region", name: "报告详情正文" },
  { path: "/reports/batches/1", role: "region", name: "合约池汇总概览" },
  { path: "/templates", role: "region", name: "模板研究正文" },
  { path: "/platform", role: "heading", name: "运行维护" },
  { path: "/market-data/kline", role: "region", name: "行情研究上下文" },
  { path: "/market-data/kline?symbol=000001.SZ&interval=1d", role: "region", name: "行情研究上下文" },
];

function parseArgs(argv) {
  const options = {
    baseUrl: process.env.PLAYWRIGHT_BASE_URL || "http://127.0.0.1:3001",
    samples: Number(process.env.PLAYWRIGHT_ROUTE_SAMPLES || "3"),
    paths: [],
  };
  for (const arg of argv) {
    if (arg.startsWith("--base-url=")) {
      options.baseUrl = arg.slice("--base-url=".length).trim() || options.baseUrl;
      continue;
    }
    if (arg.startsWith("--samples=")) {
      options.samples = Number(arg.slice("--samples=".length));
      continue;
    }
    if (arg.startsWith("--paths=")) {
      options.paths = arg
        .slice("--paths=".length)
        .split(",")
        .map((item) => item.trim())
        .filter(Boolean);
    }
  }
  if (!Number.isInteger(options.samples) || options.samples <= 0) {
    throw new Error(`--samples 非法：${options.samples}`);
  }
  return options;
}

function pickRoutes(pathFilters) {
  if (!pathFilters || pathFilters.length === 0) return DEFAULT_ROUTES;
  const filterSet = new Set(pathFilters);
  const matched = DEFAULT_ROUTES.filter((route) => filterSet.has(route.path));
  if (matched.length === 0) {
    throw new Error(`--paths 未匹配到任何预置路由：${pathFilters.join(", ")}`);
  }
  return matched;
}

function routeLocator(page, route) {
  if (route.selector) {
    return page.locator(route.selector).first();
  }
  return page.getByRole(route.role, { name: route.name });
}

function median(values) {
  const sorted = [...values].sort((left, right) => left - right);
  return sorted[Math.floor(sorted.length / 2)];
}

async function measureRoute(context, route, samples) {
  const elapsedSamples = [];
  for (let index = 0; index < samples; index += 1) {
    const page = await context.newPage();
    const startedAt = Date.now();
    await page.goto(route.path, { waitUntil: "commit" });
    await routeLocator(page, route).waitFor({ state: "visible", timeout: 15000 });
    elapsedSamples.push(Date.now() - startedAt);
    await page.close();
  }
  return {
    path: route.path,
    samples: elapsedSamples,
    median: median(elapsedSamples),
    max: Math.max(...elapsedSamples),
    min: Math.min(...elapsedSamples),
  };
}

async function main() {
  const options = parseArgs(process.argv.slice(2));
  const routes = pickRoutes(options.paths);
  const browser = await chromium.launch({ headless: true });
  const context = await browser.newContext({ baseURL: options.baseUrl });
  try {
    const results = [];
    for (const route of routes) {
      results.push(await measureRoute(context, route, options.samples));
    }
    console.log(JSON.stringify({
      baseUrl: options.baseUrl,
      samplesPerRoute: options.samples,
      routes: results,
    }, null, 2));
  } finally {
    await context.close();
    await browser.close();
  }
}

main().catch((error) => {
  console.error(`[measure:routes] ${error instanceof Error ? error.message : String(error)}`);
  process.exit(1);
});
