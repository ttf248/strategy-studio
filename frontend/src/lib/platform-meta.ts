import type { BacktestJob, ReportDetail, ReportSummary } from "@/lib/api-types/research";
import type { MarketCoverage, MarketDataIngestionJob } from "@/lib/api-types/market-data";
import { strategyLabel } from "@/lib/strategy-template-config";

const MARKET_LABELS: Record<string, string> = {
  US: "美股",
  HK: "港股",
  SH: "沪市",
  SZ: "深市",
  BJ: "北交所",
  CN: "A股",
  JP: "日股",
  T: "日股",
};

const ASSET_TYPE_LABELS: Record<string, string> = {
  equity: "股票",
  etf: "ETF",
  fund: "基金",
  index: "指数",
};

const DATA_PROVIDER_LABELS: Record<string, string> = {
  yahoo: "Yahoo",
  // 该映射镜像后端 /api/platform/metadata。历史 `yahoo_pipeline` 是伪 provider，
  // 这里折叠到 Yahoo，避免残留数据把 pipeline workflow 渲染成第二个渠道。
  yahoo_pipeline: "Yahoo",
};

const ADJUSTMENT_KIND_LABELS: Record<string, string> = {
  raw: "原始价",
};

const DATA_SOURCE_KIND_LABELS: Record<string, string> = {
  legacy_price_bars: "旧价表",
  market_data_series: "统一序列",
  database: "数据库",
};

const BACKTEST_JOB_TYPE_LABELS: Record<string, string> = {
  backtest: "回测任务",
};

const INGESTION_JOB_TYPE_LABELS: Record<string, string> = {
  yahoo_request: "Yahoo 单次请求",
  yahoo_pipeline_request: "Yahoo 工作流请求",
  yahoo_sync: "Yahoo 行情同步",
  yahoo_pipeline_workflow: "Yahoo 工作流同步",
  market_universe_refresh: "市场合约代码拉取",
  market_data_derivative_recalc: "指标/信号重算",
  macro_data_sync: "宏观数据同步",
  coverage_rebuild: "覆盖摘要重建",
};

const TASK_STATUS_LABELS: Record<string, string> = {
  queued: "等待执行",
  running: "执行中",
  cancel_requested: "取消中",
  cancelled: "已取消",
  failed: "执行失败",
  partially_failed: "部分失败",
  completed: "已完成",
  succeeded: "已完成",
  skipped: "已跳过",
};

function pickSymbolSuffix(symbol: string): string {
  const normalized = symbol.trim().toUpperCase();
  if (!normalized.includes(".")) return "US";
  return normalized.split(".").at(-1) || "US";
}

export function inferMarketCode(exchange: string | undefined, symbol: string): string {
  const normalizedExchange = String(exchange || "").trim().toUpperCase();
  // Yahoo 日股后缀 ".T" 统一归入 "JP"，与后端 infer_market_code 保持一致。
  if (normalizedExchange === "T") return "JP";
  if (normalizedExchange in MARKET_LABELS) return normalizedExchange;
  const suffix = pickSymbolSuffix(symbol);
  if (suffix === "T") return "JP";
  if (suffix in MARKET_LABELS) return suffix;
  return suffix || "US";
}

export function marketCodeLabel(marketCode: string | undefined): string {
  const normalized = String(marketCode || "").trim().toUpperCase();
  return MARKET_LABELS[normalized] ?? (normalized || "未知市场");
}

export function marketLabel(exchange: string | undefined, symbol: string): string {
  const code = inferMarketCode(exchange, symbol);
  return marketCodeLabel(code);
}

export function assetTypeLabel(assetType: string | undefined): string {
  const normalized = String(assetType || "").trim().toLowerCase();
  return ASSET_TYPE_LABELS[normalized] ?? (normalized ? normalized.toUpperCase() : "资产");
}

export function providerLabel(providerKey: string | undefined): string {
  const normalized = String(providerKey || "").trim().toLowerCase();
  return DATA_PROVIDER_LABELS[normalized] ?? (normalized || "未指定渠道");
}

export function adjustmentKindLabel(adjustmentKind: string | undefined): string {
  const normalized = String(adjustmentKind || "").trim().toLowerCase();
  return ADJUSTMENT_KIND_LABELS[normalized] ?? (normalized || "默认口径");
}

export function sourceKindLabel(sourceKind: string | undefined): string {
  const normalized = String(sourceKind || "").trim().toLowerCase();
  return DATA_SOURCE_KIND_LABELS[normalized] ?? (normalized || "未记录来源");
}

export function taskStatusLabel(status: string | undefined): string {
  const normalized = String(status || "").trim().toLowerCase();
  return TASK_STATUS_LABELS[normalized] ?? (normalized || "未知状态");
}

