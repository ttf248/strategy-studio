"use client";

import { useRuntimeCapabilities } from "@/components/runtime-capabilities-context";

import { type KnownInstrumentOption, DEFAULT_BACKTEST_FORM_VALUES, normalizeSymbolValue, cleanSubmittedBacktestValues, buildFieldTip, isActiveBacktestStatus, hasActiveBacktestJobs, buildTemplateFieldValues, estimateParameterCombinationCount, defaultSignalEventTypes, buildBatchParameterPreview } from "@/components/backtests/form-model";
import { usePathname } from "next/navigation";

import { Form, message } from "antd";
import dayjs from "dayjs";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { apiFetch } from "@/lib/api";
import type { BacktestJob, BacktestJobBulkDeleteResult, BacktestJobDeleteResult, BacktestJobSummary, StrategyCapability, StrategyTemplate } from "@/lib/api-types/research";
import type { MarketCoverage, MarketDataOverview, MarketDataSignalDefinition } from "@/lib/api-types/market-data";
import { useApiResource } from "@/lib/api-resource";
import { useActivityRefresh } from "@/lib/use-activity-refresh";
import { intervalOptions, strategyLabel, strategyOptions } from "@/lib/strategy-template-config";
import { BACKTEST_RANGE_PRESETS, formatBacktestDate, parseBacktestDate, resolvePresetRange, type BacktestRangePresetKey } from "@/lib/backtest-range-presets";


import { type BacktestWorkflowStep } from "@/components/backtests/backtest-workflow";

import { formatDateTime } from "@/lib/page-summary";

export const EMPTY_BACKTEST_JOBS: BacktestJob[] = [];

export const EMPTY_STRATEGY_TEMPLATES: StrategyTemplate[] = [];

export const EMPTY_MARKET_COVERAGES: MarketCoverage[] = [];

export const EMPTY_STRATEGY_CAPABILITIES: StrategyCapability[] = [];

export const EMPTY_SIGNAL_DEFINITIONS: MarketDataSignalDefinition[] = [];

