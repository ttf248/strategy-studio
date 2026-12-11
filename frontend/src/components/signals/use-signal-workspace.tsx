"use client";

import { Input, Modal, message } from "antd";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { apiFetch } from "@/lib/api";
import { invalidateApiResource, useApiResource } from "@/lib/api-resource";

import type { RecentSegmentEquityCurveResponse, RecentSegmentTradeRecordResponse, RecentSignalSegment, SignalEquityPoint, SignalSegmentOptionsResponse, SignalSegmentSearchResponse, SignalSegmentDirection, SignalSegmentFilterPayload, SignalSegmentFilterPreset, SignalTradeRecord } from "@/lib/api-types/signals";
import { resolvePresetApplication } from "@/lib/signal-segment-presets";
import { type KpiRowEntry } from "@/components/signals/kpi-table";

import { SignalEquityChart } from "@/components/signals/equity-chart";
import { SignalTradeRecords } from "@/components/signals/trade-records";

import { useSegmentBenchmarkReturns } from "@/components/signals/benchmark-period";
import { buildScopeOptions, cleanPayload, DEFAULT_DAYS, DEFAULT_DIRECTION, DEFAULT_SIGNAL_KEY, DEFAULT_SORT, describeWindow, EVENT_TYPE_FILTER_DEFAULT, parseScopeFilter, parseSort, type ScopeFilterValue, type SignalClosedFilter } from "@/components/signals/utils";

export type InsightTabKey = "equity" | "trades";

export const TRADE_RECORD_PAGE_SIZE = 10;

export const SIGNAL_OPTIONS_RESOURCE_KEY = "signal-segments-options";

// 同样给 SignalEquityChart / SignalTradeRecords 用：response 没到 / 为 null
// 时 ?? [] 会生成新数组，下游 useMemo 引用失效 → 重算 currency series / heatmap /
// benchmark / option / 全部 KPI。
export const EMPTY_EQUITY_POINTS: SignalEquityPoint[] = [];

export const EMPTY_TRADE_RECORDS: SignalTradeRecord[] = [];

// rawItems 同理：response 没到时 useMemo body 仍每 render 生成新 []，下游
// itemsWithBenchmark (SignalSegmentTable) + useSegmentBenchmarkReturns 的
// dateRange / benchmarkBySegmentId 都会跟着失效重算。
export const EMPTY_RAW_ITEMS: RecentSignalSegment[] = [];

// 侧栏三态轮转序列 (full → toolbar-collapsed → hidden → full)：
// 提到模块顶层避免每次 render 生成新数组 (会让 cycleSidebarMode 的 useCallback
// 引用失效 → SignalToolbar (React.memo) 跟着重渲染)。
export type SidebarMode = "full" | "toolbar-collapsed" | "hidden";

export const SIDEBAR_MODE_CYCLE: readonly SidebarMode[] = ["full", "toolbar-collapsed", "hidden"];