export function backtestJobTypeLabel(jobType: string | undefined): string {
  const normalized = String(jobType || "").trim().toLowerCase();
  return BACKTEST_JOB_TYPE_LABELS[normalized] ?? (normalized || "回测任务");
}

export function ingestionJobTypeLabel(jobType: string | undefined): string {
  const normalized = String(jobType || "").trim().toLowerCase();
  return INGESTION_JOB_TYPE_LABELS[normalized] ?? (normalized || "数据任务");
}

export function formatDataProfile(params: {
  providerKey?: string;
  adjustmentKind?: string;
  sourceKind?: string;
}): string {
  const parts = [
    params.providerKey ? providerLabel(params.providerKey) : "",
    params.adjustmentKind ? adjustmentKindLabel(params.adjustmentKind) : "",
    params.sourceKind ? sourceKindLabel(params.sourceKind) : "",
  ].filter(Boolean);
  return parts.join(" / ") || "未记录数据口径";
}

export function formatDataProfileBucket(params: {
  providerKey?: string;
  adjustmentKind?: string;
  sourceKind?: string;
}): string {
  return formatDataProfile(params);
}

export function formatCoverageScope(coverage: MarketCoverage): string {
  return [
    marketLabel(coverage.exchange, coverage.symbol),
    coverage.interval,
    formatDataProfile({
      providerKey: coverage.market_data_provider,
      adjustmentKind: coverage.market_data_adjustment_kind,
      sourceKind: coverage.backtest_source_kind,
    }),
  ].join(" · ");
}

export function formatReportScope(report: ReportSummary | ReportDetail): string {
  return [
    marketLabel(report.exchange, report.symbol),
    assetTypeLabel(report.asset_type),
    formatDataProfile({
      providerKey: report.market_data_provider,
      adjustmentKind: report.market_data_adjustment_kind,
      sourceKind: report.data_source_kind,
    }),
  ].join(" · ");
}

export function buildReportSearchTitle(report: ReportSummary | ReportDetail): string {
  return `${marketLabel(report.exchange, report.symbol)} · ${report.symbol} · ${strategyLabel(report.strategy_kind)}`;
}

export function buildReportSearchSubtitle(report: ReportSummary | ReportDetail): string {
  const identity = report.name?.trim() || report.report_name?.trim() || `报告 #${report.id}`;
  return `${report.interval} · ${formatReportScope(report)} · ${identity}`;
}

export function readBacktestPayload(job: BacktestJob): {
  symbol: string;
  interval: string;
  strategyKind: string;
  providerKey: string;
  adjustmentKind: string;
} {
  const payload = (job.request_payload ?? {}) as Record<string, unknown>;
  return {
    symbol: String(payload.symbol ?? "").trim().toUpperCase(),
    interval: String(payload.interval ?? "").trim(),
    strategyKind: String(payload.strategy_kind ?? "").trim(),
    providerKey: String(payload.market_data_provider ?? "").trim(),
    adjustmentKind: String(payload.market_data_adjustment_kind ?? "").trim(),
  };
}

export function buildBacktestJobSearchTitle(job: BacktestJob): string {
  const payload = readBacktestPayload(job);
  return `${backtestJobTypeLabel(job.job_type)} #${job.id} · ${marketLabel("", payload.symbol)} · ${payload.symbol || "未命名标的"}`;
}

export function buildBacktestJobSearchSubtitle(job: BacktestJob): string {
  const payload = readBacktestPayload(job);
  const strategy = payload.strategyKind ? strategyLabel(payload.strategyKind) : "未记录策略";
  return [
    strategy,
    payload.interval || "未记录周期",
    formatDataProfile({
      providerKey: payload.providerKey,
      adjustmentKind: payload.adjustmentKind,
    }),
    taskStatusLabel(job.status),
  ].join(" · ");
}

export function buildIngestionJobSearchTitle(job: MarketDataIngestionJob): string {
  const requestedMarket = typeof job.summary_json?.requested_market === "string" ? job.summary_json.requested_market.trim() : "";
  const marketScopeLabel = requestedMarket
    ? marketCodeLabel(requestedMarket)
    : job.target_symbol
      ? marketLabel("", job.target_symbol)
      : job.target_symbol_set
        ? "样本池"
        : "默认范围";
  const scope = requestedMarket ? `${marketScopeLabel}市场` : (job.target_symbol || job.target_symbol_set || "默认样本池");
  return `${ingestionJobTypeLabel(job.job_type)} #${job.id} · ${marketScopeLabel} · ${scope}`;
}

export function buildIngestionJobSearchSubtitle(job: MarketDataIngestionJob): string {
  return [
    job.interval || "all",
    providerLabel(job.provider_key),
    taskStatusLabel(job.status),
  ].join(" · ");
}
