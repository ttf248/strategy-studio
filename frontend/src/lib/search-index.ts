import type { ModuleId } from "@/lib/runtime-capabilities";
// 全局搜索索引：把 dashboard 快照 + 模板列表规整为统一的搜索条目，
// 供顶栏 GlobalSearchBox 实时过滤使用。所有条目都带跳转目标 (href)，
// 让搜索结果不仅是“找到了什么”，还能直接跳过去。

import type { BacktestJob, ReportSummary, StrategyTemplate } from "@/lib/api-types/research";
import type { DashboardSnapshot } from "@/lib/api-types/platform";
import type { MacroDataSeries, MarketCoverage, MarketDataIngestionJob } from "@/lib/api-types/market-data";
import { enrichInstrumentAliases } from "@/lib/fuzzy-search";
import {
  buildBacktestJobSearchSubtitle,
  buildBacktestJobSearchTitle,
  buildIngestionJobSearchSubtitle,
  buildIngestionJobSearchTitle,
  buildReportSearchSubtitle,
  buildReportSearchTitle,
  formatCoverageScope,
  ingestionJobTypeLabel,
  taskStatusLabel,
} from "@/lib/platform-meta";

// 搜索条目的业务分类。下拉框按分类分组；分类也决定 badge 配色。
export type SearchCategory = "research_entry" | "instrument" | "macro_series" | "report" | "template" | "job";

export type SearchEntry = {
  key: string;
  category: SearchCategory;
  title: string;
  subtitle?: string;
  badge?: string;
  pills?: string[];
  href: string;
  // 预拼接的小写 haystack，以及供模糊搜索加权打分的字段集合。
  haystack: string;
  searchFields?: string[];
};

const MAX_ENTRIES_PER_CATEGORY = 40;
const DEFAULT_MACRO_CODES = ["USD_CNY", "US_10Y_YIELD"];

function normalize(value: string | number | null | undefined): string {
  return value == null ? "" : String(value).toLowerCase();
}

function buildResearchEntryHref(params: {
  symbol?: string;
  interval?: string;
  view: "price" | "macro" | "overlay";
  macroCodes: string[];
}): string {
  const query = new URLSearchParams();
  if (params.symbol) query.set("symbol", params.symbol);
  if (params.interval) query.set("interval", params.interval);
  if (params.view !== "price") query.set("view", params.view);
  if (params.macroCodes.length > 0) query.set("macro", params.macroCodes.join(","));
  return `/market-data/kline${query.size > 0 ? `?${query.toString()}` : ""}`;
}

function pickResearchMacroCodes(macroSeries: MacroDataSeries[]): string[] {
  const preferred = DEFAULT_MACRO_CODES.filter((code) =>
    macroSeries.some((item) => String(item.series_code).trim().toUpperCase() === code),
  );
  if (preferred.length > 0) return preferred;
  const discovered = macroSeries
    .slice(0, 2)
    .map((item) => String(item.series_code).trim().toUpperCase())
    .filter(Boolean);
  return discovered.length > 0 ? discovered : DEFAULT_MACRO_CODES;
}

// 模板策略种类是静态白名单，原本每次 deriveTemplateResearchLayers 都会 new 一对 Set。
// 提到模块级 readonly 常量后，buildSearchIndex 每个模板只跑两次 .has()，零分配。
const INDICATOR_DRIVEN_STRATEGIES: ReadonlySet<string> = new Set([
  "ma_cross",
  "macd_trend",
  "donchian_breakout",
  "volume_breakout",
  "bollinger_reversion",
  "daily_rebound",
  "minute_rebound",
  "minute_rebound_with_fade_filter",
]);
const MACRO_REVIEW_STRATEGIES: ReadonlySet<string> = new Set([
  "dca",
  "ma_cross",
  "macd_trend",
  "donchian_breakout",
  "volume_breakout",
  "bollinger_reversion",
  "daily_rebound",
]);

function deriveTemplateResearchLayers(template: StrategyTemplate): string[] {
  const layers = ["价格样本"];
  if (INDICATOR_DRIVEN_STRATEGIES.has(template.strategy_kind)) {
    layers.push("指标派生");
  }
  if (MACRO_REVIEW_STRATEGIES.has(template.strategy_kind) || template.interval === "1d") {
    layers.push("宏观环境");
  }
  return layers;
}

