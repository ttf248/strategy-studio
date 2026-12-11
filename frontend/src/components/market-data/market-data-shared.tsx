"use client";

import { ApiOutlined, DatabaseOutlined, ThunderboltFilled } from "@ant-design/icons";
import type { MarketDataIngestionJob, MarketDataPageSummary } from "@/lib/api-types/market-data";
import { intervalOptions } from "@/lib/strategy-template-config";
import { marketCodeLabel } from "@/lib/platform-meta";

export type SyncScope = "single" | "preset" | "pipeline";

export const yahooIntervals = intervalOptions.filter((item) => ["1d", "15m", "1m"].includes(item.value));
export const DEFAULT_SYMBOL_SET = "nasdaq_100";
// 同步历史里「运行中」白名单：含父任务的 "waiting" 状态，否则合约池 / 市场批量父任务在
// 子任务开始执行前会从「运行中」tab 消失，导致前端看不到父任务的总进度。
const ACTIVE_INGESTION_JOB_STATUSES = new Set(["queued", "waiting", "running", "cancel_requested"]);
// 「已完成」白名单：与后端 dashboard / 聚合逻辑一致，data 无变化的子任务会落 "completed"，
// 跳过的标的会落 "skipped"，都属于"已经跑完、用户可视为已完成"的语义。
const COMPLETED_INGESTION_JOB_STATUSES = new Set(["succeeded", "completed", "skipped"]);

export const SYNC_SCOPE_OPTIONS: Array<{
  label: string;
  value: SyncScope;
  description: string;
  icon: React.ReactNode;
}> = [
  {
    label: "单标的",
    value: "single",
    description: "为指定标的同步一个周期；适合临时补行情或试跑新代码。",
    icon: <DatabaseOutlined />,
  },
  {
    label: "默认样本池",
    value: "preset",
    description: `批量同步 ${DEFAULT_SYMBOL_SET} 样本池的指定周期，用于补全研究底盘。`,
    icon: <ApiOutlined />,
  },
  {
    label: "多周期工作流",
    value: "pipeline",
    description: "基于 Yahoo 渠道，按运行时配置串行补齐多个周期；未配置时默认只同步日 K。",
    icon: <ThunderboltFilled />,
  },
];

export function hasActiveIngestionJobs(summary: MarketDataPageSummary | null): boolean {
  return Boolean(summary?.recent_ingestion_jobs.some((item) => isActiveIngestionJobStatus(item.status)));
}

export function isActiveIngestionJobStatus(status: string): boolean {
  return ACTIVE_INGESTION_JOB_STATUSES.has(status);
}

export function isCompletedIngestionJobStatus(status: string): boolean {
  return COMPLETED_INGESTION_JOB_STATUSES.has(status);
}

/**
 * 父任务识别：合约池 / 市场批量的父任务在 enqueue 时由后端写入
 * `summary_json.child_ingestion_job_ids`（见 sync.py:514-520），是最稳定的判别方式；
 * 兼容旧数据时退化为 `job_type` 以 `_batch` 结尾的契约。
 */
export function isBatchIngestionJobParent(job: MarketDataIngestionJob): boolean {
  if (job.parent_job_id != null) return false;
  const childIds = (job.summary_json as { child_ingestion_job_ids?: unknown } | null)?.child_ingestion_job_ids;
  if (Array.isArray(childIds) && childIds.length > 0) return true;
  if (childIds && typeof childIds === "object") return true;
  return job.job_type.endsWith("_batch");
}

/** 父子任务聚合：父任务在子任务之前；孤儿任务单列。 */
export type GroupedIngestionJob =
  | { kind: "batch"; parent: MarketDataIngestionJob; children: MarketDataIngestionJob[] }
  | { kind: "standalone"; job: MarketDataIngestionJob };

export function groupJobsByParent(jobs: MarketDataIngestionJob[]): GroupedIngestionJob[] {
  const parentById = new Map<number, MarketDataIngestionJob>();
  const childIdsByParent = new Map<number, number[]>();
  const childrenById = new Map<number, MarketDataIngestionJob>();
  for (const job of jobs) {
    if (isBatchIngestionJobParent(job)) {
      parentById.set(job.id, job);
      childIdsByParent.set(job.id, []);
    }
  }
  for (const job of jobs) {
    if (job.parent_job_id != null && parentById.has(job.parent_job_id)) {
      const list = childIdsByParent.get(job.parent_job_id) ?? [];
      list.push(job.id);
      childIdsByParent.set(job.parent_job_id, list);
      childrenById.set(job.id, job);
    }
  }
  const result: GroupedIngestionJob[] = [];
  const consumed = new Set<number>();
  for (const job of jobs) {
    if (consumed.has(job.id)) continue;
    if (isBatchIngestionJobParent(job)) {
      const childIds = childIdsByParent.get(job.id) ?? [];
      const children = childIds
        .map((id) => childrenById.get(id))
        .filter((item): item is MarketDataIngestionJob => Boolean(item));
      result.push({ kind: "batch", parent: job, children });
      consumed.add(job.id);
      for (const child of children) consumed.add(child.id);
      continue;
    }
    if (job.parent_job_id != null && parentById.has(job.parent_job_id)) {
      // 子任务会在所属父任务分组里出现,这里跳过避免重复。
      continue;
    }
    result.push({ kind: "standalone", job });
    consumed.add(job.id);
  }
  // 装饰-排序-去装饰：先给每个 group 算一次 maxId 缓存，sort 比较器里只做减法。
  // 原写法 groupSortKey 用 Math.max(parent.id, ...children.map(c => c.id))，
  // sort 是 O(N log N) 次比较，每次都重算 max 并 spread children.map() = O(N log N × C) 次。
  // 改后 sort 是 O(N log N) 次 O(1) 减法。
  const decorated = result.map((group) => {
    if (group.kind === "batch") {
      let maxId = group.parent.id;
      for (const child of group.children) {
        if (child.id > maxId) maxId = child.id;
      }
      return { group, maxId };
    }
    return { group, maxId: group.job.id };
  });
  decorated.sort((left, right) => right.maxId - left.maxId);
  return decorated.map((entry) => entry.group);
}

