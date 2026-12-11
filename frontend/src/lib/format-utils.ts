/**
 * 通用格式化与焦点选择工具函数。
 *
 * 从 research-workbench-view / backtests-view / dashboard-view /
 * platform-status-view / market-data-view 中提取，
 * 统一 fallback 字符为 em-dash（—）以匹配中文排版习惯。
 */

import type { BacktestJob } from "@/lib/api-types/research";
import type { MarketDataIngestionJob } from "@/lib/api-types/market-data";

// ── 回测状态标签 ──────────────────────────────────────────────────────

const BACKTEST_STATUS_LABEL: Record<string, string> = {
  succeeded: "已生成结果",
  failed: "执行失败",
  queued: "等待执行",
  running: "执行中",
  cancel_requested: "取消中",
  cancelled: "已取消",
};

/** 将回测状态 key 转为中文显示标签。 */
export function backtestStatusLabel(status: string): string {
  return BACKTEST_STATUS_LABEL[status] ?? status ?? "—";
}

// ── 时长格式化 ────────────────────────────────────────────────────────

/**
 * 格式化秒数为人类可读时长（短任务场景：回测 / 导入）。
 *
 * - < 60s → "Ns"
 * - < 60m → "Nm Ns" / "Nm"
 * - ≥ 60m → "Nh Nm"
 */
export function formatDuration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || !Number.isFinite(seconds)) return "—";
  if (seconds < 60) return `${Math.max(0, Math.round(seconds))}s`;
  const minutes = Math.floor(seconds / 60);
  const remainSeconds = Math.max(0, Math.round(seconds % 60));
  if (minutes < 60) return remainSeconds > 0 ? `${minutes}m ${remainSeconds}s` : `${minutes}m`;
  const hours = Math.floor(minutes / 60);
  const remainMinutes = minutes % 60;
  return remainMinutes > 0 ? `${hours}h ${remainMinutes}m` : `${hours}h`;
}

/**
 * 格式化秒数为天级时长（平台运行时间场景）。
 *
 * - 不足 1 分钟显示 "—"
 * - ≥ 1 天 → "Nd Nh Nm"
 * - ≥ 1h → "Nh Nm"
 * - ≥ 1m → "Nm"
 */
export function formatUptime(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || seconds <= 0) return "—";
  const days = Math.floor(seconds / 86400);
  const hours = Math.floor((seconds % 86400) / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  if (days > 0) return `${days}d ${hours}h ${minutes}m`;
  if (hours > 0) return `${hours}h ${minutes}m`;
  return `${minutes}m`;
}

// ── 焦点任务选择 ──────────────────────────────────────────────────────

/**
 * 从回测任务列表中选出当前应聚焦的任务。
 *
 * 优先级顺序：running → queued → cancel_requested → cancelled → failed → succeeded(有报告) → 最新一条。
 * cancelled 排在 failed 前面，因为已取消任务仍可"按原配置重跑"，比最旧的 succeeded 更值得展示。
 */
// 焦点任务优先级（cancelled 排在 failed 前面，因为已取消任务仍可"按原配置重跑"，
// 比最旧的 succeeded 更值得展示）。顺序不可调换。
const FOCUS_JOB_PRIORITY: ReadonlyArray<string> = [
  "running",
  "queued",
  "cancel_requested",
  "cancelled",
  "failed",
  "succeeded",
];

export function pickFocusJob(jobs: BacktestJob[]): BacktestJob | null {
  if (jobs.length === 0) return null;
  const ordered = [...jobs].sort((left, right) => right.id - left.id);
  // 原写法 6 个 .find() ?? 串联，因为 ?? 不短路，永远跑完 6 × O(N) 次比较。
  // 改 for-of + break：命中第一个优先级后立即返回，最坏仍 6N，平均 1N~3N。
  for (const status of FOCUS_JOB_PRIORITY) {
    const found = ordered.find((job) =>
      status === "succeeded"
        ? job.status === "succeeded" && (job.reports?.length ?? 0) > 0
        : job.status === status,
    );
    if (found) return found;
  }
  return ordered[0] ?? null;
}