// 把多源数据拍平成同一份索引，附带业务约定的 href。
function buildEntries(input: {
  coverages: MarketCoverage[];
  reports: ReportSummary[];
  backtestJobs: BacktestJob[];
  ingestionJobs: MarketDataIngestionJob[];
  templates: StrategyTemplate[];
  macroSeries: MacroDataSeries[];
}): SearchEntry[] {
  const entries: SearchEntry[] = [];
  const firstCoverage = input.coverages[0];
  const researchMacroCodes = pickResearchMacroCodes(input.macroSeries);
  const researchMacroLabel = researchMacroCodes.length > 0 ? researchMacroCodes.join(" / ") : "USD_CNY / US_10Y_YIELD";

  entries.push(
    {
      key: "research:price",
      category: "research_entry",
      title: "价格结构",
      subtitle: firstCoverage
        ? `从 ${firstCoverage.symbol} · ${firstCoverage.interval} 进入价格样本与指标派生检查`
        : "优先检查价格样本、周期覆盖和指标派生是否齐备",
      badge: "价格",
      pills: ["价格样本", "指标派生"],
      href: buildResearchEntryHref({
        symbol: firstCoverage?.symbol,
        interval: firstCoverage?.interval,
        view: "price",
        macroCodes: [],
      }),
      haystack: normalize(`价格结构 行情研究 价格样本 指标派生 price chart ${firstCoverage?.symbol ?? ""} ${firstCoverage?.interval ?? ""}`),
    },
    {
      key: "research:macro",
      category: "research_entry",
      title: "宏观环境",
      subtitle: `直接查看汇率 / 国债收益率环境，默认序列 ${researchMacroLabel}`,
      badge: "宏观",
      pills: ["宏观环境", "汇率 / 国债收益率"],
      href: buildResearchEntryHref({
        view: "macro",
        macroCodes: researchMacroCodes,
      }),
      haystack: normalize(`宏观环境 汇率 国债 收益率 macro fx yield ${researchMacroLabel}`),
    },
    {
      key: "research:overlay",
      category: "research_entry",
      title: "联立观察",
      subtitle: firstCoverage
        ? `把 ${firstCoverage.symbol} 的价格、宏观和指标放进同一研究视图`
        : "把价格、宏观和指标放进同一研究视图；若没有价格样本则先进入宏观环境",
      badge: "联立",
      pills: ["价格样本", "宏观环境", "指标派生"],
      href: buildResearchEntryHref({
        symbol: firstCoverage?.symbol,
        interval: firstCoverage?.interval,
        view: firstCoverage ? "overlay" : "macro",
        macroCodes: researchMacroCodes,
      }),
      haystack: normalize(`联立观察 叠加 价格 宏观 指标 overlay ${researchMacroLabel} ${firstCoverage?.symbol ?? ""}`),
    },
  );

  for (const item of input.coverages) {
    const title = `${item.name?.trim() || item.symbol} · ${item.symbol}`;
    const aliases = enrichInstrumentAliases(item.symbol, item.name);
    entries.push({
      key: `instrument:${item.symbol}:${item.interval}`,
      category: "instrument",
      title,
      subtitle: `${formatCoverageScope(item)}；默认进入价格结构，可继续切到联立观察。`,
      badge: `${item.bar_count.toLocaleString()} 根`,
      pills: ["价格结构", "可联立观察"],
      href: `/market-data/kline?symbol=${encodeURIComponent(item.symbol)}&interval=${encodeURIComponent(item.interval)}`,
      haystack: normalize(`${title} ${item.symbol} ${item.exchange} ${aliases.join(" ")} ${formatCoverageScope(item)}`),
      searchFields: [item.symbol, item.name?.trim() || item.symbol, item.exchange, ...aliases, formatCoverageScope(item)],
    });
  }

  for (const item of input.macroSeries) {
    const title = item.series_name?.trim() || item.series_code;
    const subtitle = `${item.series_code} · ${item.category === "fx" ? "汇率" : item.category === "yield" ? "收益率" : item.category} · ${item.source_key}`;
    entries.push({
      key: `macro:${item.series_key}`,
      category: "macro_series",
      title,
      subtitle,
      badge: item.last_data_date ? item.last_data_date.slice(0, 10) : "待同步",
      pills: ["宏观环境", item.category === "fx" ? "汇率" : item.category === "yield" ? "国债收益率" : item.category],
      href: `/market-data/kline?view=macro&macro=${encodeURIComponent(item.series_code)}`,
      haystack: normalize(
        `${title} ${subtitle} ${item.series_key} ${item.series_code} ${item.region} ${item.unit} ${item.source_symbol}`,
      ),
    });
  }

  for (const report of input.reports) {
    const title = buildReportSearchTitle(report);
    const subtitle = buildReportSearchSubtitle(report);
    entries.push({
      key: `report:${report.id}`,
      category: "report",
      title,
      subtitle,
      badge: `#${report.id}`,
      href: `/reports/${report.id}`,
      haystack: normalize(`${title} ${subtitle} ${report.symbol} ${report.name} ${report.report_name} ${report.strategy_kind} ${report.id}`),
    });
  }

  for (const job of input.backtestJobs) {
    const title = buildBacktestJobSearchTitle(job);
    const subtitle = buildBacktestJobSearchSubtitle(job);
    if (job.status === "succeeded") {
      const reportId = job.reports?.[0]?.id;
      if (!reportId) continue;
      entries.push({
        key: `job:${job.id}`,
        category: "job",
        title,
        subtitle,
        badge: `任务 #${job.id}`,
        href: `/reports/${reportId}`,
        haystack: normalize(`${title} ${subtitle} ${job.id}`),
      });
      continue;
    }
    if (["queued", "running", "cancel_requested", "failed"].includes(job.status)) {
      entries.push({
        key: `job:${job.id}`,
        category: "job",
        title,
        subtitle: job.error_message || subtitle,
        badge: taskStatusLabel(job.status),
        href: "/backtests",
        haystack: normalize(`task job ${title} ${subtitle} ${job.job_type} ${job.error_message}`),
      });
    }
  }

  for (const job of input.ingestionJobs) {
    const title = buildIngestionJobSearchTitle(job);
    const subtitle = job.error_message || buildIngestionJobSearchSubtitle(job);
    const scope = job.target_symbol || job.target_symbol_set || "";
    entries.push({
      key: `ingestion-job:${job.id}`,
      category: "job",
      title,
      subtitle,
      badge: `${ingestionJobTypeLabel(job.job_type)} · ${taskStatusLabel(job.status)}`,
      href: "/market-data",
      haystack: normalize(`market data ingestion ${title} ${subtitle} ${scope} ${job.provider_name} ${job.provider_key}`),
    });
  }

  for (const template of input.templates) {
    const templateLayers = deriveTemplateResearchLayers(template);
    entries.push({
      key: `template:${template.id}`,
      category: "template",
      title: template.template_name,
      subtitle: `研究前提 · ${templateLayers.join(" + ")} · ${template.strategy_kind} · ${template.interval}${template.description ? ` · ${template.description}` : ""}`,
      badge: template.is_default ? "默认" : template.is_active ? "启用" : "停用",
      pills: templateLayers,
      href: `/templates?focus=${template.id}`,
      haystack: normalize(
        `${template.template_name} ${template.template_key} ${template.strategy_kind} ${template.interval} ${template.description}`,
      ),
    });
  }

  // 同一分类内做一次去重（symbol+interval 可能因为前后复权产生重复），并裁剪数量。
  const dedup = new Map<string, SearchEntry>();
  for (const entry of entries) {
    if (!dedup.has(entry.key)) {
      dedup.set(entry.key, entry);
    }
  }
  const grouped: Record<SearchCategory, SearchEntry[]> = {
    research_entry: [],
    instrument: [],
    macro_series: [],
    report: [],
    template: [],
    job: [],
  };
  for (const entry of dedup.values()) {
    if (grouped[entry.category].length < MAX_ENTRIES_PER_CATEGORY) {
      grouped[entry.category].push(entry);
    }
  }
  return [
    ...grouped.research_entry,
    ...grouped.instrument,
    ...grouped.macro_series,
    ...grouped.report,
    ...grouped.template,
    ...grouped.job,
  ];
}

