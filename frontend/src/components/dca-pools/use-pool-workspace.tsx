"use client";

import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { message } from "antd";
import { poolColumns } from "@/components/dca-pool-columns";
import { apiFetch } from "@/lib/api";
import type { SymbolPoolOptions } from "@/lib/api-types/market-data";
import { usePoolResource } from "@/hooks/use-dca-pools";
import { DEFAULT_DCA_PARAMETERS, normalizeDcaParameters, type DcaParameters } from "@/lib/dca-config-rules";
import { sanitizeSavedParameters } from "@/lib/dca-presets";
import { poolSortOptions } from "@/lib/dca-pool-metrics";
import { buildPoolResultsCsv, buildPoolResultsMarkdown, downloadTextFile } from "@/lib/dca-export";
import { fetchAllPoolRows } from "@/lib/dca-pool-insights";
import { isPoolActive, poolDates, type PoolJob, type PoolMode, type PoolRow, type PoolStrategy, type PoolResults } from "@/lib/dca-pools";
import type { RollingStartStep } from "@/lib/dca-rolling";

export const DEFAULT_POOL_PARAMETERS = { ...DEFAULT_DCA_PARAMETERS, base_amount: 1000 };
export const POOL_MONTH_PRESETS = [[3, "3月"], [6, "6月"], [12, "1年"], [24, "2年"], [36, "3年"], [60, "5年"]] as const;
const activeJob = (job: PoolJob) => isPoolActive(job.status);
const activeJobs = (data: { items: PoolJob[] }) => data.items.some(activeJob);

export function subscribeStorage(callback: () => void) {
  window.addEventListener("storage", callback);
  return () => window.removeEventListener("storage", callback);
}
function subscribeVisibility(callback: () => void) {
  document.addEventListener("visibilitychange", callback);
  return () => document.removeEventListener("visibilitychange", callback);
}
const visibleSnapshot = () => document.visibilityState === "visible";

