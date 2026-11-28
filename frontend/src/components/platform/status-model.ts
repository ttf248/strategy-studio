
import { type ReactNode } from "react";

import type { PlatformProcess, PlatformStatus } from "@/lib/api-types/platform";


import { serviceOk, formatServiceLabel } from "@/lib/format-utils";

// 与后端 strategy_studio.domains.platform_ops.health.SERVICE_DISPLAY_NAMES 对齐，
// 让前端展示"API Service/Worker Service/..."人类可读名，而不是原始 row.name 进程名。
export const serviceDisplayNames: Record<string, string> = {
  api: "API Service",
  worker: "Worker Service",
  frontend: "Frontend Proxy",
  database: "Database (PostgreSQL)",
};

// 短角色标签（表格第二列），与设计稿的 API/Worker/Proxy/Database 对齐。
export const serviceRoleLabels: Record<string, string> = {
  api: "API",
  worker: "Worker",
  frontend: "Proxy",
  database: "Database",
};

export function processDisplayName(serviceName: string, fallback: string): string {
  return serviceDisplayNames[serviceName] || fallback || formatServiceLabel(serviceName);
}

export function processRoleLabel(serviceName: string, fallback: string | null | undefined): string {
  if (fallback && fallback.length <= 16 && !fallback.includes(".")) {
    return serviceRoleLabels[serviceName] ?? fallback;
  }
  return serviceRoleLabels[serviceName] ?? formatServiceLabel(serviceName);
}

export type OverviewCard = {
  key: string;
  title: string;
  icon: ReactNode;
  statusLabel: string;
  statusTone: "tone-success" | "tone-warning" | "tone-danger" | "tone-brand";
  metrics: Array<{
    label: string;
    value: string;
    valueClassName?: string;
  }>;
  footer: ReactNode;
};

export type DatabaseDiagnostics = {
  status?: string;
  url?: string;
  url_source?: string;
  configured_database?: string;
  current_database?: string;
  table_count?: number;
  table_preview?: string[];
  alembic_revision?: string | null;
  alembic_head?: string | null;
  migration_state?: string;
  active_connections?: number | null;
  server_max_connections?: number | string | null;
  runtime?: {
    slow_queries?: number | null;
    replication_lag_seconds?: number | null;
    availability_pct?: number | null;
  };
  summary?: {
    total: number;
    ok: number;
    warning: number;
    error: number;
    unknown: number;
  };
  checks?: Array<{ key: string; label: string; status: string; detail: string }>;
  error?: string;
  failure_stage?: string;
};

export type CleanupAgedJobsResult = {
  older_than_days: number;
  cutoff_at: string;
  deleted_backtest_jobs: number;
  deleted_ingestion_jobs: number;
  deleted_export_records: number;
  deleted_files: string[];
  summary?: {
    deleted_jobs: number;
    deleted_records: number;
    deleted_files: number;
    total_deleted: number;
  };
  scope?: {
    retention_days: number;
    terminal_backtest_statuses: string[];
    terminal_ingestion_statuses: string[];
    includes_report_exports: boolean;
  };
};

export type PlatformMetadata = {
  market_data?: {
    providers?: Array<{ key: string; label: string }>;
    sync_modes?: Array<{ key: string; label: string; description?: string }>;
    sources?: Array<{
      key: string;
      label: string;
      kind: string;
      status: string;
      intervals?: string[];
      schedule_ids?: string[];
      description?: string;
    }>;
  };
  macro_data?: {
    sources?: Array<{
      key: string;
      label: string;
      kind: string;
      status: string;
      series?: Array<{ key: string; code: string; name: string; region: string; category: string; unit: string }>;
    }>;
  };
  services?: Array<{ key: string; label: string; role: string; description: string }>;
};

export function shouldRefreshPlatformStatus(status: PlatformStatus | null): boolean {
  if (!status) return true;
  const queue = status.queue ?? {};
  return (
    !serviceOk(status.api.status) ||
    !serviceOk(status.frontend.status) ||
    !serviceOk(status.database.status) ||
    Number(queue.running ?? 0) > 0 ||
    Number(queue.queued ?? 0) > 0 ||
    Number(queue.cancel_requested ?? 0) > 0
  );
}

// 把后端返回的全量进程按 service_name 聚合：同服务的多个进程实例合并成 1 行主行
// + N 行子行。主行 CPU 取 max（最坏情况先暴露）、内存取 sum（资源占用总量）；
// 出现多实例时用 `× N` 徽章提示，其它 PID 在二级子行展开。这样原表格里
// 同一服务重复 3~4 行、列宽被挤崩的问题收敛到 1 行 + 可选展开。
export type AggregatedProcessGroup = {
  serviceName: string;
  primary: PlatformProcess;
  instances: PlatformProcess[];
  cpuMax: number | null;
  memorySumMb: number | null;
};

export function aggregateProcessesByService(rows: PlatformProcess[]): AggregatedProcessGroup[] {
  const groups = new Map<string, PlatformProcess[]>();
  for (const row of rows) {
    const key = row.service_name || row.name || "unknown";
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key)!.push(row);
  }
  return Array.from(groups.entries())
    .map(([serviceName, instances]) => {
      // 主进程：按 last_seen_at 取最新一条；空值退回到 started_at / 列表末尾。
      const primary = instances.reduce((latest, current) => {
        const latestTime = String(latest.last_seen_at || latest.created_at || "");
        const currentTime = String(current.last_seen_at || current.created_at || "");
        return currentTime > latestTime ? current : latest;
      });
      const cpuValues = instances.map((item) => item.cpu_percent).filter((v): v is number => typeof v === "number");
      const memValues = instances.map((item) => item.memory_mb).filter((v): v is number => typeof v === "number");
      return {
        serviceName,
        primary,
        instances,
        cpuMax: cpuValues.length > 0 ? Math.max(...cpuValues) : null,
        memorySumMb: memValues.length > 0 ? memValues.reduce((sum, v) => sum + v, 0) : null,
      };
    })
    .sort((left, right) => left.serviceName.localeCompare(right.serviceName));
}

export function parseLogLevel(line: string): string {
  const upper = line.toUpperCase();
  if (upper.includes("ERROR")) return "ERROR";
  if (upper.includes("WARN")) return "WARN";
  if (upper.includes("INFO")) return "INFO";
  return "LOG";
}

export function diagnosticTone(value: string | undefined): string {
  if (value === "ok") return "is-ok";
  if (value === "warning") return "is-warning";
  if (value === "error") return "is-danger";
  return "is-muted";
}

export function diagnosticStatusLabel(value: string | undefined): string {
  if (value === "ok") return "通过";
  if (value === "warning") return "告警";
  if (value === "error") return "异常";
  return "未知";
}