// ── 平台服务状态 ──────────────────────────────────────────────────────

/** 服务是否处于健康/完成状态。 */
export function serviceOk(status: string): boolean {
  return status === "ok" || status === "completed" || status === "succeeded";
}

// ── 平台格式化函数（从 platform-status-view 提取） ─────────────────────

const SERVICE_LABEL_MAP: Record<string, string> = {
  all: "全部服务",
  api: "接口服务",
  worker: "回测执行服务",
  frontend: "前端页面",
  database: "数据存储",
};

/** 服务标识转中文标签。 */
export function formatServiceLabel(value: string): string {
  return SERVICE_LABEL_MAP[value] ?? value;
}

// ── 相对时间格式化 ──────────────────────────────────────────────────────

/**
 * 把 ISO 时间戳格式化为"X 分钟前 / X 小时前 / X 天前 / 具体日期"。
 *
 * - < 60s → "刚刚"
 * - < 1h → "Nm 前"
 * - < 24h → "Nh 前"
 * - < 30d → "Nd 前"
 * - 其它 → 返回原始 ISO 的 yyyy-MM-dd HH:mm
 *
 * 仅依赖 ISO 字符串（多数 API 字段已经是 UTC ISO），不引入 dayjs / date-fns 等额外依赖。
 */
export function formatRelativeTime(value: string | number | Date | null | undefined): string {
  if (value === null || value === undefined || value === "") return "—";
  const date = value instanceof Date ? value : new Date(value);
  const ts = date.getTime();
  if (Number.isNaN(ts)) return "—";

  const diffMs = Date.now() - ts;
  if (diffMs < 0) {
    // 未来时间（时钟误差或预填时间）按绝对时间展示，避免出现 "−3 分钟前"。
    return formatAbsoluteTime(date);
  }
  const seconds = Math.floor(diffMs / 1000);
  if (seconds < 60) return "刚刚";
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes} 分钟前`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours} 小时前`;
  const days = Math.floor(hours / 24);
  if (days < 30) return `${days} 天前`;
  return formatAbsoluteTime(date);
}

/** 兜底绝对时间格式 yyyy-MM-dd HH:mm，供相对时间超过 30 天时降级使用。 */
function formatAbsoluteTime(date: Date): string {
  const pad = (n: number) => n.toString().padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

/** 代理来源转中文描述。 */
export function formatRuntimeSource(value: string): string {
  if (value === "env") return "环境变量";
  if (value.startsWith("env:")) return `环境变量 ${value.slice(4)}`;
  if (value === "argument") return "命令行参数";
  if (value === "default_local") return "本机默认代理";
  if (value === "config_file") return "外部配置文件";
  if (value === "platform_settings") return "平台默认设置";
  if (value === "none") return "未显式配置";
  return "未配置";
}

/** 格式化内存值（MB → MB/GB）。 */
export function formatMemory(value: number | null | undefined): string {
  if (typeof value !== "number" || !Number.isFinite(value) || value <= 0) return "—";
  if (value >= 1024) return `${(value / 1024).toFixed(2)} GB`;
  return `${value.toFixed(0)} MB`;
}

/** 格式化字节大小为 B/KB/MB。 */
export function formatByteSize(value: number | null | undefined): string {
  if (typeof value !== "number" || !Number.isFinite(value) || value < 0) return "—";
  if (value >= 1024 * 1024) return `${(value / 1024 / 1024).toFixed(2)} MB`;
  if (value >= 1024) return `${(value / 1024).toFixed(1)} KB`;
  return `${value} B`;
}

/** 格式化带后缀的数值指标。 */
export function formatMetricNumber(value: number | null | undefined, suffix = "", fractionDigits = 1): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "—";
  return `${value.toFixed(fractionDigits)}${suffix}`;
}