// 公开 API：根据当前快照 + 已加载的模板返回完整索引。
export function buildSearchIndex(params: {
  snapshot: DashboardSnapshot | null;
  templates: StrategyTemplate[];
  macroSeries?: MacroDataSeries[];
  enabledModules?: ReadonlySet<ModuleId>;
}): SearchEntry[] {
  const enabled = (id: ModuleId) => params.enabledModules?.has(id) ?? true;
  const stats = params.snapshot?.stats;
  return buildEntries({
    coverages: enabled("market_data") ? stats?.coverages ?? stats?.backtest_coverages ?? [] : [],
    reports: enabled("reports") ? params.snapshot?.reports ?? [] : [],
    backtestJobs: enabled("backtests") ? params.snapshot?.jobs ?? [] : [],
    ingestionJobs: enabled("market_data") ? params.snapshot?.ingestion_jobs ?? stats?.recent_ingestion_jobs ?? [] : [],
    templates: enabled("strategies") ? params.templates : [],
    macroSeries: enabled("macro_data") ? params.macroSeries ?? [] : [],
  }).filter((entry) => {
    if (entry.category !== "research_entry") return true;
    return enabled("market_data") && (entry.key === "research:price" || enabled("macro_data"));
  }).map((entry) => (
    entry.category === "job" && entry.href.startsWith("/reports/") && !enabled("reports")
      ? { ...entry, href: "/backtests" }
      : entry
  ));
}

// 把索引按分类重新组织，供 UI 分组渲染。
export function groupByCategory(entries: SearchEntry[]): Record<SearchCategory, SearchEntry[]> {
  const grouped: Record<SearchCategory, SearchEntry[]> = {
    research_entry: [],
    instrument: [],
    macro_series: [],
    report: [],
    template: [],
    job: [],
  };
  for (const entry of entries) {
    grouped[entry.category].push(entry);
  }
  return grouped;
}

export const CATEGORY_LABEL: Record<SearchCategory, string> = {
  research_entry: "研究入口",
  instrument: "价格样本",
  macro_series: "宏观环境",
  report: "结果复盘",
  template: "策略模板",
  job: "运行任务",
};
