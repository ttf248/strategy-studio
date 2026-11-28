"use client";

import { useState, useSyncExternalStore } from "react";


import { poolColumns } from "@/components/dca-pool-columns";
import { apiFetch } from "@/lib/api";
import type { SymbolPoolOptions } from "@/lib/api-types/market-data";
import { usePoolResource } from "@/hooks/use-dca-pools";
import { DEFAULT_DCA_PARAMETERS, type DcaParameters } from "@/components/market-data/dca-settings-form";


import { poolSortOptions } from "@/lib/dca-pool-metrics";
import { isPoolActive, poolDates, type PoolJob, type PoolMode, type PoolRow, type PoolStrategy, type PoolResults } from "@/lib/dca-pools";

export function subscribeStorage(callback: () => void) {
  window.addEventListener("storage", callback);
  return () => window.removeEventListener("storage", callback);
}

export function usePoolWorkspace({ mode }: { mode: PoolMode }) {
  const [selectedPool, setPool] = useState<string>();
  const [strategy, setStrategy] = useState<PoolStrategy>("fixed");
  const [parameters, setParameters] = useState<DcaParameters>({ ...DEFAULT_DCA_PARAMETERS, base_amount: 1000 });
  const [dates, setDates] = useState(() => poolDates());
  const [datePreset, setDatePreset] = useState("36");
  const [selectedJobId, setJobId] = useState<string | null>();
  const savedJobId = useSyncExternalStore(subscribeStorage, () => {
    try { return localStorage.getItem(`dca-pools:${mode}`) ?? undefined; } catch { return undefined; }
  }, () => undefined);
  const jobId = selectedJobId === undefined ? savedJobId : selectedJobId ?? undefined;
  const [page, setPage] = useState(1);
  const [months, setMonths] = useState(24);
  const [query, setQuery] = useState("");
  const [currency, setCurrency] = useState("");
  const [status, setStatus] = useState("");
  const [sort, setSort] = useState(mode === "history" ? "return_pct" : "win_rate_pct");
  const [descending, setDescending] = useState(true);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [revision, setRevision] = useState(0);
  const [error, setError] = useState<string>();
  const [busy, setBusy] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<string>();
  const [detailSelection, setDetailSelection] = useState<{ row: PoolRow; job: PoolJob; strategy: PoolStrategy; months: number }>();
  const pools = usePoolResource<SymbolPoolOptions>("/api/symbol-pools", 0, revision);
  const pool = selectedPool ?? pools.data?.items.find(p => p.key === "global_indices")?.key;
  const jobs = usePoolResource<{ items: PoolJob[] }>(`/api/dca-pools/jobs?mode=${mode}`, 4000, revision);
  const jobResource = usePoolResource<PoolJob>(jobId ? `/api/dca-pools/jobs/${jobId}` : null, 2000, revision);
  const job = jobResource.data;
  const search = new URLSearchParams({ strategy, months: String(months), page: String(page), page_size: "20", query, currency, status, sort, descending: String(descending) });
  const rows = usePoolResource<PoolResults>(jobId ? `/api/dca-pools/jobs/${jobId}/results?${search}` : null,
    job && isPoolActive(job.status) ? 2000 : 0, revision + (job?.completed ?? 0));
  function selectJob(id: string | null) {
    setJobId(id); setPage(1); setDetailSelection(undefined); setDeleteError(undefined);
    try {
      if (id) localStorage.setItem(`dca-pools:${mode}`, id);
      else localStorage.removeItem(`dca-pools:${mode}`);
    } catch { /* 任务保存在服务端。 */ }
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
  async function deleteJob(id: string) {
    setBusy(true); setDeleting(true); setDeleteError(undefined);
    try {
      await apiFetch(`/api/dca-pools/jobs/${id}`, { method: "DELETE", retries: 0 });
      selectJob(null); setRevision(value => value + 1);
    } catch (e) { setDeleteError(e instanceof Error ? e.message : "删除任务失败，请重试。"); }
    finally { setBusy(false); setDeleting(false); }
  }
  const columns = poolColumns({ mode, sort, descending, job, strategy, onDetail: row => { if (job) setDetailSelection({ row, job, strategy, months }); } });
  const extraSortOptions = poolSortOptions(mode, strategy);
  const referenceSymbol = job?.parameters.reference_symbol ?? parameters.reference_symbol;
  const update = <K extends keyof DcaParameters>(key: K, value: DcaParameters[K]) => setParameters(previous => ({ ...previous, [key]: value }));
  const valid = Boolean(pool && parameters.base_amount && parameters.weekdays.length && parameters.reference_symbol.trim() &&
    (mode === "rolling" || dates.start && dates.end && dates.start <= dates.end && dates.end <= poolDates().end));
  return {
    jobId,
    selectJob,
    busy,
    jobs,
    job,
    rows,
    action,
    deleting,
    deleteJob,
    setError,
    setSettingsOpen,
    months,
    strategy,
    referenceSymbol,
    currency,
    sort,
    deleteError,
    query,
    setQuery,
    setPage,
    setCurrency,
    status,
    setStatus,
    setStrategy,
    setDetailSelection,
    setSort,
    setDescending,
    setMonths,
    extraSortOptions,
    descending,
    settingsOpen,
    error,
    pools,
    jobResource,
    setRevision,
    columns,
    page,
    valid,
    parameters,
    pool,
    dates,
    setPool,
    datePreset,
    setDatePreset,
    setDates,
    update,
    detailSelection,
  };
}