/** 格式化百分比指标（不带符号）。用于 KPI / 错误率等口径已是不带正负号百分比的场景。 */
export function formatPercentMetric(value: number | null | undefined, fractionDigits = 2): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "—";
  return `${value.toFixed(fractionDigits)}%`;
}

/**
 * 格式化百分比（输入已是 0-100 形式，如 ``return_pct = 12.34``）。
 *
 * ``signed`` 选项控制正负号渲染：
 *   - ``"exceptZero"``（默认）：仅正数带 ``+``，零值与负数（自带 ``-``）不带 ``+``；
 *     行为与 ``Intl.NumberFormat`` 的 ``signDisplay: "exceptZero"`` 一致。
 *   - ``"always"``：``value >= 0`` 时都带 ``+``，零值渲染为 ``+0.00%``。
 *
 * ``null`` / ``undefined`` / 非有限数返回 ``"—"``。
 */
export function formatPercent(
  value: number | null | undefined,
  opts: { signed?: "exceptZero" | "always"; fractionDigits?: number } = {},
): string {
  const { signed = "exceptZero", fractionDigits = 2 } = opts;
  if (typeof value !== "number" || !Number.isFinite(value)) return "—";
  const prefix = signed === "always"
    ? (value >= 0 ? "+" : "")
    : (value > 0 ? "+" : "");
  return `${prefix}${value.toFixed(fractionDigits)}%`;
}

/**
 * 格式化百分比（输入为 0-1 分数，如 ``returnPct = 0.1234``），先 ``*100`` 再渲染。
 * ``signed`` 选项与 ``formatPercent`` 同语义；分数转百分数后再判定符号。
 */
export function formatFractionAsPercent(
  value: number | null | undefined,
  opts: { signed?: "exceptZero" | "always"; fractionDigits?: number } = {},
): string {
  const { signed = "exceptZero", fractionDigits = 2 } = opts;
  if (typeof value !== "number" || !Number.isFinite(value)) return "—";
  const pct = value * 100;
  const prefix = signed === "always"
    ? (pct >= 0 ? "+" : "")
    : (pct > 0 ? "+" : "");
  return `${prefix}${pct.toFixed(fractionDigits)}%`;
}

/** 格式化延迟毫秒数。 */
export function formatLatencyMs(value: number | null | undefined): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "—";
  return `${value.toFixed(0)} ms`;
}

/** 格式化秒数指标。 */
export function formatSecondsMetric(value: number | null | undefined): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "—";
  return `${value.toFixed(1)}s`;
}

/** 格式化进程 CPU 百分比。 */
export function formatProcessCpu(value: number | null | undefined): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "—";
  return `${value.toFixed(1)}%`;
}

/** 进程来源转中文描述。 */
export function formatProcessSource(value: string | undefined): string | null {
  if (!value) return null;
  if (value.startsWith("listening_port:")) return `监听端口 ${value.slice("listening_port:".length)}`;
  if (value === "heartbeat") return "心跳记录";
  if (value === "synthetic_probe") return "状态探测";
  return value;
}

/** 进程状态转中文标签。 */
export function processStatusLabel(value: string): string {
  if (serviceOk(value)) return "健康";
  if (value === "stale") return "心跳过期";
  if (value === "down") return "离线";
  if (value === "unknown") return "未知";
  return value;
}

/** 进程状态转 CSS 样式类名。 */
export function processStatusTone(value: string): string {
  if (serviceOk(value)) return "is-ok";
  if (value === "stale" || value === "warning") return "is-warning";
  if (value === "down" || value === "failed" || value === "error") return "is-danger";
  return "is-muted";
}

/** 队列任务类型转中文标签。 */
export function queueKindLabel(value: string): string {
  if (value === "backtest") return "回测";
  if (value === "ingestion") return "行情导入";
  return value || "任务";
}

// ── 行情导入任务格式化（从 market-data-view 提取） ──────────────────────

