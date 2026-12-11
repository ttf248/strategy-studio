import dayjs from "dayjs";
import type { CountBucket, DataProfileBucket } from "@/lib/api-types/market-data";
import type { ReportSummary } from "@/lib/api-types/research";
import {
  assetTypeLabel,
  backtestJobTypeLabel,
  formatDataProfileBucket,
  ingestionJobTypeLabel,
  marketCodeLabel,
  taskStatusLabel,
} from "@/lib/platform-meta";

export type SummaryTone = "default" | "success" | "warning" | "danger" | "info" | "brand" | "accent";

export type SummaryTag = {
  key: string;
  label: string;
  tone?: SummaryTone;
};

// 与后端 page_summary._PROVIDER_KEY_NORMALIZATION 保持一致：把历史伪
// provider 折叠到 yahoo 渠道；后端已优先归一，前端这里仅作防御。
const PROVIDER_KEY_FALLBACK: Record<string, string> = {
  yahoo_pipeline: "yahoo",
};

function normalizeProviderKey(value: string | undefined | null): string {
  const normalized = (value ?? "").trim().toLowerCase();
  return PROVIDER_KEY_FALLBACK[normalized] ?? normalized;
}

function clampBuckets<T>(rows: T[], limit: number): T[] {
  return rows.slice(0, Math.max(0, limit));
}

export function buildMarketTags(buckets: CountBucket[], limit: number = 3): SummaryTag[] {
  return clampBuckets(buckets, limit).map((bucket) => ({
    key: `market-${bucket.key}`,
    label: `${marketCodeLabel(bucket.key)} ${bucket.count}`,
    tone: "brand",
  }));
}

export function buildStatusTags(buckets: CountBucket[], limit: number = 3): SummaryTag[] {
  return clampBuckets(buckets, limit).map((bucket) => ({
    key: `status-${bucket.key}`,
    label: `${taskStatusLabel(bucket.key)} ${bucket.count}`,
    tone: bucket.key === "failed" || bucket.key === "partially_failed"
      ? "danger"
      : bucket.key === "running"
        ? "info"
        : bucket.key === "queued" || bucket.key === "cancel_requested"
          ? "warning"
          : "default",
  }));
}

export function buildBacktestTypeTags(buckets: CountBucket[], limit: number = 3): SummaryTag[] {
  return clampBuckets(buckets, limit).map((bucket) => ({
    key: `backtest-type-${bucket.key}`,
    label: `${backtestJobTypeLabel(bucket.key)} ${bucket.count}`,
    tone: "accent",
  }));
}

export function buildIngestionTypeTags(buckets: CountBucket[], limit: number = 3): SummaryTag[] {
  return clampBuckets(buckets, limit).map((bucket) => ({
    key: `ingestion-type-${bucket.key}`,
    label: `${ingestionJobTypeLabel(bucket.key)} ${bucket.count}`,
    tone: "accent",
  }));
}

export function buildDataProfileTags(buckets: DataProfileBucket[], limit: number = 2): SummaryTag[] {
  return clampBuckets(buckets, limit).map((bucket, index) => {
    const providerKey = normalizeProviderKey(bucket.provider_key);
    return {
      key: `data-profile-${providerKey}-${bucket.adjustment_kind}-${bucket.source_kind}-${index}`,
      label: `${formatDataProfileBucket({
        providerKey,
        adjustmentKind: bucket.adjustment_kind,
        sourceKind: bucket.source_kind,
      })} ${bucket.count}`,
      tone: "info",
    };
  });
}

export function buildAssetTypeTags(buckets: CountBucket[], limit: number = 3): SummaryTag[] {
  return clampBuckets(buckets, limit).map((bucket) => ({
    key: `asset-${bucket.key}`,
    label: `${assetTypeLabel(bucket.key)} ${bucket.count}`,
    tone: "default",
  }));
}

export function buildIntervalTags(buckets: CountBucket[], limit: number = 3): SummaryTag[] {
  return clampBuckets(buckets, limit).map((bucket) => ({
    key: `interval-${bucket.key}`,
    label: `${bucket.key} ${bucket.count}`,
    tone: "default",
  }));
}

export function buildStrategyTags(buckets: CountBucket[], limit: number = 3): SummaryTag[] {
  return clampBuckets(buckets, limit).map((bucket) => ({
    key: `strategy-${bucket.key}`,
    label: `${bucket.key} ${bucket.count}`,
    tone: "default",
  }));
}

export function formatDateTime(value: string | undefined | null): string {
  if (!value) return "—";
  // 用 dayjs 而不是 Date.toLocaleString("zh-CN")：
  // 1) 输出格式稳定（零填充、与后端 ISO 字符串对齐），跨浏览器/Node 输出一致；
  // 2) 不依赖宿主 Intl 表，渲染列表 / 表格时无 locale 协商成本；
  // 3) 项目已经在 backtests-view / backtest-range-presets 等地方使用 dayjs，
  //    复用同一库能避免在多日期时间组件里混用两套时间库。
  const formatted = dayjs(value).format("YYYY-MM-DD HH:mm:ss");
  if (formatted === "Invalid Date") return value;
  return formatted;
}

export function countPositiveReports(reports: ReportSummary[]): number {
  return reports.filter((report) => {
    const validation = report.summary_metrics.validation ?? {};
    const netReturn = Number(validation.NetReturnPct ?? validation.ReturnPct ?? 0);
    return netReturn > 0;
  }).length;
}