export function useBacktestWorkspace() {
  const [form] = Form.useForm();
  const { isModuleEnabled } = useRuntimeCapabilities();
  const signalsEnabled = isModuleEnabled("signals");
  const pathname = usePathname();
  const [secondaryDataGate, setSecondaryDataGate] = useState({ pathname: "", enabled: false });
  const secondaryDataEnabled = secondaryDataGate.pathname === pathname && secondaryDataGate.enabled;
  const enableSecondaryData = useCallback(() => {
    setSecondaryDataGate({ pathname, enabled: true });
  }, [pathname]);
  useEffect(() => {
    if (pathname !== "/backtests" || secondaryDataEnabled) return;
    const timer = window.setTimeout(() => {
      setSecondaryDataGate({ pathname, enabled: true });
    }, 1500);
    return () => window.clearTimeout(timer);
  }, [pathname, secondaryDataEnabled]);
  // Step 1：行情底盘数据，首屏立即加载。
  const statsResource = useApiResource<MarketDataOverview>(
    "market-data:overview",
    "/api/market-data/overview",
  );
  const coveragesResource = useApiResource<MarketCoverage[]>(
    "market-data:coverages",
    "/api/market-data/coverages",
  );
  // Step 2：策略能力与模板，等 Step 1 就绪后再加载。
  const step1Ready = statsResource.ready && coveragesResource.ready;
  const templatesResource = useApiResource<StrategyTemplate[]>(
    "templates:active",
    "/api/templates?active_only=true",
    { enabled: step1Ready && secondaryDataEnabled },
  );
  const strategyCapabilitiesResource = useApiResource<StrategyCapability[]>(
    "strategies:capabilities",
    "/api/strategies/capabilities",
    { enabled: step1Ready && secondaryDataEnabled },
  );
  const signalCatalogResource = useApiResource<MarketDataSignalDefinition[]>(
    "market-data:signals:catalog",
    "/api/market-data/signals/catalog",
    { enabled: signalsEnabled && step1Ready && secondaryDataEnabled },
  );
  // Step 3：任务列表与摘要，等 Step 2 就绪后再加载；有活跃任务时持续轮询。
  const step2Ready = step1Ready && secondaryDataEnabled && templatesResource.ready && strategyCapabilitiesResource.ready;
  const jobsResource = useApiResource<BacktestJob[]>(
    "backtests:list",
    "/api/backtests?limit=100",
    { enabled: step2Ready },
  );
  const summaryResource = useApiResource<BacktestJobSummary>(
    "backtests:summary", "/api/backtests/summary", { enabled: step2Ready },
  );
  useActivityRefresh({ enabled: step2Ready, active: hasActiveBacktestJobs(jobsResource.data), intervalMs: 3000,
    resources: () => [
      { key: "jobs", refresh: jobsResource.refresh },
      { key: "summary", refresh: summaryResource.refresh },
    ],
  });

  const jobs = jobsResource.data ?? EMPTY_BACKTEST_JOBS;
  const jobSummary = summaryResource.data;
  const templates = templatesResource.data ?? EMPTY_STRATEGY_TEMPLATES;
  const strategyCapabilities = strategyCapabilitiesResource.data ?? EMPTY_STRATEGY_CAPABILITIES;
  const signalDefinitions = signalsEnabled ? signalCatalogResource.data ?? EMPTY_SIGNAL_DEFINITIONS : EMPTY_SIGNAL_DEFINITIONS;
  const stats = statsResource.data;
  const coverages = coveragesResource.data ?? EMPTY_MARKET_COVERAGES;
  const [submitting, setSubmitting] = useState(false);
  const [messageApi, contextHolder] = message.useMessage();
  const [queryString, setQueryString] = useState("");
  const basePresetAppliedRef = useRef(false);
  const templatePresetAppliedRef = useRef(false);
  const [showAdvanced, setShowAdvanced] = useState(false);
  const [backtestMode, setBacktestMode] = useState<"single" | "batch">("single");
  const [selectedSubtype, setSingleSubtype] = useState<"strategy" | "signal">("strategy");
  const singleSubtype = signalsEnabled ? selectedSubtype : "strategy";
  // 批量回测的子表单状态由 MarketBatchForm 通过 onStateChange 上抬，
  // 供顶部 BacktestWorkflow 节点的"完成 / 当前 / 待开始"状态判定。
  const [batchFormState, setBatchFormState] = useState<{
    sourceMode: "market" | "symbol_set";
    selectedMarket: string;
    selectedSymbolSet: string;
    backtestMode: "strategy" | "signal";
    strategyKind: string;
    signalKey: string;
    interval: string;
    rangePreset: BacktestRangePresetKey;
    maxSymbols: number;
    symbolPoolCount: number;
    marketTotalCount: number;
  }>({
    sourceMode: "market",
    selectedMarket: "HK",
    selectedSymbolSet: "",
    backtestMode: "strategy",
    strategyKind: "grid",
    signalKey: "composite_daily_signal",
    interval: "1d",
    rangePreset: "last_1y",
    maxSymbols: 50,
    symbolPoolCount: 0,
    marketTotalCount: 0,
  });

  const selectedBacktestMode = singleSubtype;
  const selectedStrategy = (Form.useWatch("strategy_kind", form) ?? "grid") as string;
  const selectedSignalKey = (Form.useWatch("signal_key", form) ?? "composite_daily_signal") as string;
  const selectedInterval = (Form.useWatch("interval", form) ?? "15m") as string;
  const selectedSymbol = Form.useWatch("symbol", form) as string | undefined;
  const selectedTemplateId = Form.useWatch("template_id", form) as number | undefined;
  const watchedJobs = (Form.useWatch("jobs", form) ?? 1) as number;
  const watchedRangePreset = (Form.useWatch("range_preset", form) ?? "custom") as BacktestRangePresetKey;

  const strategyOptionsForForm = useMemo(
    () => (
      strategyCapabilities.length > 0
        ? strategyCapabilities.map((item) => ({ label: item.display_name, value: item.strategy_kind }))
        : strategyOptions
    ),
    [strategyCapabilities],
  );
  const strategyCapabilityMap = useMemo(
    () => new Map(strategyCapabilities.map((item) => [item.strategy_kind, item])),
    [strategyCapabilities],
  );
  const selectedStrategyCapability = strategyCapabilityMap.get(selectedStrategy) ?? null;
  const selectedSignalDefinition = signalDefinitions.find((item) => item.key === selectedSignalKey)
    ?? signalDefinitions.find((item) => item.key === "composite_daily_signal")
    ?? null;
  const supportedIntervals = useMemo(
    () => selectedBacktestMode === "signal"
      ? [...(selectedSignalDefinition?.supported_intervals ?? ["1d"])]
      : [...(selectedStrategyCapability?.supported_intervals ?? intervalOptions.map((item) => item.value))],
    [selectedBacktestMode, selectedSignalDefinition, selectedStrategyCapability],
  );
  const effectiveInterval = useMemo(
    () => supportedIntervals.includes(selectedInterval)
      ? selectedInterval
      : (selectedBacktestMode === "signal" ? supportedIntervals[0] : selectedStrategyCapability?.default_interval) ?? supportedIntervals[0] ?? "15m",
    [selectedBacktestMode, selectedInterval, selectedStrategyCapability, supportedIntervals],
  );
  const fieldTips = useMemo(() => {
    const isSignalMode = selectedBacktestMode === "signal";
    const isDailyInterval = effectiveInterval === "1d";
    const strategyName = isSignalMode ? "信号事件回测" : strategyLabel(selectedStrategy);
    const strategyOnlyUsage = isSignalMode ? "不使用；信号模式固定使用 signal_event。" : `使用；当前为 ${strategyName}。`;
    const signalOnlyUsage = isSignalMode ? `使用；当前信号为 ${selectedSignalDefinition?.display_name ?? selectedSignalKey}。` : "不使用；仅信号回测读取。";
    const executionUsage = `使用；当前为 ${strategyName}，策略回测和信号回测都会读取执行配置。`;
    return {
      symbol: buildFieldTip("选择库内已有行情的回测标的。", "使用；所有回测都必须指定标的。"),
      signal_key: buildFieldTip("选择已落库的信号 catalog，回测会按买入/卖出事件交易。", signalOnlyUsage),
      strategy_kind: buildFieldTip("选择要运行的策略族，影响可选周期、模板和参数空间。", strategyOnlyUsage),
      interval: buildFieldTip("选择读取哪一种 K 线周期。", "使用；会按当前策略或信号能力过滤可选周期。"),
      range_preset: buildFieldTip("按今天向前回溯 N 年；选自定义可手动设置起止日期。", "使用；选最近 N 年会自动设置起止日期。"),
      validation_start: buildFieldTip("样本外验证起点；分钟线仍按验证比例切分。", isDailyInterval && !isSignalMode ? "使用；不填会进入全样本回测。" : "不使用；分钟线用验证比例，信号回测按窗口过滤事件。"),
      validation_end: buildFieldTip("样本外验证窗口的截止日期；不填则取该周期最新 K 线。分钟线仅作数据上限。", isSignalMode ? "使用；信号回测会按窗口过滤事件。" : isDailyInterval ? "使用；裁剪验证窗口。" : "使用；分钟线只裁数据上限，不动验证比例。"),
      template_id: buildFieldTip("导入当前策略/周期的参数空间与执行覆盖值。", strategyOnlyUsage),
      execution_profile: buildFieldTip("选择成本、滑点和基础风控的默认执行口径。", executionUsage),
      jobs: buildFieldTip("控制参数寻优并行度。", isSignalMode ? "基本不使用；信号回测不做参数寻优。" : "使用；只影响策略寻参阶段。"),
      commission_bps: buildFieldTip("每次成交按成交额扣除的手续费，单位 bps。", executionUsage),
      slippage_bps: buildFieldTip("模拟买入抬价、卖出压价的成交滑点，单位 bps。", executionUsage),
      max_position_ratio: buildFieldTip("限制单标的最多占用资金比例。", executionUsage),
      stop_loss_pct: buildFieldTip("执行配置层面的止损比例；部分策略也会在参数空间里单独寻优止损。", executionUsage),
      cooldown_bars: buildFieldTip("止损或退出后等待多少根 K 线再允许重新入场。", executionUsage),
      lookback_days: buildFieldTip("显式填写日线验证起点时，向前截取多少天作为样本内寻参窗口。", isDailyInterval && !isSignalMode ? "使用；全样本模式下仅作为兼容字段保留。" : "不使用；分钟线和信号回测不读取。"),
      validation_ratio: buildFieldTip("分钟线策略按该比例切出样本外验证段。", !isDailyInterval && !isSignalMode ? "使用；仅分钟线策略回测读取。" : "不使用；日线用回测起点，信号回测按事件全段运行。"),
      benchmark: buildFieldTip("报告中用于对比策略表现的基准口径。", executionUsage),
      left_side_policy: buildFieldTip("控制网格类策略遇到左侧下跌时持有、强制退出或两者都评估。", !isSignalMode && selectedStrategy === "grid" ? "使用；当前网格策略会读取。" : "通常不使用；主要服务网格类策略。"),
      force_exit_loss_pct: buildFieldTip("左侧强制退出时允许的最大亏损阈值。", !isSignalMode && selectedStrategy === "grid" ? "使用；当前网格策略在强制退出分支读取。" : "通常不使用；需配合左侧持仓策略。"),
    };
  }, [effectiveInterval, selectedBacktestMode, selectedSignalDefinition, selectedSignalKey, selectedStrategy]);
  const intervalOptionsForForm = useMemo(
    () => intervalOptions.filter((item) => supportedIntervals.includes(item.value)),
    [supportedIntervals],
  );
  const isIntervalLocked = supportedIntervals.length <= 1;

  const filteredTemplates = useMemo(
    () => selectedBacktestMode === "signal" ? [] : templates.filter((item) => item.is_active && item.strategy_kind === selectedStrategy && item.interval === effectiveInterval),
    [effectiveInterval, selectedBacktestMode, selectedStrategy, templates],
  );
  // 模板下拉直接给 antd Select 的 {label,value} 形状：从 filteredTemplates
  // 派生，避免 JSX 里 inline .map() 每 render 重建数组。
  const filteredTemplateOptions = useMemo(
    () => filteredTemplates.map((item) => ({
      label: `${item.template_name}${item.is_default ? " · 默认" : ""}`,
      value: item.id,
    })),
    [filteredTemplates],
  );
  // 信号 catalog 转成 Select 形状，同样提到 useMemo。
  const signalDefinitionOptions = useMemo(
    () => signalDefinitions.map((item) => ({ label: item.display_name, value: item.key })),
    [signalDefinitions],
  );
  const selectedTemplate = filteredTemplates.find((item) => item.id === selectedTemplateId) ?? null;
  const recommendedTemplate = filteredTemplates.find((item) => item.is_default) ?? filteredTemplates[0] ?? null;
  const effectiveTemplate = selectedTemplate ?? recommendedTemplate;
  const selectedInputLabel = selectedBacktestMode === "signal"
    ? (selectedSignalDefinition?.display_name ?? selectedSignalKey)
    : strategyLabel(selectedStrategy);

  // 回测入口只展示当前策略 + 当前周期下真正可跑的库内标的。
  const runnableCoverages = useMemo(
    () => coverages.filter((item) => item.interval === effectiveInterval),
    [coverages, effectiveInterval],
  );
  const knownInstruments = useMemo(() => {
    const map = new Map<string, KnownInstrumentOption>();
    for (const item of runnableCoverages) {
      const key = normalizeSymbolValue(item.symbol);
      const current = map.get(key);
      if (!current) {
        map.set(key, { symbol: key, name: item.name, exchange: item.exchange, intervals: [item.interval] });
        continue;
      }
      if (!current.intervals.includes(item.interval)) {
        current.intervals.push(item.interval);
      }
    }
    return Array.from(map.values()).sort((left, right) => left.symbol.localeCompare(right.symbol));
  }, [runnableCoverages]);
  const selectableSymbolSet = useMemo(
    () => new Set(knownInstruments.map((item) => item.symbol)),
    [knownInstruments],
  );
  const selectedSymbolNormalized = normalizeSymbolValue(selectedSymbol);

  // 把 active / failed / succeeded 三种状态拆分合并到一次 for-of：
  // 原来 3 个 useMemo 各 filter 一遍 = 3 遍遍历 + 3 次 React 调度对比；
  // 现在 1 遍循环 + 3 个 push。
  const { activeJobs, failedJobs, succeededJobs } = useMemo(() => {
    const active: BacktestJob[] = [];
    const failed: BacktestJob[] = [];
    const succeeded: BacktestJob[] = [];
    for (const item of jobs) {
      if (isActiveBacktestStatus(item.status)) active.push(item);
      else if (item.status === "failed") failed.push(item);
      else if (item.status === "succeeded") succeeded.push(item);
    }
    return { activeJobs: active, failedJobs: failed, succeededJobs: succeeded };
  }, [jobs]);
  const activeSummaryCount = jobSummary?.active_count ?? activeJobs.length;
  const completedJobCount = jobSummary?.completed_count ?? succeededJobs.length;
  const failedSummaryCount = jobSummary?.failed_count ?? failedJobs.length;
  const runnableInstrumentCount = stats?.backtest_instrument_count ?? 0;
  const backtestIntervals = stats?.backtest_by_interval.map((item) => item.interval).join(" / ") || "等待行情";
  const latestTerminalAt = jobSummary?.latest_completed_at || jobSummary?.latest_failed_at || "";
  const latestTerminalText = latestTerminalAt ? formatDateTime(latestTerminalAt) : "暂无终态任务";
  const selectedCoverage = useMemo(
    () => runnableCoverages.find((item) => normalizeSymbolValue(item.symbol) === selectedSymbolNormalized) ?? null,
    [runnableCoverages, selectedSymbolNormalized],
  );
  const parameterCombinationCount = useMemo(
    () => estimateParameterCombinationCount(effectiveTemplate?.parameter_space_json),
    [effectiveTemplate],
  );
  const previewDurationMinutes = useMemo(() => {
    // 预估回测耗时的经验公式：
    // - barFactor：K 线根数 / 260（约一年交易日数），代表数据量对耗时的影响
    // - parameterFactor：参数组合数（上限 36）× 1.6 分钟/组合，代表搜索空间对耗时的影响
    // - 最低保底 18 分钟，总耗时 ÷ 并行任务数后 × 10 做经验缩放
    const TRADING_DAYS_PER_YEAR = 260;
    const MAX_PARAMETER_COMBINATIONS = 36;
    const MINUTES_PER_PARAMETER_COMBINATION = 1.6;
    const MIN_PREVIEW_DURATION_MINUTES = 18;
    const DURATION_SCALING_FACTOR = 10;
    const barFactor = selectedCoverage ? selectedCoverage.bar_count / TRADING_DAYS_PER_YEAR : 8;
    const parameterFactor = parameterCombinationCount > 0 ? Math.min(parameterCombinationCount, MAX_PARAMETER_COMBINATIONS) * MINUTES_PER_PARAMETER_COMBINATION : 6;
    const parallelJobs = Number(watchedJobs ?? effectiveTemplate?.jobs ?? 1) || 1;
    return Math.max(MIN_PREVIEW_DURATION_MINUTES, Math.round((barFactor + parameterFactor) / Math.max(1, parallelJobs) * DURATION_SCALING_FACTOR));
  }, [effectiveTemplate, parameterCombinationCount, selectedCoverage, watchedJobs]);
  // 提供设计稿"批次配置"区里的 P-001 ~ P-004 行预览，让用户在提交前看到参数寻优会
  // 探索的代表性参数组合。这里只读展示，提交时仍由后端按整张参数空间表跑。
  const batchPreview = useMemo(
    () => buildBatchParameterPreview(effectiveTemplate?.parameter_space_json, 4),
    [effectiveTemplate],
  );
  // 总耗时按"组合数 × 单组预估"算，并行只缩短单组耗时；与上方 previewDurationMinutes
  // 共享同一组系数，避免两边数字打架。
  const previewTotalDurationMinutes = previewDurationMinutes * Math.max(1, batchPreview.rows.length || 1);
  const previewTotalDurationLabel = previewTotalDurationMinutes >= 60
    ? `~ ${Math.floor(previewTotalDurationMinutes / 60)}h ${previewTotalDurationMinutes % 60}m`
    : `~ ${previewTotalDurationMinutes}m`;
  // 顶部 BacktestWorkflow 节点状态推导：
  // - 单标的：选合约与周期 / 选策略与模板 / 执行配置 / 跟踪运行 4 节点；
  //   当前节点定位规则：Step 1 未完成则在 ①；Step 1 完成但 Step 2 未完成则在 ②；
  //   依此类推；只要存在过任何任务，第 4 步就视为 current。
  // - 批量：选市场/标的池 / 策略配置 / 跟踪运行 3 节点；
  //   跟踪运行节点始终保留 current/done 状态，确保流程条不会"全 pending"。
  const hasAnyJob = jobs.length > 0;
  const symbolStepDone = Boolean(
    selectedSymbolNormalized
    && selectableSymbolSet.has(selectedSymbolNormalized)
    && effectiveInterval,
  );
  const templateStepDone = selectedBacktestMode === "signal"
    ? Boolean(selectedSignalDefinition)
    : Boolean(effectiveTemplate);
  const executionStepDone = symbolStepDone && templateStepDone;
  const trackingStepDone = hasAnyJob;
  function resolveStatus(
    isDone: boolean,
    index: number,
    lastDoneIndex: number,
  ): "done" | "current" | "pending" {
    if (isDone) return "done";
    if (index === lastDoneIndex + 1) return "current";
    return "pending";
  }
  const singleWorkflowSteps: BacktestWorkflowStep[] = useMemo(() => {
    const flags = [symbolStepDone, templateStepDone, executionStepDone, trackingStepDone];
    let lastDone = -1;
    for (let i = 0; i < flags.length; i += 1) if (flags[i]) lastDone = i;
    return [
      {
        key: "symbol",
        label: "选合约与周期",
        hint: symbolStepDone
          ? `${selectedSymbolNormalized} · ${effectiveInterval}`
          : "未选",
        status: resolveStatus(symbolStepDone, 0, lastDone),
      },
      {
        key: "template",
        label: selectedBacktestMode === "signal" ? "选信号" : "选策略与模板",
        hint: selectedBacktestMode === "signal"
          ? (selectedSignalDefinition?.display_name ?? selectedSignalKey)
          : `${strategyLabel(selectedStrategy)} · ${effectiveTemplate?.template_name ?? "未选模板"}`,
        status: resolveStatus(templateStepDone, 1, lastDone),
      },
      {
        key: "execution",
        label: "执行配置",
        hint: executionStepDone
          ? `手续费 ${form.getFieldValue("commission_bps") ?? DEFAULT_BACKTEST_FORM_VALUES.commission_bps} bps · 滑点 ${form.getFieldValue("slippage_bps") ?? DEFAULT_BACKTEST_FORM_VALUES.slippage_bps} bps`
          : "未配置",
        status: resolveStatus(executionStepDone, 2, lastDone),
      },
      {
        key: "tracking",
        label: "跟踪运行",
        hint: trackingStepDone
          ? `活跃 ${activeSummaryCount} · 已完成 ${completedJobCount}`
          : "提交后开始跟踪",
        status: resolveStatus(trackingStepDone, 3, lastDone),
      },
    ];
  }, [
    activeSummaryCount,
    completedJobCount,
    effectiveInterval,
    effectiveTemplate,
    executionStepDone,
    selectedBacktestMode,
    selectedSignalDefinition,
    selectedSignalKey,
    selectedStrategy,
    selectedSymbolNormalized,
    symbolStepDone,
    templateStepDone,
    trackingStepDone,
    form,
  ]);
  const batchWorkflowSteps: BacktestWorkflowStep[] = useMemo(() => {
    const sourceStepDone = batchFormState.sourceMode === "market"
      ? Boolean(batchFormState.selectedMarket)
      : Boolean(batchFormState.selectedSymbolSet);
    const inputKey = batchFormState.backtestMode === "signal"
      ? batchFormState.signalKey
      : batchFormState.strategyKind;
    const strategyStepDone = Boolean(inputKey) && Boolean(batchFormState.interval) && batchFormState.maxSymbols > 0;
    const flags = [sourceStepDone, strategyStepDone, trackingStepDone];
    let lastDone = -1;
    for (let i = 0; i < flags.length; i += 1) if (flags[i]) lastDone = i;
    return [
      {
        key: "source",
        label: "选市场 / 标的池",
        hint: batchFormState.sourceMode === "market"
          ? `${batchFormState.selectedMarket} · ${batchFormState.marketTotalCount} 个合约`
          : (batchFormState.selectedSymbolSet || "未选"),
        status: resolveStatus(sourceStepDone, 0, lastDone),
      },
      {
        key: "batch-input",
        label: batchFormState.backtestMode === "signal" ? "信号与时间" : "策略与时间",
        hint: `${batchFormState.backtestMode === "signal" ? batchFormState.signalKey : strategyLabel(batchFormState.strategyKind)} · ${BACKTEST_RANGE_PRESETS.find((item) => item.key === batchFormState.rangePreset)?.label ?? batchFormState.rangePreset}`,
        status: resolveStatus(strategyStepDone, 1, lastDone),
      },
      {
        key: "batch-tracking",
        label: "跟踪运行",
        hint: trackingStepDone
          ? `活跃 ${activeSummaryCount} · 已完成 ${completedJobCount}`
          : "提交后开始跟踪",
        status: resolveStatus(trackingStepDone, 2, lastDone),
      },
    ];
  }, [
    activeSummaryCount,
    batchFormState,
    completedJobCount,
    trackingStepDone,
  ]);
  const workflowSteps = backtestMode === "batch" ? batchWorkflowSteps : singleWorkflowSteps;
  const queryPreset = useMemo(() => {
    const searchParams = new URLSearchParams(queryString);
    const symbol = searchParams.get("symbol")?.trim().toUpperCase();
    const interval = searchParams.get("interval");
    const strategyKind = searchParams.get("strategy_kind");
    const templateIdRaw = searchParams.get("template_id");
    const templateId = templateIdRaw ? Number(templateIdRaw) : undefined;
    const validationStartRaw = searchParams.get("validation_start");
    const validationEndRaw = searchParams.get("validation_end");
    const rangePresetRaw = searchParams.get("range_preset");
    const validationStart = parseBacktestDate(validationStartRaw);
    const validationEnd = parseBacktestDate(validationEndRaw);
    const validIntervals = new Set(intervalOptions.map((item) => item.value));
    const validStrategies = new Set(strategyOptions.map((item) => item.value));
    const validRangePresets = new Set(BACKTEST_RANGE_PRESETS.map((item) => item.key));
    const rangePreset = rangePresetRaw && validRangePresets.has(rangePresetRaw as BacktestRangePresetKey)
      ? (rangePresetRaw as BacktestRangePresetKey)
      : undefined;
    const hasAnything = Boolean(
      symbol || interval || strategyKind || templateId !== undefined ||
      validationStart || validationEnd || rangePreset,
    );
    if (!hasAnything) return null;
    return {
      symbol: symbol || undefined,
      interval: interval && validIntervals.has(interval) ? interval : undefined,
      strategy_kind: strategyKind && validStrategies.has(strategyKind) ? strategyKind : undefined,
      template_id: templateId !== undefined && Number.isFinite(templateId) ? templateId : undefined,
      validation_start: validationStart,
      validation_end: validationEnd,
      range_preset: rangePreset ?? (validationStart || validationEnd ? "custom" : undefined),
    };
  }, [queryString]);

  const loadWarning = [
    jobsResource.error ? `最近任务读取失败：${jobsResource.error}` : "",
    summaryResource.error ? `任务摘要读取失败：${summaryResource.error}` : "",
    templatesResource.error ? `模板列表读取失败：${templatesResource.error}` : "",
    strategyCapabilitiesResource.error ? `策略能力读取失败：${strategyCapabilitiesResource.error}` : "",
    signalCatalogResource.error ? `信号目录读取失败：${signalCatalogResource.error}` : "",
    statsResource.error ? `研究样本读取失败：${statsResource.error}` : "",
    coveragesResource.error ? `可回测标的读取失败：${coveragesResource.error}` : "",
  ].filter(Boolean).join("；") || null;

  const refreshBacktestData = useCallback(async () => {
    await Promise.all([jobsResource.refresh(), summaryResource.refresh()]);
  }, [jobsResource, summaryResource]);

  const cancelJob = useCallback(async (jobId: number) => {
    try {
      await apiFetch(`/api/backtests/${jobId}/cancel`, { method: "POST" });
      messageApi.success(`已请求取消任务，编号 ${jobId}`);
      await refreshBacktestData();
    } catch (failure) {
      messageApi.error(failure instanceof Error ? failure.message : "取消失败");
    }
  }, [messageApi, refreshBacktestData]);

  const retryJob = useCallback(async (jobId: number) => {
    try {
      await apiFetch(`/api/backtests/${jobId}/retry`, { method: "POST" });
      messageApi.success(`任务已重新安排，编号 ${jobId}`);
      await refreshBacktestData();
    } catch (failure) {
      messageApi.error(failure instanceof Error ? failure.message : "重试失败");
    }
  }, [messageApi, refreshBacktestData]);

  useEffect(() => {
    if (basePresetAppliedRef.current || !queryPreset) return;
    const nextValues: Record<string, unknown> = {};
    if (queryPreset.symbol) nextValues.symbol = queryPreset.symbol;
    if (queryPreset.interval) nextValues.interval = queryPreset.interval;
    if (queryPreset.strategy_kind) nextValues.strategy_kind = queryPreset.strategy_kind;
    if (queryPreset.template_id !== undefined) nextValues.template_id = queryPreset.template_id;
    if (queryPreset.range_preset) nextValues.range_preset = queryPreset.range_preset;
    if (queryPreset.validation_start) nextValues.validation_start = queryPreset.validation_start;
    if (queryPreset.validation_end) nextValues.validation_end = queryPreset.validation_end;
    form.setFieldsValue(nextValues);
    basePresetAppliedRef.current = true;
  }, [form, queryPreset]);

  useEffect(() => {
    if (!queryPreset?.template_id || templatePresetAppliedRef.current || templates.length === 0) return;
    const matchedTemplate = templates.find((item) => item.id === queryPreset.template_id) ?? null;
    if (matchedTemplate) form.setFieldsValue(buildTemplateFieldValues(matchedTemplate));
    templatePresetAppliedRef.current = true;
  }, [form, queryPreset, templates]);

  useEffect(() => {
    form.setFieldValue("backtest_mode", singleSubtype);
  }, [form, singleSubtype]);

  useEffect(() => {
    if (selectedInterval !== effectiveInterval) {
      form.setFieldValue("interval", effectiveInterval);
    }
  }, [effectiveInterval, form, selectedInterval]);

  useEffect(() => {
    if (!selectedSymbolNormalized) return;
    if (!basePresetAppliedRef.current) return;
    if (queryPreset?.strategy_kind && selectedStrategy !== queryPreset.strategy_kind) return;
    if (queryPreset?.interval && effectiveInterval !== queryPreset.interval) return;
    if (selectableSymbolSet.has(selectedSymbolNormalized)) return;
    form.setFieldValue("symbol", undefined);
  }, [effectiveInterval, form, queryPreset, selectableSymbolSet, selectedStrategy, selectedSymbolNormalized]);

  useEffect(() => {
    if (!queryPreset?.symbol) return;
    if (selectedSymbolNormalized) return;
    if (!selectableSymbolSet.has(queryPreset.symbol)) return;
    form.setFieldValue("symbol", queryPreset.symbol);
  }, [form, queryPreset, selectableSymbolSet, selectedSymbolNormalized]);

  function applyTemplate(template: StrategyTemplate | null) {
    if (!template) {
      form.setFieldValue("template_id", undefined);
      return;
    }
    form.setFieldsValue(buildTemplateFieldValues(template));
  }

  function applyRangePreset(presetKey: BacktestRangePresetKey) {
    const range = resolvePresetRange(presetKey);
    const startValue = range.start ? dayjs(range.start) : undefined;
    // 选最近 N 年时，end 不能晚于当前周期最新 K 线；选 custom 不动字段。
    let endValue = range.end ? dayjs(range.end) : undefined;
    if (endValue && selectedCoverage) {
      const coverageEnd = dayjs(selectedCoverage.end_time);
      if (endValue.isAfter(coverageEnd)) endValue = coverageEnd;
    }
    form.setFieldsValue({
      range_preset: presetKey,
      validation_start: startValue,
      validation_end: presetKey === "custom" ? form.getFieldValue("validation_end") : endValue,
    });
  }

  async function onFinish() {
    const normalizedSymbol = normalizeSymbolValue(selectedSymbol);
    if (!normalizedSymbol || !selectableSymbolSet.has(normalizedSymbol)) {
      messageApi.warning("请先从当前策略 / 周期可回测的标的列表中选择代码。");
      return;
    }
    setSubmitting(true);
    try {
      const rawValues = form.getFieldsValue(true);
      const validationStart = formatBacktestDate(rawValues.validation_start);
      const validationEnd = formatBacktestDate(rawValues.validation_end);
      if (validationStart && validationEnd && dayjs(validationStart).isAfter(dayjs(validationEnd))) {
        messageApi.warning("验证起点不能晚于验证终点，请调整后再提交。");
        setSubmitting(false);
        return;
      }
      if (validationEnd && dayjs(validationEnd).isAfter(dayjs(), "day")) {
        messageApi.warning("验证终点不能晚于今天，请调整后再提交。");
        setSubmitting(false);
        return;
      }
      const submittedValues = cleanSubmittedBacktestValues({
        ...rawValues,
        validation_start: validationStart,
        validation_end: validationEnd,
        range_preset: undefined,
      });
      const signalEntryEvents = defaultSignalEventTypes(selectedSignalDefinition, "entry");
      const signalExitEvents = defaultSignalEventTypes(selectedSignalDefinition, "exit");
      const result = await apiFetch<{ job_id: number }>("/api/backtests", {
        method: "POST",
        body: JSON.stringify({
          ...submittedValues,
          symbol: normalizedSymbol,
          interval: effectiveInterval,
          backtest_mode: selectedBacktestMode,
          strategy_kind: selectedBacktestMode === "signal" ? "signal_event" : selectedStrategy,
          signal_key: selectedBacktestMode === "signal" ? selectedSignalKey : undefined,
          signal_parameters: selectedBacktestMode === "signal" ? selectedSignalDefinition?.default_parameters : undefined,
          entry_event_types: selectedBacktestMode === "signal" ? signalEntryEvents : undefined,
          exit_event_types: selectedBacktestMode === "signal" ? signalExitEvents : undefined,
          market_data_provider: "yahoo",
          market_data_adjustment_kind: "raw",
          parameter_space: selectedBacktestMode === "signal" ? undefined : selectedTemplate?.parameter_space_json,
        }),
      });
      messageApi.success({
        content: `任务已提交，编号 #${result.job_id}。可在下方运行记录中跟踪进度。`,
        duration: 4,
      });
      await refreshBacktestData();
    } catch (failure) {
      messageApi.error(failure instanceof Error ? failure.message : "提交失败");
    } finally {
      setSubmitting(false);
    }
  }

  // ST-07：批量重跑 / 批量取消。挑选用 jobs 列表中过滤出的"非终态"任务，避免
  // 对已完成 / 失败的任务重复提交；返回的 IDs 同步触发资源刷新。
  const [bulkInFlight, setBulkInFlight] = useState<"retry" | "cancel" | null>(null);

  const collectBulkTargetIds = useCallback((mode: "retry" | "cancel"): number[] => {
    return jobs
      .filter((item) => (mode === "cancel" ? isActiveBacktestStatus(item.status) : !isActiveBacktestStatus(item.status)))
      .map((item) => item.id)
      .slice(0, 100);
  }, [jobs]);

  const bulkRetryJobs = useCallback(async () => {
    if (bulkInFlight) return;
    const targetIds = collectBulkTargetIds("retry");
    if (targetIds.length === 0) {
      messageApi.info("暂无可重跑的非终态任务。");
      return;
    }
    setBulkInFlight("retry");
    try {
      const result = await apiFetch<{ requested: number; succeeded: number; failed: number }>(
        "/api/backtests/bulk-retry",
        { method: "POST", body: JSON.stringify({ job_ids: targetIds }) },
      );
      messageApi.success(
        `批量重跑请求已发出：提交 ${result.requested}，成功 ${result.succeeded}，失败 ${result.failed}`,
      );
      await refreshBacktestData();
    } catch (failure) {
      messageApi.error(failure instanceof Error ? failure.message : "批量重跑失败");
    } finally {
      setBulkInFlight(null);
    }
  }, [bulkInFlight, collectBulkTargetIds, messageApi, refreshBacktestData]);

  const bulkCancelJobs = useCallback(async () => {
    if (bulkInFlight) return;
    const targetIds = collectBulkTargetIds("cancel");
    if (targetIds.length === 0) {
      messageApi.info("暂无可取消的活跃任务。");
      return;
    }
    setBulkInFlight("cancel");
    try {
      const result = await apiFetch<{ requested: number; succeeded: number; failed: number }>(
        "/api/backtests/bulk-cancel",
        { method: "POST", body: JSON.stringify({ job_ids: targetIds }) },
      );
      messageApi.success(
        `批量取消请求已发出：提交 ${result.requested}，成功 ${result.succeeded}，失败 ${result.failed}`,
      );
      await refreshBacktestData();
    } catch (failure) {
      messageApi.error(failure instanceof Error ? failure.message : "批量取消失败");
    } finally {
      setBulkInFlight(null);
    }
  }, [bulkInFlight, collectBulkTargetIds, messageApi, refreshBacktestData]);

  const deleteJob = useCallback(async (jobId: number) => {
    const targetJob = jobs.find((item) => item.id === jobId) ?? null;
    const force = targetJob ? isActiveBacktestStatus(targetJob.status) : false;
    try {
      const querySuffix = force ? "?force=true" : "";
      const result = await apiFetch<BacktestJobDeleteResult>(`/api/backtests/${jobId}${querySuffix}`, { method: "DELETE" });
      const reportSuffix = result.deleted_report_count > 0 ? `，并删除 ${result.deleted_report_count} 份关联报告` : "";
      const forcePrefix = result.forced ? "已强制删除" : "已删除";
      messageApi.success(`${forcePrefix}任务 #${jobId}${reportSuffix}`);
      await refreshBacktestData();
    } catch (failure) {
      messageApi.error(failure instanceof Error ? failure.message : "删除任务失败");
    }
  }, [jobs, messageApi, refreshBacktestData]);

  const deleteAllJobs = useCallback(async () => {
    try {
      const result = await apiFetch<BacktestJobBulkDeleteResult>("/api/backtests/bulk-delete", {
        method: "POST",
        body: JSON.stringify({ delete_all: true, force: true }),
      });
      const forcedCount = result.results.filter((item) => item.forced).length;
      const reportSuffix = result.deleted_report_count > 0 ? `，并删除 ${result.deleted_report_count} 份关联报告` : "";
      const forceSuffix = forcedCount > 0 ? `，其中 ${forcedCount} 条为强制清理` : "";
      messageApi.success(`已清空 ${result.deleted_count} 条任务${reportSuffix}${forceSuffix}`);
      await refreshBacktestData();
    } catch (failure) {
      messageApi.error(failure instanceof Error ? failure.message : "批量删除任务失败");
    }
  }, [messageApi, refreshBacktestData]);
  return {
    enableSecondaryData,
    setQueryString,
    contextHolder,
    loadWarning,
    jobsResource,
    summaryResource,
    templatesResource,
    strategyCapabilitiesResource,
    signalCatalogResource,
    statsResource,
    coveragesResource,
    backtestMode,
    activeSummaryCount,
    completedJobCount,
    failedSummaryCount,
    stats,
    runnableInstrumentCount,
    backtestIntervals,
    latestTerminalText,
    refreshBacktestData,
    setBacktestMode,
    workflowSteps,
    setBatchFormState,
    signalDefinitions,
    form,
    onFinish,
    selectedBacktestMode,
    templates,
    messageApi,
    singleSubtype,
    setSingleSubtype,
    queryPreset,
    symbolStepDone,
    selectedSymbolNormalized,
    effectiveInterval,
    fieldTips,
    knownInstruments,
    selectableSymbolSet,
    selectedStrategyCapability,
    isIntervalLocked,
    intervalOptionsForForm,
    selectedCoverage,
    templateStepDone,
    selectedSignalDefinition,
    selectedSignalKey,
    selectedStrategy,
    effectiveTemplate,
    strategyOptionsForForm,
    filteredTemplates,
    filteredTemplateOptions,
    applyTemplate,
    signalDefinitionOptions,
    applyRangePreset,
    watchedRangePreset,
    setShowAdvanced,
    showAdvanced,
    batchPreview,
    previewTotalDurationLabel,
    selectedInputLabel,
    selectedSymbol,
    submitting,
    jobs,
    bulkInFlight,
    cancelJob,
    retryJob,
    deleteJob,
    deleteAllJobs,
    bulkRetryJobs,
    bulkCancelJobs,
  };
}