export function buildJobLabel(job: MarketDataIngestionJob): string {
  // 覆盖摘要重建任务
  if (job.job_type === "coverage_rebuild") return "覆盖摘要重建";
  // 宏观同步任务：从 summary_json 取分类标签
  if (job.job_type === "macro_data_sync") {
    const categoryLabel = typeof job.summary_json?.category_label === "string" ? job.summary_json.category_label.trim() : "";
    return categoryLabel ? `${categoryLabel}全量同步` : "宏观数据同步";
  }
  if (job.target_symbol && job.interval) return `${job.target_symbol} / ${job.interval}`;
  if (job.target_symbol) return job.target_symbol;
  const requestedMarket = typeof job.summary_json?.requested_market === "string" ? job.summary_json.requested_market.trim() : "";
  if (requestedMarket) return `${requestedMarket} 市场`;
  if (job.target_symbol_set) return job.target_symbol_set;
  if (job.interval) return `批量 / ${job.interval}`;
  return "批量";
}

const INGESTION_STATUS_LABEL: Record<string, string> = {
  queued: "等待执行",
  running: "执行中",
  succeeded: "已完成",
  completed: "已完成",
  partially_failed: "部分失败",
  failed: "失败",
  skipped: "已跳过",
  cancel_requested: "取消中",
  cancelled: "已取消",
};

export function ingestionStatusLabel(value: string): string {
  return INGESTION_STATUS_LABEL[value] ?? value ?? "-";
}

export function buildIngestionJobErrorMessage(job: MarketDataIngestionJob): string {
  const directMessage = job.error_message?.trim();
  if (directMessage) return directMessage;
  const derivativeMessage = job.summary_json?.first_derivative_error;
  return typeof derivativeMessage === "string" ? derivativeMessage.trim() : "";
}

export function formatNumber(value: number | null | undefined): string {
  if (value == null) return "-";
  return value.toLocaleString();
}

export function buildSyncPayload(
  scope: SyncScope,
  symbol: string,
  interval: string,
): Record<string, unknown> {
  const trimmedSymbol = symbol.trim();
  if (scope === "preset") {
    return { symbol_set: DEFAULT_SYMBOL_SET, interval, provider: "yahoo", mode: "single" };
  }
  if (scope === "pipeline") {
    return {
      symbol: trimmedSymbol || undefined,
      symbol_set: trimmedSymbol ? undefined : DEFAULT_SYMBOL_SET,
      interval: "all",
      provider: "yahoo",
      mode: "pipeline",
    };
  }
  return { symbol: trimmedSymbol, interval, provider: "yahoo", mode: "single" };
}

export function formatScopeLabel(scope: SyncScope): string {
  switch (scope) {
    case "preset":
      return "默认样本池同步";
    case "pipeline":
      return "多周期链路任务";
    default:
      return "单标的同步任务";
  }
}

export function isMarketUniverseRefreshJob(job: MarketDataIngestionJob): boolean {
  return job.job_type === "market_universe_refresh";
}

// 焦点任务卡上"回写 N 条"chip 的可见性 + 数值。
// 仅当任务类型是 market_universe_refresh 且 succeeded 时返回正值；
// 其他场景返回 0，组件据此不渲染 chip。
export function readPropagatedChipCount(job: MarketDataIngestionJob): number {
  if (!isMarketUniverseRefreshJob(job)) return 0;
  if (job.status !== "succeeded") return 0;
  return Number(job.summary_json?.propagated ?? 0);
}

export function buildRefreshJobSummary(job: MarketDataIngestionJob): string {
  const requestedMarket = typeof job.summary_json?.requested_market === "string"
    ? job.summary_json.requested_market.trim().toUpperCase()
    : "";
  const marketLabel = requestedMarket ? marketCodeLabel(requestedMarket) : "";
  const scopeLabel = marketLabel || requestedMarket || "当前";
  if (job.status === "queued") {
    return `${scopeLabel} 市场合约代码拉取已提交`;
  }
  if (job.status === "running" || job.status === "cancel_requested") {
    return `${scopeLabel} 市场合约代码拉取执行中`;
  }
  if (job.status === "failed" || job.status === "partially_failed" || job.status === "cancelled") {
    return `${scopeLabel} 市场合约代码拉取未完成`;
  }
  const fetched = Number(job.summary_json?.fetched ?? 0);
  const inserted = Number(job.summary_json?.inserted ?? job.rows_inserted ?? 0);
  const cleaned = Number(job.summary_json?.cleaned_count ?? 0);
  const barsDeleted = Number(job.summary_json?.bars_deleted ?? 0);
  // propagated 只在 worker 跑完之后才落到 summary_json；回写失败时为 0。
  const propagated = Number(job.summary_json?.propagated ?? 0);
  let summary = `${scopeLabel} 市场合约代码已拉取 ${fetched.toLocaleString()} 条，写入 ${inserted.toLocaleString()} 条`;
  if (propagated > 0) {
    summary += `；回写中文名 ${propagated.toLocaleString()} 条`;
  }
  if (cleaned > 0) {
    summary += `；清理 ${cleaned.toLocaleString()} 个过期合约（${barsDeleted.toLocaleString()} 条K线）`;
  }
  return summary;
}
