"use client";


import { type PriceSyncMode, formatRuntimeIntervals, qualityPercent, buildPriceSyncPayload, buildSyncSuccessLabel, buildMacroSyncLabel } from "@/components/market-data/sync-model";

import { message } from "antd";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { apiFetch } from "@/lib/api";
import type { MarketCoverage, MarketDataDeleteResult, MarketDataIngestionJob, MarketDataIngestionJobBulkDeleteResult, MarketDataIngestionJobDeleteResult, MarketDataPageSummary, MarketDataTickerListResponse, MarketDataSyncOptions, MarketDataSymbolDiagnostics, MarketDataSyncEnqueueResult, MacroDataBatchSyncResult, MarketUniverseFreshness, SymbolPoolDetail } from "@/lib/api-types/market-data";
import { useApiResource } from "@/lib/api-resource";
import { useActivityRefresh } from "@/lib/use-activity-refresh";
import { createMarketDataInitialParameters } from "@/lib/market-data-initial-parameters";


import { type MarketDataSyncMode } from "@/components/market-data/sync-mode-tabs";


import { groupJobsByParent, hasActiveIngestionJobs, isActiveIngestionJobStatus } from "@/components/market-data/market-data-shared";
import { formatDateTime } from "@/lib/page-summary";

export const EMPTY_MARKET_COVERAGES: MarketCoverage[] = [];

export const EMPTY_AVAILABLE_MARKETS: NonNullable<MarketDataSyncOptions["available_markets"]> = [];

export const EMPTY_RECENT_INGESTION_JOBS: MarketDataPageSummary["recent_ingestion_jobs"] = [];

// 同样把 syncOptions?.available_symbol_sets / runtime_config 三个数组的 fallback
// 提到模块级：availableSymbolPools 直接喂 SymbolPoolSyncPanel（内联 .map 转
// Select options），runtimeIntervals / Indicators / Signals 参与 formatRuntimeIntervals
// 与 RuntimeConfigItemList，引用稳定避免下游 children 误判 props 变化。
export const EMPTY_AVAILABLE_SYMBOL_SETS: NonNullable<MarketDataSyncOptions["available_symbol_sets"]> = [];

export const EMPTY_RUNTIME_INTERVALS: string[] = [];

export type RuntimeIndicatorItem = NonNullable<MarketDataSyncOptions["runtime_config"]>["indicators"][number];

export type RuntimeSignalItem = NonNullable<MarketDataSyncOptions["runtime_config"]>["signals"][number];

export const EMPTY_RUNTIME_INDICATORS: RuntimeIndicatorItem[] = [];

export const EMPTY_RUNTIME_SIGNALS: RuntimeSignalItem[] = [];

// 顶部 5 KPI 与进度条都会读 priceSummary 的 5 个数字字段，stats 还在加载时退化为 0/— 占位，
// 避免 TS strict 模式下 ?. 链 + ?? fallback 写两遍。
export const EMPTY_PRICE_SUMMARY: MarketDataPageSummary["management_overview"]["price_summary"] = {
  total_symbols: 0,
  market_universe_symbol_count: 0,
  with_kline_symbol_count: 0,
  without_kline_symbol_count: 0,
  daily_bar_count: 0,
  minute_bar_counts: [],
  oldest_bar_date: "",
  latest_bar_date: "",
  freshness_floor_date: "",
  stale_interval_count: 0,
  health: "unknown",
  health_label: "—",
  interval_health: [],
  market_breakdown: [],
};