/** 导入任务耗时格式化。 */
export function formatJobDuration(job: MarketDataIngestionJob): string {
  const liveElapsed = Number(job.summary_json?.elapsed_seconds);
  if (Number.isFinite(liveElapsed) && liveElapsed > 0 && !job.completed_at) {
    return formatDuration(liveElapsed);
  }
  const started = Date.parse(job.requested_at || "");
  const ended = Date.parse(job.completed_at || "");
  if (!Number.isFinite(started) || !Number.isFinite(ended) || ended < started) return "—";
  const seconds = Math.round((ended - started) / 1000);
  return formatDuration(seconds);
}

/** 导入任务进度格式化。 */
export function formatJobProgress(job: MarketDataIngestionJob): string {
  const progressCompleted = Number(job.summary_json?.progress_completed_units);
  const progressTotal = Number(job.summary_json?.progress_total_units);
  if (Number.isFinite(progressCompleted) && Number.isFinite(progressTotal) && progressTotal > 0) {
    return `${progressCompleted.toLocaleString()} / ${progressTotal.toLocaleString()}`;
  }
  // 优先显示 summary_json 中的逐合约进度（pipeline 场景下父任务的
  // targets_total 只有 3，而实际要处理上百个合约）。
  const symbolsProcessed = Number(job.summary_json?.symbols_processed);
  const symbolsTotal = Number(job.summary_json?.symbols_total);
  if (Number.isFinite(symbolsProcessed) && Number.isFinite(symbolsTotal) && symbolsTotal > 0) {
    return `${symbolsProcessed.toLocaleString()} / ${symbolsTotal.toLocaleString()}`;
  }
  if (job.targets_total <= 0) return "—";
  return `${job.targets_completed.toLocaleString()} / ${job.targets_total.toLocaleString()}`;
}

export function readJobProgressPercent(job: MarketDataIngestionJob): number {
  const progressPercent = Number(job.summary_json?.progress_percent);
  if (Number.isFinite(progressPercent)) {
    return Math.max(0, Math.min(100, Math.round(progressPercent)));
  }
  const symbolsProcessed = Number(job.summary_json?.symbols_processed);
  const symbolsTotal = Number(job.summary_json?.symbols_total);
  if (Number.isFinite(symbolsProcessed) && Number.isFinite(symbolsTotal) && symbolsTotal > 0) {
    return Math.max(0, Math.min(100, Math.round((symbolsProcessed / symbolsTotal) * 100)));
  }
  if (job.targets_total <= 0) return 0;
  return Math.max(0, Math.min(100, Math.round((job.targets_completed / job.targets_total) * 100)));
}

export function formatJobEta(job: MarketDataIngestionJob): string {
  const etaSeconds = Number(job.summary_json?.eta_seconds);
  if (!Number.isFinite(etaSeconds) || etaSeconds <= 0) return "—";
  return formatDuration(etaSeconds);
}

export function readJobCurrentSymbol(job: MarketDataIngestionJob): string {
  const current = String(job.summary_json?.current_symbol ?? "").trim().toUpperCase();
  if (current) return current;
  const completed = String(job.summary_json?.last_completed_symbol ?? "").trim().toUpperCase();
  return completed;
}

export function readJobProcessSkipCount(job: MarketDataIngestionJob): number {
  const rawValue = job.job_type === "macro_data_sync"
    ? job.summary_json?.series_skipped_by_process_date
    : job.summary_json?.symbols_skipped_by_process_date;
  const value = Number(rawValue);
  if (!Number.isFinite(value) || value <= 0) return 0;
  return Math.round(value);
}

export function formatJobProcessSkip(job: MarketDataIngestionJob): string {
  const count = readJobProcessSkipCount(job);
  if (count <= 0) return "";
  const unit = job.job_type === "macro_data_sync" ? "序列" : "合约";
  return `跳过 ${count.toLocaleString()} ${unit}`;
}
