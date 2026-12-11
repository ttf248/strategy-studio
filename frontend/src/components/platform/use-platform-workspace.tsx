"use client";


import { type DatabaseDiagnostics, type CleanupAgedJobsResult, type PlatformMetadata, shouldRefreshPlatformStatus, aggregateProcessesByService, parseLogLevel } from "@/components/platform/status-model";


import { message } from "antd";
import { useEffect, useMemo, useRef, useState } from "react";
import { apiFetch } from "@/lib/api";
import type { PlatformHealthCheck, PlatformLogs, PlatformProcess, PlatformStatus } from "@/lib/api-types/platform";
import { useApiResource } from "@/lib/api-resource";
import { useActivityRefresh } from "@/lib/use-activity-refresh";


import { type PlatformMode } from "@/components/platform/platform-mode-tabs";

import { formatByteSize } from "@/lib/format-utils";

// useApiResource 还在加载时 processesResource.data 是 null；
// 提到模块级让 `processesResource.data ?? []` 引用稳定，否则下方的
// useMemo/processes 数组依赖比较恒为 false。
export const EMPTY_PLATFORM_PROCESSES: PlatformProcess[] = [];

export function usePlatformWorkspace({ initialMode }: { initialMode?: PlatformMode } = {}) {
  // 当前一级模式：概览 / 服务进程 / 运行日志 / 诊断工具。
  // 由 URL 子路由或用户点击 Tabs 驱动，减少首屏同时渲染的区块数量。
  const [platformMode, setPlatformMode] = useState<PlatformMode>(initialMode ?? "overview");

  const logService = "all";
  const [logLevel, setLogLevel] = useState("all");
  const [logKeyword, setLogKeyword] = useState("");
  const [autoScrollLogs, setAutoScrollLogs] = useState(true);
  const [logModalOpen, setLogModalOpen] = useState(false);
  const [cleanupInFlight, setCleanupInFlight] = useState(false);
  const [cleanupResultOpen, setCleanupResultOpen] = useState(false);
  const [cleanupResult, setCleanupResult] = useState<CleanupAgedJobsResult | null>(null);
  const [databaseCheckOpen, setDatabaseCheckOpen] = useState(false);
  const [databaseCheckInFlight, setDatabaseCheckInFlight] = useState(false);
  const [databaseCheckPayload, setDatabaseCheckPayload] = useState<DatabaseDiagnostics | null>(null);
  const [metadataOpen, setMetadataOpen] = useState(false);
  const [metadataInFlight, setMetadataInFlight] = useState(false);
  const [metadataPayload, setMetadataPayload] = useState<PlatformMetadata | null>(null);
  // 新手引导保留在"更多运维操作"菜单，避免占用设计稿顶部主动作按钮位。
  const [quickStartOpen, setQuickStartOpen] = useState(false);
  // 设计稿"数据完整报告"按钮：拉取后端聚合的健康度/规模数据并下载 JSON。
  const [integrityReportInFlight, setIntegrityReportInFlight] = useState(false);
  // 设计稿"系统自检"按钮：调用 /api/platform/health-check 并弹窗展示检查项。
  const [healthCheckOpen, setHealthCheckOpen] = useState(false);
  const [healthCheckInFlight, setHealthCheckInFlight] = useState(false);
  const [healthCheckPayload, setHealthCheckPayload] = useState<PlatformHealthCheck | null>(null);

  async function runDatabaseCheck() {
    setDatabaseCheckInFlight(true);
    try {
      const result = await apiFetch<DatabaseDiagnostics>("/api/platform/database-check");
      setDatabaseCheckPayload(result);
      setDatabaseCheckOpen(true);
    } catch (failure) {
      messageApi.error(failure instanceof Error ? failure.message : "数据库诊断失败");
    } finally {
      setDatabaseCheckInFlight(false);
    }
  }

  async function runHealthCheck() {
    if (healthCheckInFlight) return;
    setHealthCheckInFlight(true);
    try {
      const result = await apiFetch<PlatformHealthCheck>("/api/platform/health-check");
      setHealthCheckPayload(result);
      setHealthCheckOpen(true);
    } catch (failure) {
      messageApi.error(failure instanceof Error ? failure.message : "系统自检失败");
    } finally {
      setHealthCheckInFlight(false);
    }
  }

  async function showPlatformMetadata() {
    setMetadataInFlight(true);
    try {
      const result = await apiFetch<PlatformMetadata>("/api/platform/metadata");
      setMetadataPayload(result);
      setMetadataOpen(true);
    } catch (failure) {
      messageApi.error(failure instanceof Error ? failure.message : "读取元信息失败");
    } finally {
      setMetadataInFlight(false);
    }
  }

  // 设计稿"数据完整报告"按钮：统一走后端导出，保证状态、队列、进程和日志来自同一生成窗口。
  async function downloadIntegrityReport() {
    if (integrityReportInFlight) return;
    setIntegrityReportInFlight(true);
    const hide = messageApi.loading("正在生成数据完整报告…", 0);
    try {
      const params = new URLSearchParams({
        range_preset: "6h",
        queue_detail_limit: "40",
        log_limit: "200",
      });
      const response = await window.fetch(`/api/platform/integrity-report/export?${params.toString()}`);
      if (!response.ok) throw new Error(`数据完整报告生成失败：HTTP ${response.status}`);
      const payload = await response.text();
      const disposition = response.headers.get("content-disposition") ?? "";
      const filenameMatch = disposition.match(/filename="([^"]+)"/);
      const filename = filenameMatch?.[1] || `platform-integrity-report-${new Date().toISOString().slice(0, 19).replace(/[:T]/g, "-")}.json`;
      const sectionCount = response.headers.get("x-integrity-section-count");
      downloadTextFile(payload, filename, "application/json;charset=utf-8");
      messageApi.success(`数据完整报告已下载${sectionCount ? `（${sectionCount} 段）` : ""}`);
    } catch (failure) {
      messageApi.error(failure instanceof Error ? failure.message : "生成数据完整报告失败");
    } finally {
      hide();
      setIntegrityReportInFlight(false);
    }
  }

  const [messageApi, contextHolder] = message.useMessage();
  const logViewportRef = useRef<HTMLDivElement | null>(null);
  const statusResource = useApiResource<PlatformStatus>(
    "platform:status",
    "/api/platform/status",
  );
  useActivityRefresh({ enabled: true, active: shouldRefreshPlatformStatus(statusResource.data), intervalMs: 5000,
    resources: () => [{ key: "status", refresh: statusResource.refresh, refreshOnStop: false }],
  });
  const processesResource = useApiResource<PlatformProcess[]>(
    "platform:processes",
    "/api/platform/processes",
    { enabled: platformMode === "processes" },
  );
  const logsResource = useApiResource<PlatformLogs>(
    `platform:logs:${logService}:${logLevel}:${logKeyword}`,
    `/api/platform/logs?service=${logService}&limit=200&level=${logLevel}&q=${encodeURIComponent(logKeyword)}`,
    { enabled: platformMode === "logs" },
  );
  const status = statusResource.data;
  const processes = useMemo(() => processesResource.data ?? EMPTY_PLATFORM_PROCESSES, [processesResource.data]);
  const logs = logsResource.data;
  const loading = statusResource.loading;
  const loadError = statusResource.error;

  const filteredLogEntries = useMemo(() => {
    if (logs?.entries?.length) {
      const keyword = logKeyword.trim().toLowerCase();
      // 后端不一定每条 entry 都填 timestamp 字段；当缺失时用 source_files[0].updated_at
      // 作为基准时间，按行号倒推得到一条近似的 timestamp，让日志列表能展示时间轴。
      // 注意：这是 UI 层的视觉补偿，不代表真正的写入时间，仅用于排查时的相对时序参考。
      const fallbackBase = (() => {
        const firstFile = logs.source_files?.[0];
        if (!firstFile?.updated_at) return null;
        const timestamp = Date.parse(firstFile.updated_at);
        return Number.isFinite(timestamp) ? timestamp : null;
      })();
      const totalEntries = logs.entries.length;
      return logs.entries
        .filter((entry) => !keyword || entry.raw.toLowerCase().includes(keyword))
        .map((entry, index) => {
          if (entry.timestamp || fallbackBase === null) return entry;
          const synthesized = new Date(fallbackBase - (totalEntries - 1 - index) * 1000).toISOString();
          return { ...entry, timestamp: synthesized };
        });
    }
    const lines = logs?.lines ?? [];
    const keyword = logKeyword.trim().toLowerCase();
    const filteredLines = keyword ? lines.filter((line) => line.toLowerCase().includes(keyword)) : lines;
    return filteredLines.map((line) => ({
      level: parseLogLevel(line),
      raw: line,
      service: logService,
      component: logService,
      message: line,
      timestamp: "",
    }));
  }, [logKeyword, logs]);
  const filteredLogLines = filteredLogEntries.map((entry) => entry.raw);
  const logWindowLimit = logs?.window?.limit ?? 200;
  const logReturnedCount = logs?.window?.returned_count ?? filteredLogEntries.length;
  const logSourceCount = logs?.window?.source_count ?? logs?.source_files?.length ?? (logs?.source ? 1 : 0);
  const logTailSummary = logs?.window?.tail
    ? `尾部窗口 ${formatByteSize(logs.window.tail_window_bytes)} / ${formatByteSize(logs.window.source_bytes)}${logs.window.truncated_head ? "，已截断更早日志" : ""}`
    : "";
  const logSourceSummary = logs?.source_files?.length
    ? [
        logs.source_files
          .map((item) => {
            const tailRange =
              typeof item.tail_start_byte === "number" && typeof item.tail_end_byte === "number"
                ? ` [${formatByteSize(item.tail_start_byte)}-${formatByteSize(item.tail_end_byte)}]`
                : "";
            return `${item.path}${tailRange}`;
          })
          .join("；"),
        logTailSummary,
      ].filter(Boolean).join(" · ")
    : logs?.source || "未找到日志文件";
  useEffect(() => {
    if (!autoScrollLogs || platformMode !== "logs") return;
    const viewport = logViewportRef.current;
    if (!viewport) return;
    viewport.scrollTop = viewport.scrollHeight;
  }, [autoScrollLogs, filteredLogEntries.length, platformMode]);
  const latestProcessRows = useMemo(() => {
    const sourceHeartbeats = status?.heartbeats ?? [];
    // 服务进程模式展示完整后端列表；概览卡片只取前 5 行。
    if (processes.length > 0) return processes;
    return sourceHeartbeats.map((item) => ({
      pid: item.pid,
      name: String(item.details?.process_name ?? item.service_name),
      service_name: item.service_name,
      role: item.service_name,
      status: item.status,
      created_at: item.started_at,
      last_seen_at: item.last_seen_at,
      cpu_percent: null,
      memory_mb: null,
      uptime_seconds: item.age_seconds,
      command_line: String(item.details?.command_line ?? "由平台心跳记录的常驻服务。"),
      process_source: "heartbeat",
    }));
  }, [processes, status?.heartbeats]);
  // 服务进程 Tab 用：按 service_name 聚合后的主行 + 子进程实例。
  // 同服务的多实例收敛为 1 行主行 + N-1 行子行，主行 CPU 取 max、内存取 sum。
  const aggregatedProcessGroups = useMemo(() => aggregateProcessesByService(latestProcessRows), [latestProcessRows]);
  const partialError = status
    ? [
        processesResource.error ? `本机服务列表读取失败：${processesResource.error}` : "",
        logsResource.error ? `日志读取失败：${logsResource.error}` : "",
      ].filter(Boolean).join("；") || null
    : null;

  async function refreshPlatform() {
    await Promise.all([statusResource.refresh(), processesResource.refresh(), logsResource.refresh()]);
  }

  async function handleCleanupAgedJobs() {
    if (cleanupInFlight) return;
    setCleanupInFlight(true);
    const hide = messageApi.loading("正在清理过期任务…", 0);
    try {
      const result = await apiFetch<CleanupAgedJobsResult>("/api/platform/jobs/cleanup", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ older_than_days: 90 }),
      });
      setCleanupResult(result);
      setCleanupResultOpen(true);
      hide();
      const summary = [
        `回测任务 ${result.deleted_backtest_jobs}`,
        `导入任务 ${result.deleted_ingestion_jobs}`,
        `导出记录 ${result.deleted_export_records}`,
        `落盘文件 ${result.deleted_files.length}`,
      ].join(" / ");
      messageApi.success(`已清理 >${result.older_than_days} 天的终态任务（${summary}）`);
      await refreshPlatform();
    } catch (failure) {
      hide();
      messageApi.error(failure instanceof Error ? failure.message : "清理过期任务失败");
    } finally {
      setCleanupInFlight(false);
    }
  }

  function downloadTextFile(payload: string, filename: string, mimeType = "text/plain;charset=utf-8") {
    if (typeof window === "undefined") return;
    const blob = new Blob([payload], { type: mimeType });
    const url = window.URL.createObjectURL(blob);
    const anchor = window.document.createElement("a");
    anchor.href = url;
    anchor.download = filename;
    anchor.click();
    window.URL.revokeObjectURL(url);
  }

  function localExportCurrentLogs() {
    const lines = filteredLogLines.length > 0 ? filteredLogLines : logs?.lines ?? [];
    const payload = lines.join("\n");
    const filename = `platform-${logService}-${new Date().toISOString().slice(0, 19).replace(/[:T]/g, "-")}.log`;
    downloadTextFile(payload, filename);
    messageApi.success(`已导出 ${lines.length} 行日志`);
  }

  async function exportCurrentLogs() {
    if (typeof window === "undefined") return;
    const params = new URLSearchParams({
      service: logService,
      limit: "500",
      level: logLevel,
      q: logKeyword,
    });
    try {
      const response = await window.fetch(`/api/platform/logs/export?${params.toString()}`);
      if (!response.ok) throw new Error(`日志导出失败：HTTP ${response.status}`);
      const payload = await response.text();
      const disposition = response.headers.get("content-disposition") ?? "";
      const filenameMatch = disposition.match(/filename="([^"]+)"/);
      const filename = filenameMatch?.[1] || `platform-${logService}-${new Date().toISOString().slice(0, 19).replace(/[:T]/g, "-")}.log`;
      const lineCount = response.headers.get("x-log-line-count");
      downloadTextFile(payload, filename);
      messageApi.success(`已导出 ${lineCount ?? "当前"} 行日志`);
    } catch {
      localExportCurrentLogs();
    }
  }
  return {
    loading,
    status,
    contextHolder,
    loadError,
    refreshPlatform,
    platformMode,
    setPlatformMode,
    partialError,
    healthCheckInFlight,
    runHealthCheck,
    exportCurrentLogs,
    setQuickStartOpen,
    downloadIntegrityReport,
    runDatabaseCheck,
    showPlatformMetadata,
    handleCleanupAgedJobs,
    databaseCheckInFlight,
    metadataInFlight,
    integrityReportInFlight,
    cleanupInFlight,
    quickStartOpen,
    cleanupResultOpen,
    setCleanupResultOpen,
    cleanupResult,
    databaseCheckOpen,
    setDatabaseCheckOpen,
    databaseCheckPayload,
    healthCheckOpen,
    setHealthCheckOpen,
    healthCheckPayload,
    metadataOpen,
    setMetadataOpen,
    metadataPayload,
    processesResource,
    aggregatedProcessGroups,
    filteredLogEntries,
    logWindowLimit,
    logReturnedCount,
    logSourceCount,
    logSourceSummary,
    logLevel,
    logKeyword,
    autoScrollLogs,
    logModalOpen,
    logViewportRef,
    setLogLevel,
    setLogKeyword,
    setAutoScrollLogs,
    setLogModalOpen,
  };
}