export function usePoolWorkspace({ mode, active, parameters, setParameters }: {
  mode: PoolMode; active: boolean; parameters: DcaParameters; setParameters: (next: DcaParameters) => void;
}) {
  const [notifications, notificationContext] = message.useMessage();
  const visible = useSyncExternalStore(subscribeVisibility, visibleSnapshot, () => true);
  const polling = active && visible;
  const [selectedPool, setPool] = useState<string>();
  const [strategy, setStrategy] = useState<PoolStrategy>("fixed");
  const [startStep, setStartStep] = useState<RollingStartStep>("daily");
  const [dates, setDates] = useState(() => poolDates());
  const [datePreset, setDatePreset] = useState("36");
  const [selectedJobId, setJobId] = useState<string | null>();
  const savedJobId = useSyncExternalStore(subscribeStorage, () => {
    try { return localStorage.getItem(`dca-pools:${mode}`) ?? undefined; } catch { return undefined; }
  }, () => undefined);
  const jobId = selectedJobId === undefined ? savedJobId : selectedJobId ?? undefined;
  const [page, setPage] = useState(1);
  const [months, setMonths] = useState(24);
  const [monthDraft, setMonthDraft] = useState<number | null>(24);
  const [query, setQuery] = useState("");
  const [currency, setCurrency] = useState("");
  const [status, setStatus] = useState("");
  const [sort, setSort] = useState(mode === "history" ? "return_pct" : "win_rate_pct");
  const [descending, setDescending] = useState(true);
  const [density, setDensity] = useState<"compact" | "full">("compact");
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [draftRevision, setDraftRevision] = useState(0);
  const [revision, setRevision] = useState(0);
  const [error, setError] = useState<string>();
  const [busy, setBusy] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<string>();
  const [detailSelection, setDetailSelection] = useState<{ row: PoolRow; job: PoolJob; strategy: PoolStrategy; months: number }>();
  const [exportProgress, setExportProgress] = useState<{ loaded: number; total: number }>();
  const exportController = useRef<AbortController | null>(null);
  const pools = usePoolResource<SymbolPoolOptions>("/api/symbol-pools", 0, revision, active);
  const pool = selectedPool ?? pools.data?.items.find(item => item.key === "global_indices")?.key;
  const jobs = usePoolResource<{ items: PoolJob[] }>(`/api/dca-pools/jobs?mode=${mode}`, 4000, revision, polling, activeJobs);
  const jobResource = usePoolResource<PoolJob>(jobId ? `/api/dca-pools/jobs/${jobId}` : null, 2000, revision, polling, activeJob);
  const job = jobResource.data;
  const search = new URLSearchParams({ strategy, months: String(months), page: String(page), page_size: "20", query, currency, status, sort, descending: String(descending) });
  const rows = usePoolResource<PoolResults>(jobId ? `/api/dca-pools/jobs/${jobId}/results?${search}` : null,
    job && isPoolActive(job.status) ? 2000 : 0, revision + (job?.completed ?? 0), polling);
  useEffect(() => {
    if (monthDraft == null || months === monthDraft || monthDraft < 3 || monthDraft > 1200) return;
    const timeout = setTimeout(() => { setMonths(Math.round(monthDraft)); setPage(1); }, 300);
    return () => clearTimeout(timeout);
  }, [monthDraft, months]);
  useEffect(() => () => exportController.current?.abort(), [active, jobId, strategy, months, query, currency, status, sort, descending]);

  function chooseMonths(value: number | null) {
    const next = value == null ? months : Math.min(1200, Math.max(3, Math.round(value)));
    setMonthDraft(next);
    setMonths(next);
    setPage(1);
  }
  function selectJob(id: string | null) {
    setJobId(id); setPage(1); setDetailSelection(undefined); setDeleteError(undefined);
    try {
      if (id) localStorage.setItem(`dca-pools:${mode}`, id);
      else localStorage.removeItem(`dca-pools:${mode}`);
    } catch { /* 任务保存在服务端。 */ }
  }
  function cloneJobToDraft(source: PoolJob, targetMode = mode) {
    setPool(source.pool_key);
    setParameters(normalizeDcaParameters(sanitizeSavedParameters(source.parameters, DEFAULT_POOL_PARAMETERS), `pool-${targetMode}`));
    if (source.parameters.start_date && source.parameters.end_date) {
      setDates({ start: source.parameters.start_date, end: source.parameters.end_date });
      setDatePreset("custom");
    }
    if (source.parameters.start_step) setStartStep(source.parameters.start_step);
    setError(undefined);
    setDraftRevision(value => value + 1);
    setSettingsOpen(true);
  }
  async function action(path: string, body?: object) {
    setBusy(true); setError(undefined);
    try {
      const result = await apiFetch<PoolJob>(path, { method: "POST", body: body ? JSON.stringify(body) : undefined,
        headers: { "Content-Type": "application/json" }, retries: 0 });
      selectJob(result.id); setRevision(value => value + 1);
      if (path === "/api/dca-pools/jobs") setSettingsOpen(false);
    } catch (e) { setError(e instanceof Error ? e.message : "操作失败"); }
    finally { setBusy(false); }
  }
  function submit(next: DcaParameters) {
    return action("/api/dca-pools/jobs", { ...next, pool_key: pool, mode,
      ...(mode === "history" ? { start_date: dates.start, end_date: dates.end } : { start_step: startStep }) });
  }
  async function deleteJob(id: string) {
    setBusy(true); setDeleting(true); setDeleteError(undefined);
    try {
      await apiFetch(`/api/dca-pools/jobs/${id}`, { method: "DELETE", retries: 0 });
      selectJob(null); setRevision(value => value + 1);
    } catch (e) { setDeleteError(e instanceof Error ? e.message : "删除任务失败，请重试。"); }
    finally { setBusy(false); setDeleting(false); }
  }
  async function exportAll(format: "csv" | "md") {
    if (!job || exportController.current) return;
    const controller = new AbortController();
    exportController.current = controller;
    setExportProgress({ loaded: 0, total: rows.data?.total ?? 0 });
    try {
      const all = await fetchAllPoolRows({ jobId: job.id, strategy, months, query, currency, status, sort, descending, signal: controller.signal,
        onProgress: (loaded, total) => setExportProgress({ loaded, total }) });
      controller.signal.throwIfAborted();
      const content = format === "csv" ? buildPoolResultsCsv(all, mode, strategy) : buildPoolResultsMarkdown(job, all, strategy, months);
      downloadTextFile(`dca-pool-${job.pool_key}-${mode}.${format}`, content, format === "csv" ? "text/csv;charset=utf-8" : "text/markdown;charset=utf-8");
    } catch (reason) {
      if (!controller.signal.aborted) void notifications.error(reason instanceof Error ? reason.message : "导出失败，请重试。");
    } finally {
      exportController.current = null;
      setExportProgress(undefined);
    }
  }
  function openDetail(row: PoolRow) {
    if (job) setDetailSelection({ row, job, strategy, months });
  }
  function openSymbol(symbol: string) {
    const row = rows.data?.items.find(item => item.symbol === symbol);
    if (row) { openDetail(row); return; }
    const entry = rows.data?.summary?.scatter_points.find(item => item.symbol === symbol)
      ?? [...(rows.data?.summary?.top_performers ?? []), ...(rows.data?.summary?.bottom_performers ?? [])].find(item => item.symbol === symbol);
    if (entry) openDetail({ ...entry, status: "succeeded", reason: null, progress: 100, data_start_date: null,
      data_end_date: null, fingerprint: null, model_version: null });
  }
  const columns = poolColumns({ mode, sort, descending, job, strategy, months, density, rows: rows.data?.items, onDetail: openDetail });
  const extraSortOptions = poolSortOptions(mode, strategy, job?.parameters.risk_free_rate_pct);
  const referenceSymbol = job?.parameters.reference_symbol ?? parameters.reference_symbol;
  return {
    jobId, selectJob, busy, jobs, job, rows, action, deleting, deleteJob, setError, setSettingsOpen,
    months, strategy, referenceSymbol, currency, sort, deleteError, query, setQuery, setPage, setCurrency,
    status, setStatus, setStrategy, setDetailSelection, setSort, setDescending, monthDraft, setMonthDraft, chooseMonths, extraSortOptions,
    descending, settingsOpen, error, pools, setRevision, columns, page, parameters,
    setParameters, startStep, setStartStep, pool, dates, setPool, datePreset, setDatePreset, setDates,
    detailSelection, cloneJobToDraft, draftRevision, density, setDensity, exportAll, exportProgress, openSymbol, submit, notificationContext,
  };
}