export function useMarketWorkspace() {
  const [secondaryDataEnabled, setSecondaryDataEnabled] = useState(false);
  const statsResource = useApiResource<MarketDataPageSummary>(
    "market-data:page-summary",
    "/api/market-data/page-summary",
  );
  const coveragesResource = useApiResource<MarketCoverage[]>(
    "market-data:coverages",
    "/api/market-data/coverages",
    { enabled: secondaryDataEnabled },
  );
  const syncOptionsResource = useApiResource<MarketDataSyncOptions>(
    "market-data:sync-options",
    "/api/market-data/sync-options",
    { enabled: secondaryDataEnabled },
  );
  const stats = statsResource.data;
  const coverages = coveragesResource.data ?? EMPTY_MARKET_COVERAGES;
  const syncOptions = syncOptionsResource.data;
  const loading = statsResource.loading;
  const loadError = statsResource.error;
  const [messageApi, contextHolder] = message.useMessage();
  const [submitting, setSubmitting] = useState(false);
  const [macroSubmitting, setMacroSubmitting] = useState<"fx" | "yield" | null>(null);
  const [syncMode, setSyncMode] = useState<MarketDataSyncMode>("pool");
  const [syncSymbol, updateSyncSymbol] = useState("");
  const [syncInstrumentName, setSyncInstrumentName] = useState("");
  const [selectedMarket, setSelectedMarket] = useState("");
  const [selectedPoolKey, setSelectedPoolKey] = useState("");
  const [poolManagerOpen, setPoolManagerOpen] = useState(false);
  const [syncInterval, updateSyncInterval] = useState("1d");
  const [initialParameters] = useState(() => createMarketDataInitialParameters({ setSymbol: updateSyncSymbol, setInterval: updateSyncInterval }));
  const { setSymbol: setSyncSymbol, setInterval: setSyncInterval } = initialParameters;
  const [diagnosticOpen, setDiagnosticOpen] = useState(false);
  const [diagnosticSymbol, setDiagnosticSymbol] = useState("");
  const [diagnosticLoading, setDiagnosticLoading] = useState(false);
  const [diagnosticResult, setDiagnosticResult] = useState<MarketDataSymbolDiagnostics | null>(null);
  const [deletingMarketData, setDeletingMarketData] = useState(false);
  const [deletingIngestionJobs, setDeletingIngestionJobs] = useState(false);
  const [ingestionJobsNotice, setIngestionJobsNotice] = useState<{ id: number; content: string } | null>(null);
  const ingestionJobsNoticeIdRef = useRef(0);
  const displayedIngestionJobsNoticeIdRef = useRef(0);
  // 市场合约代码表状态；按市场代码维度缓存，供低频"拉取市场合约代码"按钮与批量同步展示。
  const [marketUniverseFreshness, setMarketUniverseFreshness] = useState<Record<string, MarketUniverseFreshness>>({});
  const [refreshingMarketUniverse, setRefreshingMarketUniverse] = useState<string | null>(null);
  const [rebuildingCoverage, setRebuildingCoverage] = useState(false);
  const [marketTickerPage, setMarketTickerPage] = useState(1);
  const availableMarkets = syncOptions?.available_markets ?? EMPTY_AVAILABLE_MARKETS;
  const availableSymbolPools = syncOptions?.available_symbol_sets ?? EMPTY_AVAILABLE_SYMBOL_SETS;
  const effectiveSelectedPoolKey = selectedPoolKey
    || syncOptions?.default_symbol_set
    || availableSymbolPools[0]?.key
    || "";
  const selectedPoolResource = useApiResource<SymbolPoolDetail>(
    `symbol-pools:detail:${effectiveSelectedPoolKey}`,
    effectiveSelectedPoolKey ? `/api/symbol-pools/${encodeURIComponent(effectiveSelectedPoolKey)}` : "",
    { enabled: secondaryDataEnabled && Boolean(effectiveSelectedPoolKey) },
  );
  const selectedPoolDetail = selectedPoolResource.data;
  const effectiveSelectedMarket = (selectedMarket || availableMarkets[0]?.code || "US").trim().toUpperCase();
  const marketTickersResource = useApiResource<MarketDataTickerListResponse>(
    `market-data:market-tickers:${effectiveSelectedMarket}:${marketTickerPage}`,
    `/api/market-data/market-tickers?market=${encodeURIComponent(effectiveSelectedMarket)}&interval=1d&lookback=20&page=${marketTickerPage}&page_size=10`,
    { enabled: secondaryDataEnabled && Boolean(effectiveSelectedMarket) },
  );
  const marketTickers = marketTickersResource.data?.items ?? [];
  const marketTickersTotalCount = marketTickersResource.data?.total_count ?? 0;

  const freshnessMounted = useRef(true);
  const freshnessRequest = useRef<{ controller: AbortController; promise: Promise<Record<string, MarketUniverseFreshness> | null> } | null>(null);
  const fetchAllMarketUniverseFreshness = useCallback((): Promise<Record<string, MarketUniverseFreshness> | null> => {
    if (!freshnessMounted.current) return Promise.resolve(null);
    const pending = freshnessRequest.current;
    if (pending && !pending.controller.signal.aborted) return pending.promise;
    const controller = new AbortController();
    const promise: Promise<Record<string, MarketUniverseFreshness> | null> = apiFetch<{ items?: MarketUniverseFreshness[] }>(
      "/api/market-data/market-universe/freshness?market=all", { signal: controller.signal },
    ).then(data => {
      if (controller.signal.aborted || !Array.isArray(data.items)) return null;
      const map: Record<string, MarketUniverseFreshness> = {};
      for (const item of data.items) if (item?.market_code) map[item.market_code] = item;
      return map;
    }).catch(() => null).finally(() => {
      if (freshnessRequest.current?.promise === promise) freshnessRequest.current = null;
    });
    freshnessRequest.current = { controller, promise };
    return promise;
  }, []);
  useEffect(() => {
    freshnessMounted.current = true;
    return () => {
      freshnessMounted.current = false;
      freshnessRequest.current?.controller.abort();
    };
  }, []);

  useEffect(() => {
    const timer = window.setTimeout(() => setSecondaryDataEnabled(true), 1000);
    return () => window.clearTimeout(timer);
  }, []);

  // 唯一的活动刷新入口；保留 2s 周期与终态补刷，隐藏时暂停，恢复时立即追赶。
  useActivityRefresh({
    enabled: secondaryDataEnabled,
    active: hasActiveIngestionJobs(stats ?? null),
    intervalMs: 2000,
    resources: () => [
      { key: "summary", refresh: statsResource.refresh },
      { key: "coverages", refresh: coveragesResource.refresh },
      { key: `tickers:${effectiveSelectedMarket}:${marketTickerPage}`, refresh: marketTickersResource.refresh },
      { key: "options", refresh: syncOptionsResource.refresh },
      { key: "freshness", refresh: () => fetchAllMarketUniverseFreshness().then(map => { if (map) setMarketUniverseFreshness(map); }) },
    ],
  });

  // 拉全部市场码表状态，缓存到 state 让"按市场"tab 拿到 count + refreshed_at。
  useEffect(() => {
    if (!secondaryDataEnabled) return;
    if (availableMarkets.length === 0) return;
    let cancelled = false;
    const fetchAll = async () => {
      const map = await fetchAllMarketUniverseFreshness();
      if (cancelled || !map) return;
      setMarketUniverseFreshness(map);
    };
    void fetchAll();
    return () => {
      cancelled = true;
    };
  }, [availableMarkets.length, secondaryDataEnabled, fetchAllMarketUniverseFreshness]);

  useEffect(() => {
    if (!ingestionJobsNotice || ingestionJobsNotice.id === displayedIngestionJobsNoticeIdRef.current) return;
    displayedIngestionJobsNoticeIdRef.current = ingestionJobsNotice.id;
    messageApi.success(ingestionJobsNotice.content);
  }, [ingestionJobsNotice, messageApi]);

  async function refreshMarketUniverse(market: string): Promise<void> {
    const normalized = market.trim().toUpperCase();
    if (!normalized) return;
    setRefreshingMarketUniverse(normalized);
    try {
      const result = await apiFetch<{ ingestion_job_id: number }>(
        "/api/market-data/market-universe/refresh/enqueue",
        { method: "POST", body: JSON.stringify({ market: normalized }) },
      );
      messageApi.success(
        `${normalized} 市场合约代码拉取已提交，任务编号 #${result.ingestion_job_id}`,
      );
      // 立即刷新 stats，让新任务出现在同步历史面板。
      // 后续轮询逻辑会持续刷新 stats/coverages/freshness，直到任务完成。
      await statsResource.refresh();
    } catch (failure) {
      const detail = failure instanceof Error ? failure.message : `${normalized} 拉取失败`;
      messageApi.error(`${normalized} 市场合约代码拉取提交失败：${detail}`);
    } finally {
      setRefreshingMarketUniverse(null);
    }
  }

  async function runSync(modeOverride?: PriceSyncMode) {
    const mode = modeOverride ?? syncMode;
    if (mode === "macro") {
      messageApi.warning("宏观同步请使用宏观全量同步模式下的同步按钮");
      return;
    }
    const normalizedSymbol = syncSymbol.trim().toUpperCase();
    const normalizedMarket = effectiveSelectedMarket;
    if (mode === "single" && !normalizedSymbol) {
      messageApi.warning("请先选择或输入标的代码");
      return;
    }
    if (mode === "pool" && !effectiveSelectedPoolKey) {
      messageApi.warning("请先选择一个合约池");
      return;
    }
    if (mode === "market" && !normalizedMarket) {
      messageApi.warning("请先选择一个市场");
      return;
    }
    if (mode === "market" && normalizedMarket) {
      let freshness = marketUniverseFreshness[normalizedMarket];
      if (!freshness) {
        const latestFreshness = await fetchAllMarketUniverseFreshness();
        if (latestFreshness) {
          setMarketUniverseFreshness(latestFreshness);
          freshness = latestFreshness[normalizedMarket];
        }
      }
      if (!freshness || freshness.count === 0) {
        messageApi.warning(`${normalizedMarket} 还没有市场合约代码，请先点击“拉取市场合约代码”`);
        return;
      }
    }
    setSubmitting(true);
    try {
      const payload = buildPriceSyncPayload({
        mode,
        symbol: normalizedSymbol,
        market: normalizedMarket,
        poolKey: effectiveSelectedPoolKey,
      });
      const result = await apiFetch<MarketDataSyncEnqueueResult>("/api/market-data/sync", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      const label = buildSyncSuccessLabel({
        mode,
        symbol: normalizedSymbol,
        instrumentName: syncInstrumentName,
        market: normalizedMarket,
        poolName: selectedPoolDetail?.name ?? effectiveSelectedPoolKey,
      });
      messageApi.success(`已提交${label}，任务编号 #${result.ingestion_job_id}`);
      await Promise.all([
        statsResource.refresh(),
        coveragesResource.refresh(),
        marketTickersResource.refresh(),
        selectedPoolResource.refresh(),
      ]);
      // 延迟刷新：pipeline 同步需要一段时间处理，轮询守卫可能在任务
      // 状态翻转的瞬间停止而错过最终数据。这里在提交后 10s 和 60s
      // 各补刷一次，确保覆盖摘要（K 线数、市场维度统计）最终更新。
      window.setTimeout(() => {
        void statsResource.refresh();
        void coveragesResource.refresh();
        void marketTickersResource.refresh();
      }, 10_000);
      window.setTimeout(() => {
        void statsResource.refresh();
        void coveragesResource.refresh();
        void marketTickersResource.refresh();
      }, 60_000);
    } catch (failure) {
      messageApi.error(failure instanceof Error ? failure.message : "同步提交失败");
    } finally {
      setSubmitting(false);
    }
  }

  async function runMacroSync(category: "fx" | "yield") {
    setMacroSubmitting(category);
    try {
      const result = await apiFetch<MacroDataBatchSyncResult>("/api/macro-data/sync-batch", {
        method: "POST",
        body: JSON.stringify({ category }),
      });
      const label = buildMacroSyncLabel(category);
      messageApi.success(`已提交${label}全量同步，任务编号 #${result.ingestion_job_id}`);
      await statsResource.refresh();
      // 延迟补偿刷新：宏观同步需要逐序列下载，轮询守卫可能在状态翻转瞬间停止。
      window.setTimeout(() => {
        void statsResource.refresh();
      }, 10_000);
      window.setTimeout(() => {
        void statsResource.refresh();
      }, 60_000);
    } catch (failure) {
      messageApi.error(failure instanceof Error ? failure.message : "宏观同步提交失败");
    } finally {
      setMacroSubmitting(null);
    }
  }

  const rebuildCoverage = useCallback(async () => {
    setRebuildingCoverage(true);
    try {
      const result = await apiFetch<{ ingestion_job_id: number }>("/api/market-data/coverage-rebuild/enqueue", {
        method: "POST",
      });
      messageApi.success(`已提交覆盖摘要重建任务，任务编号 #${result.ingestion_job_id}`);
      await statsResource.refresh();
    } catch (failure) {
      messageApi.error(failure instanceof Error ? failure.message : "覆盖摘要重建提交失败");
    } finally {
      setRebuildingCoverage(false);
    }
  }, [messageApi, statsResource]);

  const loadDiagnosticFor = useCallback(async (symbol: string) => {
    if (!symbol) return;
    setDiagnosticLoading(true);
    try {
      const result = await apiFetch<MarketDataSymbolDiagnostics>(
        `/api/market-data/symbol-diagnostics?symbol=${encodeURIComponent(symbol)}&limit=20`,
      );
      setDiagnosticResult(result);
    } catch (failure) {
      messageApi.error(failure instanceof Error ? failure.message : "读取诊断失败");
    } finally {
      setDiagnosticLoading(false);
    }
  }, [messageApi]);

  const loadDiagnostic = useCallback(() => {
    const symbol = diagnosticSymbol.trim().toUpperCase();
    if (!symbol) {
      messageApi.warning("请输入标的代码");
      return;
    }
    void loadDiagnosticFor(symbol);
  }, [diagnosticSymbol, loadDiagnosticFor, messageApi]);

  const openDiagnosticsFor = useCallback((symbol: string) => {
    setDiagnosticSymbol(symbol);
    setDiagnosticOpen(true);
    void loadDiagnosticFor(symbol);
  }, [loadDiagnosticFor]);

  // openPreviewDiagnostics 闭包依赖 previewSymbol（声明在下方 state 派生之后），
  // 这里只放函数体；useCallback 的稳定版本在 previewSymbol 之后重新声明，
  // 保持传入 FocusJobCard / SyncRecentJobsSidebar 的引用稳定。

  const deleteSymbolData = useCallback(async (symbol: string) => {
    setDeletingMarketData(true);
    try {
      const result = await apiFetch<MarketDataDeleteResult>(
        `/api/market-data/instruments/${encodeURIComponent(symbol)}`,
        { method: "DELETE" },
      );
      messageApi.success(
        `已删除 ${result.symbol} 的合约数据：${result.series_deleted} 条序列 / ${result.bars_deleted.toLocaleString()} 根 K 线。`,
      );
      setDiagnosticResult(null);
      setDiagnosticOpen(false);
      await Promise.all([statsResource.refresh(), coveragesResource.refresh()]);
    } catch (failure) {
      messageApi.error(failure instanceof Error ? failure.message : "删除合约数据失败");
    } finally {
      setDeletingMarketData(false);
    }
  }, [coveragesResource, messageApi, statsResource]);

  const deleteIngestionJob = useCallback(async (jobId: number) => {
    setDeletingIngestionJobs(true);
    try {
      const result = await apiFetch<MarketDataIngestionJobDeleteResult>(
        `/api/market-data/ingestion-jobs/${jobId}`,
        { method: "DELETE" },
      );
      const relatedSuffix = result.deleted_job_count > 1 ? `，并清理 ${result.deleted_job_count - 1} 条关联执行记录` : "";
      messageApi.success(`已删除任务 #${jobId}${relatedSuffix}`);
      await statsResource.refresh();
    } catch (failure) {
      messageApi.error(failure instanceof Error ? failure.message : "删除导入任务失败");
    } finally {
      setDeletingIngestionJobs(false);
    }
  }, [messageApi, statsResource]);

  const forceStopIngestionJob = useCallback(async (jobId: number) => {
    setDeletingIngestionJobs(true);
    try {
      const result = await apiFetch<MarketDataIngestionJobDeleteResult>(
        `/api/market-data/ingestion-jobs/${jobId}?force=true`,
        { method: "DELETE" },
      );
      const relatedSuffix = result.deleted_job_count > 1 ? `，并清理 ${result.deleted_job_count - 1} 条关联执行记录` : "";
      messageApi.success(`已强制停止任务 #${jobId}${relatedSuffix}`);
      await statsResource.refresh();
    } catch (failure) {
      messageApi.error(failure instanceof Error ? failure.message : "强制停止导入任务失败");
    } finally {
      setDeletingIngestionJobs(false);
    }
  }, [messageApi, statsResource]);

  const cancelIngestionJob = useCallback(async (jobId: number) => {
    setDeletingIngestionJobs(true);
    try {
      const result = await apiFetch<{ job_id: number; status: string; changed: boolean }>(
        `/api/market-data/ingestion-jobs/${jobId}/cancel`,
        { method: "POST" },
      );
      if (result.changed) {
        messageApi.success(`已取消任务 #${jobId}`);
      } else {
        messageApi.info(`任务 #${jobId} 状态：${result.status}`);
      }
      await statsResource.refresh();
    } catch (failure) {
      messageApi.error(failure instanceof Error ? failure.message : "取消导入任务失败");
    } finally {
      setDeletingIngestionJobs(false);
    }
  }, [messageApi, statsResource]);

  const deleteAllIngestionJobs = useCallback(async () => {
    setDeletingIngestionJobs(true);
    try {
      const result = await apiFetch<MarketDataIngestionJobBulkDeleteResult>("/api/market-data/ingestion-jobs/bulk-delete", {
        method: "POST",
        body: JSON.stringify({ delete_all: true, force: true }),
      });
      const forcedCount = result.results.filter((item) => item.forced).length;
      const relatedSuffix = result.deleted_job_count > result.deleted_count
        ? `，并清理 ${result.deleted_job_count - result.deleted_count} 条关联执行记录`
        : "";
      const forceSuffix = forcedCount > 0 ? `，其中 ${forcedCount} 条为强制清理` : "";
      setIngestionJobsNotice({
        id: ++ingestionJobsNoticeIdRef.current,
        content: `已清空 ${result.deleted_count} 条任务${relatedSuffix}${forceSuffix}`,
      });
      await statsResource.refresh();
    } catch (failure) {
      messageApi.error(failure instanceof Error ? failure.message : "批量删除导入任务失败");
    } finally {
      setDeletingIngestionJobs(false);
    }
  }, [messageApi, statsResource]);

  const marketDataProviders = useMemo(
    () => (stats?.provider_summaries ?? []).filter((item) => item.provider_type !== "workflow"),
    [stats],
  );
  // recentJobs 直接取 stats 上的数组引用；当 stats 不变时引用稳定，
  // 下游 focusJob 的 useMemo 仅在 recentJobs 引用变化时重算。
  const recentJobs = stats?.recent_ingestion_jobs ?? EMPTY_RECENT_INGESTION_JOBS;
  const knownInstruments = useMemo(() => {
    const map = new Map<string, { symbol: string; name: string; exchange: string; intervals: string[] }>();
    for (const item of coverages) {
      const current = map.get(item.symbol);
      if (!current) {
        map.set(item.symbol, {
          symbol: item.symbol,
          name: item.name,
          exchange: item.exchange,
          intervals: [item.interval],
        });
        continue;
      }
      if (!current.intervals.includes(item.interval)) current.intervals.push(item.interval);
    }
    return Array.from(map.values());
  }, [coverages]);
  const marketSelectOptions = useMemo(
    () => availableMarkets.map((item) => ({
      label: `${item.label} · ${item.symbol_count}`,
      value: item.code || "",
    })),
    [availableMarkets],
  );
  const selectedCoverage = coverages.find((item) => item.symbol === syncSymbol.trim().toUpperCase() && item.interval === syncInterval) ?? null;
  const fallbackSymbol = syncSymbol.trim().toUpperCase();
  const dailyCoverages = useMemo(
    () => coverages.filter((item) => item.interval === "1d"),
    [coverages],
  );
  const focusCoverage = useMemo(() => {
    if (selectedCoverage) return selectedCoverage;
    const selectedDailyCoverage = fallbackSymbol
      ? dailyCoverages.find((item) => item.symbol === fallbackSymbol) ?? null
      : null;
    if (selectedDailyCoverage) return selectedDailyCoverage;
    return [...coverages].sort((left, right) => right.bar_count - left.bar_count)[0] ?? null;
  }, [coverages, dailyCoverages, fallbackSymbol, selectedCoverage]);
  const previewIdentity = coverages.find((item) => item.symbol === (focusCoverage?.symbol || fallbackSymbol)) ?? null;
  const selectedTicker = marketTickers.find((item) => item.symbol === fallbackSymbol) ?? null;
  const previewSymbol = focusCoverage?.symbol || fallbackSymbol || marketTickers[0]?.symbol || "SPY";
  const previewInterval = (focusCoverage?.interval ?? syncInterval) || "1d";
  const previewName = focusCoverage?.name ?? previewIdentity?.name ?? selectedTicker?.name ?? previewSymbol;

  // 把闭包依赖 previewSymbol 的 handler 放到 previewSymbol 之后，使 useCallback 的
  // 依赖数组能稳定收敛，避免 inline 闭包破坏子组件 memo 命中。
  const openPreviewDiagnostics = useCallback(() => {
    const symbol = previewSymbol.trim().toUpperCase();
    if (!symbol) {
      messageApi.warning("当前没有可诊断的样本");
      return;
    }
    openDiagnosticsFor(symbol);
  }, [messageApi, openDiagnosticsFor, previewSymbol]);
  const latestCompletedAt = stats?.header_summary.latest_completed_at
    ? formatDateTime(stats.header_summary.latest_completed_at)
    : "暂无完成记录";
  const providerLabel = marketDataProviders[0]?.provider_name ?? "Yahoo Finance";
  const coverageStart = focusCoverage?.start_time.slice(0, 10) ?? "—";
  const coverageEnd = focusCoverage?.end_time.slice(0, 10) ?? "—";
  const focusBarCount = focusCoverage?.bar_count ?? 0;
  const focusQualityPercent = qualityPercent(focusCoverage);
  const priceSummary = stats?.management_overview.price_summary ?? EMPTY_PRICE_SUMMARY;
  const macroSummary = stats?.management_overview.macro_summary;
  const groupedRecentJobs = useMemo(
    () => groupJobsByParent([...recentJobs].sort((left, right) => right.id - left.id)),
    [recentJobs],
  );
  // 把活跃任务判定 + 焦点任务选择合并到一次遍历。
  // 原来 activeJobCount / focusJob 两个 useMemo 各自 filter 一遍 + 各自 .some() 一遍，
  // N 条任务 × 2 遍 × .some() = ~2N 次状态判断；现在只跑 1 遍。
  const { activeJobCount, focusJob } = useMemo(() => {
    const activeGroups: typeof groupedRecentJobs = [];
    let resolvedFocus: MarketDataIngestionJob | null = null;
    for (const group of groupedRecentJobs) {
      const isActive = group.kind === "batch"
        ? isActiveIngestionJobStatus(group.parent.status) || group.children.some((child) => isActiveIngestionJobStatus(child.status))
        : isActiveIngestionJobStatus(group.job.status);
      if (isActive) activeGroups.push(group);
    }
    // 焦点：优先取活跃组的第一条；空闲时退回到最近一条任务。
    const focusSource = activeGroups[0] ?? groupedRecentJobs[0];
    if (focusSource) {
      resolvedFocus = focusSource.kind === "batch" ? focusSource.parent : focusSource.job;
    }
    return {
      activeJobCount: activeGroups.length,
      focusJob: resolvedFocus,
    };
  }, [groupedRecentJobs]);
  const currentSymbol = syncSymbol.trim().toUpperCase();
  const dailyCoverageSymbols = useMemo(
    () => new Set(coverages.filter((item) => item.interval === "1d").map((item) => item.symbol.toUpperCase())),
    [coverages],
  );
  const selectedPoolCoveredCount = useMemo(
    () => selectedPoolDetail?.members.filter((member) => dailyCoverageSymbols.has(member.symbol.toUpperCase())).length ?? 0,
    [dailyCoverageSymbols, selectedPoolDetail],
  );
  const selectedPoolMissingCount = Math.max(0, (selectedPoolDetail?.symbol_count ?? 0) - selectedPoolCoveredCount);
  const runtimeConfig = syncOptions?.runtime_config;
  const runtimeIntervals = runtimeConfig?.download_intervals ?? EMPTY_RUNTIME_INTERVALS;
  const runtimeIndicators = runtimeConfig?.indicators ?? EMPTY_RUNTIME_INDICATORS;
  const runtimeSignals = runtimeConfig?.signals ?? EMPTY_RUNTIME_SIGNALS;
  const runtimeSource = runtimeConfig?.source;
  const runtimeSourceLabel = runtimeSource?.is_default
    ? "内置默认配置"
    : runtimeSource?.label.split("/").at(-1) || "运行配置";
  const singleSyncHint = currentSymbol
    ? runtimeConfig
      ? `将为 ${currentSymbol} 同步 ${formatRuntimeIntervals(runtimeIntervals)}，重算 ${runtimeIndicators.length} 项指标和 ${runtimeSignals.length} 个信号。`
      : `正在读取 ${currentSymbol} 的运行配置。`
    : "先输入标的，再执行同步。";
  return {
    loading,
    stats,
    initialParameters,
    contextHolder,
    loadError,
    statsResource,
    priceSummary,
    latestCompletedAt,
    rebuildingCoverage,
    rebuildCoverage,
    macroSummary,
    effectiveSelectedMarket,
    setSelectedMarket,
    setSyncMode,
    setMarketTickerPage,
    syncMode,
    availableSymbolPools,
    effectiveSelectedPoolKey,
    selectedPoolDetail,
    selectedPoolResource,
    submitting,
    setSelectedPoolKey,
    runSync,
    setPoolManagerOpen,
    syncSymbol,
    setSyncSymbol,
    setSyncInstrumentName,
    knownInstruments,
    singleSyncHint,
    runtimeConfig,
    runtimeIntervals,
    runtimeIndicators,
    runtimeSignals,
    runtimeSource,
    runtimeSourceLabel,
    marketSelectOptions,
    marketUniverseFreshness,
    refreshingMarketUniverse,
    refreshMarketUniverse,
    macroSubmitting,
    runMacroSync,
    previewSymbol,
    previewName,
    providerLabel,
    previewInterval,
    selectedPoolMissingCount,
    focusCoverage,
    selectedPoolCoveredCount,
    coverageStart,
    coverageEnd,
    focusBarCount,
    focusQualityPercent,
    openPreviewDiagnostics,
    focusJob,
    cancelIngestionJob,
    forceStopIngestionJob,
    coverages,
    marketTickers,
    marketTickersTotalCount,
    marketTickerPage,
    marketTickersResource,
    setSyncInterval,
    recentJobs,
    activeJobCount,
    deletingIngestionJobs,
    deleteAllIngestionJobs,
    deleteIngestionJob,
    diagnosticOpen,
    diagnosticSymbol,
    diagnosticLoading,
    diagnosticResult,
    setDiagnosticOpen,
    setDiagnosticSymbol,
    loadDiagnostic,
    messageApi,
    deletingMarketData,
    deleteSymbolData,
    poolManagerOpen,
    syncOptionsResource,
    fetchAllMarketUniverseFreshness,
    setMarketUniverseFreshness,
  };
}