export function useSignalWorkspace() {
  const [messageApi, contextHolder] = message.useMessage();
  const [modalApi, modalHolder] = Modal.useModal();

  const [selectedSignalKey, setSelectedSignalKey] = useState(DEFAULT_SIGNAL_KEY);
  const [selectedScope, setSelectedScope] = useState<ScopeFilterValue>("");
  const [closedFilter, setClosedFilter] = useState<SignalClosedFilter>("all");
  const [days, setDays] = useState(DEFAULT_DAYS);
  const [startYear, setStartYear] = useState<number | null>(null);
  const [endYear, setEndYear] = useState<number | null>(null);
  // 日级窗口（YYYY-MM-DD）：signals 工具栏用 Slider.Range 调整；
  // 与 start_year/end_year 并存，三套互斥（date > year > days）。
  const [startDate, setStartDate] = useState<string | null>(null);
  const [endDate, setEndDate] = useState<string | null>(null);
  const [direction, setDirection] = useState<SignalSegmentDirection>(DEFAULT_DIRECTION);
  const [sort, setSort] = useState(DEFAULT_SORT);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState<number | null>(null);
  useEffect(() => {
    const media = window.matchMedia("(max-width: 1920px)");
    const update = () => { setPage(1); setPageSize(media.matches ? 12 : 16); };
    update();
    media.addEventListener("change", update);
    return () => media.removeEventListener("change", update);
  }, []);
  const [selectedPresetId, setSelectedPresetId] = useState<number | null>(null);
  const [savingPreset, setSavingPreset] = useState(false);
  const [deletingPresetId, setDeletingPresetId] = useState<number | null>(null);
  const [eventTypeFilter, setEventTypeFilter] = useState(EVENT_TYPE_FILTER_DEFAULT);
  const [minHoldingDays, setMinHoldingDays] = useState<number | undefined>(undefined);
  const [minReturn, setMinReturn] = useState<number | undefined>(undefined);
  const [minWinRate, setMinWinRate] = useState<number | undefined>(undefined);
  const [minSignalCount, setMinSignalCount] = useState<number | undefined>(undefined);
  const [capitalLimits, setCapitalLimits] = useState<Record<string, number | null>>({});
  const [activeInsightTab, setActiveInsightTab] = useState<InsightTabKey | null>("equity");
  const [tradeRecordPage, setTradeRecordPage] = useState(1);

  const useYearWindow = startYear !== null || endYear !== null;
  const useDateWindow = startDate !== null || endDate !== null;

  const filterParams = useMemo(() => {
    const { market, symbolPool } = parseScopeFilter(selectedScope);
    const params = new URLSearchParams();
    if (selectedSignalKey) params.set("signal_key", selectedSignalKey);
    if (market) params.set("market", market);
    if (symbolPool) params.set("symbol_pool", symbolPool);
    if (closedFilter !== "all") params.set("closed", closedFilter === "closed" ? "true" : "false");
    // 时间窗优先级：date_range > year_range > rolling_days
    if (useDateWindow) {
      if (startDate !== null) params.set("start_date", startDate);
      if (endDate !== null) params.set("end_date", endDate);
    } else if (useYearWindow) {
      if (startYear !== null) params.set("start_year", String(startYear));
      if (endYear !== null) params.set("end_year", String(endYear));
    } else {
      params.set("days", String(days));
    }
    if (direction !== "all") params.set("direction", direction);
    if (eventTypeFilter) params.set("event_type", eventTypeFilter);
    if (minHoldingDays !== undefined && minHoldingDays > 0) params.set("min_holding_days", String(minHoldingDays));
    if (minReturn !== undefined) params.set("min_direction_return", String(minReturn));
    if (minWinRate !== undefined) params.set("min_win_rate", String(minWinRate));
    if (minSignalCount !== undefined) params.set("min_signal_count", String(minSignalCount));
    const activeCapitalLimits = Object.fromEntries(
      Object.entries(capitalLimits).filter(([, v]) => v != null),
    );
    if (Object.keys(activeCapitalLimits).length > 0) {
      params.set("capital_limits", JSON.stringify(activeCapitalLimits));
    }
    return params;
  }, [
    closedFilter,
    days,
    direction,
    endDate,
    endYear,
    selectedScope,
    selectedSignalKey,
    startDate,
    startYear,
    useDateWindow,
    useYearWindow,
    eventTypeFilter,
    minHoldingDays,
    minReturn,
    minWinRate,
    minSignalCount,
    capitalLimits,
  ]);

  const [appliedFilterQuery, setAppliedFilterQuery] = useState(() => filterParams.toString());
  useEffect(() => {
    const timer = window.setTimeout(() => setAppliedFilterQuery(filterParams.toString()), 400);
    return () => window.clearTimeout(timer);
  }, [filterParams]);
  const appliedFilterParams = useMemo(() => new URLSearchParams(appliedFilterQuery), [appliedFilterQuery]);

  const requestPayload = useMemo(() => {
    const { sortBy, sortOrder } = parseSort(sort);
    const payload: Record<string, unknown> = { page, page_size: pageSize, sort_by: sortBy, sort_order: sortOrder };
    for (const [key, value] of appliedFilterParams.entries()) {
      if (key === "capital_limits") {
        payload.capital_limits = JSON.parse(value);
      } else if (["days", "start_year", "end_year", "min_holding_days", "min_signal_count"].includes(key)) {
        payload[key] = Number(value);
      } else if (["min_direction_return", "min_win_rate"].includes(key)) {
        payload[key] = Number(value);
      } else if (key === "closed") {
        payload.closed = value === "true";
      } else if (key === "signal_key") {
        payload.signal_keys = [value];
      } else {
        payload[key] = value;
      }
    }
    return payload;
  }, [appliedFilterParams, page, pageSize, sort]);
  const searchRequestInit = useMemo<RequestInit>(() => ({
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(requestPayload),
  }), [requestPayload]);


  const cacheKeySuffix = `${appliedFilterQuery}-${sort}-${page}-${pageSize}`;
  const summaryCacheKeySuffix = appliedFilterQuery;

  const filterKey = [
    selectedSignalKey, selectedScope, closedFilter, days, startYear, endYear, startDate, endDate,
    direction, eventTypeFilter, minHoldingDays, minReturn, minWinRate, minSignalCount,
    JSON.stringify(Object.entries(capitalLimits).filter(([, value]) => value != null)),
  ].join("|");
  const previousFilterKey = useRef(filterKey);
  useEffect(() => {
    if (previousFilterKey.current !== filterKey) {
      previousFilterKey.current = filterKey;
      setPage(1);
      setTradeRecordPage(1);
    }
  }, [filterKey]);

  const optionsResource = useApiResource<SignalSegmentOptionsResponse>(
    SIGNAL_OPTIONS_RESOURCE_KEY,
    "/api/signals/segments/options",
    { staleTimeMs: 5 * 60_000 },
  );
  const resource = useApiResource<SignalSegmentSearchResponse>(
    `signal-segments-${cacheKeySuffix}`,
    "/api/signals/segments/search",
    { enabled: pageSize !== null, requestInit: searchRequestInit },
  );
  const equityRequestInit = useMemo<RequestInit>(() => ({
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      ...requestPayload,
      page: 1,
      page_size: 1,
      resolution: "auto",
      query_key: resource.data?.query_key,
      data_version: resource.data?.data_version,
    }),
  }), [requestPayload, resource.data?.data_version, resource.data?.query_key]);
  const summaryResource = resource;
  const insightContainerRef = useRef<HTMLDivElement | null>(null);
  const [insightVisible, setInsightVisible] = useState(false);
  useEffect(() => {
    const node = insightContainerRef.current;
    if (!node || insightVisible) return;
    const observer = new IntersectionObserver(([entry]) => {
      if (entry.isIntersecting) {
        setInsightVisible(true);
        observer.disconnect();
      }
    }, { rootMargin: "240px" });
    observer.observe(node);
    return () => observer.disconnect();
  }, [insightVisible]);
  const equityCurveResource = useApiResource<RecentSegmentEquityCurveResponse>(
    `signal-segments-equity-${summaryCacheKeySuffix}-${resource.data?.data_version ?? 0}`,
    "/api/signals/segments/equity-curve/query",
    { enabled: insightVisible && resource.ready && activeInsightTab === "equity", requestInit: equityRequestInit },
  );
  const refreshSearch = resource.refresh;
  useEffect(() => {
    if (equityCurveResource.error?.includes("数据版本已从")) {
      void refreshSearch();
    }
  }, [equityCurveResource.error, refreshSearch]);
  const tradeRequestInit = useMemo<RequestInit>(() => ({
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ...requestPayload, page: tradeRecordPage, page_size: TRADE_RECORD_PAGE_SIZE,
      data_version: resource.data?.data_version, query_key: resource.data?.query_key }),
  }), [requestPayload, tradeRecordPage, resource.data?.data_version, resource.data?.query_key]);
  const tradeRecordResource = useApiResource<RecentSegmentTradeRecordResponse>(
    `signal-segments-trade-records-${summaryCacheKeySuffix}-${tradeRecordPage}-${TRADE_RECORD_PAGE_SIZE}-${resource.data?.data_version ?? 0}`,
    "/api/signals/segments/trade-records/query",
    { enabled: resource.ready && activeInsightTab === "trades", requestInit: tradeRequestInit },
  );

  useEffect(() => {
    if (tradeRecordResource.error?.includes("数据版本已从")) void refreshSearch();
  }, [tradeRecordResource.error, refreshSearch]);

  // 基准收益直接使用服务端已对齐的同段日期及复权价格。
  const rawItems = useMemo(() => resource.data?.items ?? EMPTY_RAW_ITEMS, [resource.data?.items]);
  const { benchmarkBySegmentId } = useSegmentBenchmarkReturns(rawItems);
  const itemsWithBenchmark = useMemo(
    () => rawItems.map((item) => ({
      ...item,
      benchmark: benchmarkBySegmentId[item.segment_id] ?? item.benchmark ?? null,
    })),
    [rawItems, benchmarkBySegmentId],
  );

  const signalOptions = useMemo(() => {
    const options = optionsResource.data?.signal_options ?? resource.data?.signal_options ?? [];
    if (options.some((item) => item.key === DEFAULT_SIGNAL_KEY)) return options;
    return [{ key: DEFAULT_SIGNAL_KEY, label: "Merla SMA6/SMA13 趋势" }, ...options];
  }, [optionsResource.data?.signal_options, resource.data?.signal_options]);

  const eventTypeOptions = useMemo(() => {
    return [{ value: "", label: "全部事件类型" }, ...(optionsResource.data?.event_type_options ?? resource.data?.event_type_options ?? []).map((item) => ({
      value: item.key,
      label: item.label,
    }))];
  }, [optionsResource.data?.event_type_options, resource.data?.event_type_options]);


  const scopeOptions = useMemo(() => buildScopeOptions({
    ...resource.data,
    market_options: optionsResource.data?.market_options ?? resource.data?.market_options,
    symbol_pool_options: optionsResource.data?.symbol_pool_options ?? resource.data?.symbol_pool_options,
  } as SignalSegmentSearchResponse), [optionsResource.data, resource.data]);
  const presetOptions = useMemo(
    () =>
      (optionsResource.data?.presets ?? resource.data?.presets ?? []).map((item) => ({
        value: item.id,
        label: item.name,
        payload: item.payload,
      })),
    [optionsResource.data?.presets, resource.data?.presets],
  );

  const summary = summaryResource.data?.summary;
  const windowDescriptor = useMemo(
    () =>
      describeWindow({
        days: summaryResource.data?.days ?? resource.data?.days ?? days,
        startYear: summaryResource.data?.start_year ?? resource.data?.start_year,
        endYear: summaryResource.data?.end_year ?? resource.data?.end_year,
        startDate: summaryResource.data?.start_date ?? resource.data?.start_date,
        endDate: summaryResource.data?.end_date ?? resource.data?.end_date,
        windowMode: summaryResource.data?.window_mode ?? resource.data?.window_mode,
      }),
    [
      summaryResource.data?.days,
      summaryResource.data?.start_year,
      summaryResource.data?.end_year,
      summaryResource.data?.start_date,
      summaryResource.data?.end_date,
      summaryResource.data?.window_mode,
      resource.data?.days,
      resource.data?.start_year,
      resource.data?.end_year,
      resource.data?.start_date,
      resource.data?.end_date,
      resource.data?.window_mode,
      days,
    ],
  );

  // 稳定 applyPreset，让 handleSelectPreset (useCallback) 引用稳定，
  // SignalToolbar (React.memo) 因此能在父级其它 state 变化时跳过函数体。
  // deps 都是稳定 setState / 模块级函数。
  const applyPreset = useCallback((payload: SignalSegmentFilterPayload) => {
    const resolved = resolvePresetApplication(payload);
    if (resolved.includeSignalKey) setSelectedSignalKey(resolved.signalKey);
    if (resolved.includeScope) setSelectedScope(resolved.scope);
    if (resolved.includeClosed) setClosedFilter(resolved.closedFilter);
    if (resolved.includeDirection) setDirection(resolved.direction);
    if (resolved.includeDays) setDays(resolved.days);
    setStartYear(resolved.startYear);
    setEndYear(resolved.endYear);
    setStartDate(resolved.startDate);
    setEndDate(resolved.endDate);
    setSort(resolved.sort);
    if (resolved.includeEventType) setEventTypeFilter(resolved.eventType);
    if (resolved.includeMinHoldingDays) setMinHoldingDays(resolved.minHoldingDays);
    if (resolved.includeMinReturn) setMinReturn(resolved.minReturn);
    if (resolved.includeMinWinRate) setMinWinRate(resolved.minWinRate);
    if (resolved.includeMinSignalCount) setMinSignalCount(resolved.minSignalCount);
    if (resolved.includeCapitalLimits) setCapitalLimits(resolved.capitalLimits);
  }, []);

  // buildPayloadSnapshot 已内联进 handleSavePresetClick，避免再做一层普通函数
  // 引用传进 useCallback deps (会触发 exhaustive-deps 警告)。

  const activePresetId = presetOptions.some((item) => item.value === selectedPresetId)
    ? selectedPresetId
    : null;
  const selectedPresetName = presetOptions.find((item) => item.value === activePresetId)?.label;

  // 侧栏三态轮转：full → toolbar-collapsed → hidden → full。
  // 由 SignalToolbar 内的 .signal-toolbar-toggle 触发逐级前进；隐藏态下父容器
  // 渲染一只「重展」按钮维持循环可达性。状态写入 localStorage，SSR 安全默认 full。
  // SidebarMode / SIDEBAR_MODE_CYCLE 在模块顶层声明，避免每次 render 生成新数组。
  const SIDEBAR_MODE_KEY = "signals.sidebarMode";
  const [sidebarMode, setSidebarMode] = useState<SidebarMode>("full");
  const sidebarModeHydratedRef = useRef(false);
  useEffect(() => {
    if (typeof window === "undefined") return;
    if (!sidebarModeHydratedRef.current) {
      sidebarModeHydratedRef.current = true;
      const stored = window.localStorage.getItem(SIDEBAR_MODE_KEY);
      if (stored === "full" || stored === "toolbar-collapsed" || stored === "hidden") {
        // eslint-disable-next-line react-hooks/set-state-in-effect
        setSidebarMode(stored);
      }
      return;
    }
    window.localStorage.setItem(SIDEBAR_MODE_KEY, sidebarMode);
  }, [sidebarMode]);

  // 稳定 trade 重试回调，给 SignalTradeRecords (React.memo) 喂引用稳定的 prop
  const handleTradeRecordRetry = useCallback(async () => {
    await tradeRecordResource.refresh();
  }, [tradeRecordResource]);

  // 稳定 segment table 回调，让 SignalSegmentTable (React.memo) 在父级
  // 其它 state 变化时能跳过 600+ 行重渲染
  const handleSegmentRefresh = useCallback(async () => {
    await resource.refresh();
  }, [resource]);
  const handleSegmentPageChange = useCallback((nextPage: number) => {
    setPage(nextPage);
  }, []);
  const handleSegmentSortChange = useCallback((nextSort: string) => {
    setPage(1);
    setSort(nextSort);
  }, []);

  // 稳定 toolbar 回调，让 SignalToolbar (React.memo) 在父级其它 state 变化
  // （API 响应、tab 切换、sidebar mode 等）时能跳过函数体
  const handleClearDateRange = useCallback(() => {
    setStartDate(null);
    setEndDate(null);
  }, []);
  const handleToolbarSortChange = useCallback((nextSort: string) => {
    setPage(1);
    setSort(nextSort);
  }, []);
  // 方案保存逻辑内联到 useCallback，避免再独立持有一个会被子 useCallback 引用的
  // 普通函数 (会触发 react-hooks/exhaustive-deps 警告)。deps 都是稳定 API。
  const handleSavePresetClick = useCallback(() => {
    // payload snapshot 直接内联：buildPayloadSnapshot 只此一处使用，
    // 单独成函数会让 useCallback deps 多一个每 render 变化的引用。
    const { market: marketFilter, symbolPool } = parseScopeFilter(selectedScope);
    const payload: SignalSegmentFilterPayload = cleanPayload({
      days,
      start_year: startYear,
      end_year: endYear,
      start_date: startDate,
      end_date: endDate,
      signal_key: selectedSignalKey,
      market: marketFilter,
      symbol_pool: symbolPool,
      closed: closedFilter === "all" ? null : closedFilter === "closed",
      direction,
      sort_by: parseSort(sort).sortBy,
      sort_order: parseSort(sort).sortOrder as "asc" | "desc",
      event_type: eventTypeFilter || null,
      min_holding_days: minHoldingDays && minHoldingDays > 0 ? minHoldingDays : null,
      min_direction_return: minReturn,
      min_win_rate: minWinRate === undefined ? null : minWinRate,
      min_signal_count: minSignalCount === undefined ? null : minSignalCount,
      capital_limits: Object.fromEntries(
        Object.entries(capitalLimits).filter(([, value]) => value != null),
      ) as Record<string, number>,
    });
    let defaultName = "";
    if (useDateWindow) {
      const start = startDate ?? endDate ?? "—";
      const end = endDate ?? startDate ?? "—";
      defaultName = `${start} ~ ${end} 信号方案`;
    } else if (useYearWindow) {
      const start = startYear ?? endYear ?? new Date().getFullYear();
      const end = endYear ?? startYear ?? new Date().getFullYear();
      defaultName = `${start}~${end} 年信号方案`;
    } else {
      defaultName = `最近 ${days} 天信号方案`;
    }
    modalApi.confirm({
      title: "保存为筛选方案",
      content: (
        <div className="signal-preset-save-form">
          <p className="signal-preset-save-hint">
            输入方案名称；同名保存将覆盖原方案。当前筛选条件会被一次性打包。
          </p>
          <Input
            id="signal-preset-save-input"
            className="signal-preset-save-input"
            placeholder="方案名称"
            defaultValue={defaultName}
            maxLength={64}
          />
        </div>
      ),
      okText: "保存",
      cancelText: "取消",
      onOk: async () => {
        const inputEl = document.getElementById("signal-preset-save-input") as HTMLInputElement | null;
        const candidate = (inputEl?.value ?? defaultName).trim();
        if (!candidate) {
          messageApi.error("方案名称不能为空。");
          return Promise.reject(new Error("empty name"));
        }
        setSavingPreset(true);
        try {
          const params = new URLSearchParams({ name: candidate });
          const saved = await apiFetch<SignalSegmentFilterPreset & { overwritten?: boolean }>(
            `/api/signals/segments/presets?${params.toString()}`,
            {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify(payload),
            },
          );
          messageApi.success(
            saved.overwritten ? `已覆盖同名方案「${saved.name}」` : `已保存方案「${saved.name}」`,
          );
          setSelectedPresetId(saved.id);
          invalidateApiResource(SIGNAL_OPTIONS_RESOURCE_KEY);
        } catch (failure) {
          messageApi.error(failure instanceof Error ? failure.message : "保存方案失败");
          return Promise.reject(failure);
        } finally {
          setSavingPreset(false);
        }
        return undefined;
      },
    });
  }, [
    selectedScope,
    days,
    startYear,
    endYear,
    startDate,
    endDate,
    selectedSignalKey,
    closedFilter,
    direction,
    sort,
    eventTypeFilter,
    minHoldingDays,
    minReturn,
    minWinRate,
    minSignalCount,
    capitalLimits,
    useDateWindow,
    useYearWindow,
    modalApi,
    messageApi,
    setSavingPreset,
    setSelectedPresetId,
  ]);
  const handleCapitalLimitChange = useCallback(
    (market: string, value: number | null) => {
      setCapitalLimits((prev) => ({ ...prev, [market]: value }));
    },
    [],
  );

  // 稳定 toolbar 内部状态切换 (selectedPresetId / sidebarMode) 回调；
  // useCallback 让 SignalToolbar (React.memo) 在父级其它 state 变化时
  // 不重渲染。deps 都是稳定 setState 或模块级常量。
  const handleSelectPreset = useCallback((presetId: number | null) => {
    if (presetId === null || presetId === undefined) {
      setSelectedPresetId(null);
      return;
    }
    const match = presetOptions.find((item) => item.value === presetId);
    setSelectedPresetId(presetId);
    if (match) applyPreset(match.payload);
  }, [presetOptions, applyPreset]);
  const handleDeletePreset = useCallback(async (presetId: number, name: string) => {
    modalApi.confirm({
      title: `删除方案「${name}」？`,
      content: "删除后该方案不可恢复；不会影响已保存的 K 线或回测数据。",
      okText: "删除",
      okButtonProps: { danger: true },
      cancelText: "取消",
      onOk: async () => {
        setDeletingPresetId(presetId);
        try {
          const result = await apiFetch<{ id: number; deleted: boolean }>(
            `/api/signals/segments/presets/${presetId}`,
            { method: "DELETE" },
          );
          if (result.deleted) {
            messageApi.success(`已删除方案「${name}」`);
          } else {
            messageApi.info(`方案「${name}」不存在或已删除`);
          }
          if (selectedPresetId === presetId) setSelectedPresetId(null);
          invalidateApiResource(SIGNAL_OPTIONS_RESOURCE_KEY);
        } catch (failure) {
          messageApi.error(failure instanceof Error ? failure.message : "删除方案失败");
        } finally {
          setDeletingPresetId(null);
        }
      },
    });
  }, [modalApi, messageApi, selectedPresetId]);
  const cycleSidebarMode = useCallback(() => {
    setSidebarMode((current) => {
      const index = SIDEBAR_MODE_CYCLE.indexOf(current);
      const nextIndex = (index + 1) % SIDEBAR_MODE_CYCLE.length;
      return SIDEBAR_MODE_CYCLE[nextIndex];
    });
  }, []);

  const groupedSummaryEntries = useMemo(() => {
    const signalEntries: KpiRowEntry[] = summary?.by_signal_key
      ? Object.entries(summary.by_signal_key).map(([key, groupSummary]) => ({
          label: signalOptions.find((option) => option.key === key)?.label ?? key,
          summary: groupSummary,
        }))
      : [];
    const marketEntries: KpiRowEntry[] = summary?.by_market
      ? Object.entries(summary.by_market).map(([key, groupSummary]) => {
          const labelMap: Record<string, string> = { US: "美股", HK: "港股", CN: "A股", JP: "日股" };
          return {
            label: labelMap[key] ?? key,
            summary: groupSummary,
          };
        })
      : [];
    return { signalEntries, marketEntries };
  }, [summary, signalOptions]);

  const gridClassName =
    sidebarMode === "hidden"
      ? "signal-workbench-grid is-sidebar-hidden"
      : sidebarMode === "toolbar-collapsed"
        ? "signal-workbench-grid is-toolbar-collapsed"
        : "signal-workbench-grid";
  const insightTabItems = [
    {
      key: "equity",
      label: "累计收益曲线",
      children: activeInsightTab === "equity" ? (
        <div aria-label="信号段累计收益曲线">
          {equityCurveResource.loading && !equityCurveResource.data ? (
            <section className="signal-card">
              <header className="signal-card-header">
                <strong>累计收益曲线</strong>
                <small>正在按当前筛选条件汇总收益曲线。</small>
              </header>
              <div className="signal-equity-chart-empty">正在加载收益曲线…</div>
            </section>
          ) : equityCurveResource.error && !equityCurveResource.data ? (
            <section className="signal-card">
              <header className="signal-card-header">
                <strong>累计收益曲线</strong>
                <small>当前筛选条件下的图表加载失败。</small>
              </header>
              <div className="signal-equity-chart-empty">{equityCurveResource.error}</div>
            </section>
          ) : (
            <SignalEquityChart
              points={equityCurveResource.data?.points ?? EMPTY_EQUITY_POINTS}
              benchmarkBars={equityCurveResource.data?.benchmark_bars}
              openPositions={equityCurveResource.data?.open_positions ?? null}
              summary={summary}
              windowDescriptor={windowDescriptor}
            />
          )}
        </div>
      ) : null,
    },
    {
      key: "trades",
      label: "交易记录",
      children: activeInsightTab === "trades" ? (
        <SignalTradeRecords
          records={tradeRecordResource.data?.items ?? EMPTY_TRADE_RECORDS}
          loading={tradeRecordResource.loading}
          error={tradeRecordResource.error}
          page={tradeRecordResource.data?.page ?? tradeRecordPage}
          pageSize={tradeRecordResource.data?.page_size ?? TRADE_RECORD_PAGE_SIZE}
          total={tradeRecordResource.data?.total ?? tradeRecordResource.data?.count ?? 0}
          onPageChange={setTradeRecordPage}
          onRetry={handleTradeRecordRetry}
        />
      ) : null,
    },
  ];
  return {
    contextHolder,
    modalHolder,
    gridClassName,
    itemsWithBenchmark,
    resource,
    useDateWindow,
    useYearWindow,
    startDate,
    endDate,
    startYear,
    endYear,
    days,
    handleSegmentRefresh,
    page,
    pageSize,
    sort,
    handleSegmentPageChange,
    handleSegmentSortChange,
    insightContainerRef,
    activeInsightTab,
    insightTabItems,
    setActiveInsightTab,
    sidebarMode,
    cycleSidebarMode,
    optionsResource,
    selectedSignalKey,
    selectedScope,
    closedFilter,
    direction,
    eventTypeFilter,
    minHoldingDays,
    minReturn,
    minWinRate,
    minSignalCount,
    signalOptions,
    scopeOptions,
    eventTypeOptions,
    presetOptions,
    activePresetId,
    selectedPresetName,
    savingPreset,
    deletingPresetId,
    setDays,
    setStartYear,
    setEndYear,
    setStartDate,
    setEndDate,
    handleClearDateRange,
    setSelectedSignalKey,
    setSelectedScope,
    setClosedFilter,
    setDirection,
    setEventTypeFilter,
    setMinHoldingDays,
    setMinReturn,
    setMinWinRate,
    setMinSignalCount,
    handleToolbarSortChange,
    handleSelectPreset,
    handleSavePresetClick,
    handleDeletePreset,
    capitalLimits,
    handleCapitalLimitChange,
    summary,
    windowDescriptor,
    summaryResource,
    groupedSummaryEntries,
  };
}
