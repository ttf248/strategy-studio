"use client";

import { useRuntimeCapabilities } from "@/components/runtime-capabilities-context";

import { useEffect, useMemo, useState } from "react";
import {
  Alert,
  Button,
  Empty,
  Input,
  InputNumber,
  Select,
  Skeleton,
  Spin,
  Tag,
  message,
} from "antd";
import {
  CheckCircleOutlined,
  ExperimentOutlined,
  ReloadOutlined,
  SearchOutlined,
} from "@ant-design/icons";
import { useRouter } from "next/navigation";
import { apiFetch, apiFetchSafe } from "@/lib/api";
import type { MarketDataSignalDefinition, MarketDataSyncOptionItem, SymbolPoolOptions } from "@/lib/api-types/market-data";
import { strategyOptions, intervalOptions } from "@/lib/strategy-template-config";
import {
  BACKTEST_RANGE_PRESETS,
  resolvePresetRange,
  type BacktestRangePresetKey,
} from "@/lib/backtest-range-presets";
import { BacktestSubtypeTabs } from "@/components/backtests/backtest-subtype-tabs";

// 市场选项，与后端 MARKET_EXCHANGE_MAP 对齐。
const MARKET_OPTIONS: Array<{ value: string; label: string }> = [
  { value: "HK", label: "港股 (HK)" },
  { value: "US", label: "美股 (US)" },
  { value: "CN", label: "A股 (CN)" },
  { value: "JP", label: "日股 (JP)" },
];

type MarketFreshness = {
  market_code: string;
  count: number;
  refreshed_at: string | null;
  age_days: number | null;
  is_stale: boolean;
};

type MarketSymbolEntry = {
  symbol: string;
  name: string;
  exchange: string;
};

type MarketUniverseResponse = {
  market: string;
  total_count: number;
  freshness: MarketFreshness;
  entries: MarketSymbolEntry[];
};

type SourceMode = "market" | "symbol_set";
type BatchBacktestMode = "strategy" | "signal";

const BATCH_RANGE_PRESETS = BACKTEST_RANGE_PRESETS.filter((preset) => preset.key !== "custom");
// 与回测页共用同一份时间窗口预设，但排除掉"自定义"档位（批量表单不可选 custom），
// 提前映射成 antd Select 期望的 {label,value} 形状，整页 render 期间只生成一次。
const BATCH_RANGE_PRESET_OPTIONS: Array<{ label: string; value: BacktestRangePresetKey }> = BATCH_RANGE_PRESETS.map(
  (preset) => ({ label: preset.label, value: preset.key }),
);

function defaultSignalEventTypes(
  definition: MarketDataSignalDefinition | undefined,
  mode: "entry" | "exit",
): string[] {
  if (!definition) return [];
  const keywords = mode === "entry"
    ? ["buy", "golden", "rebound", "breakout"]
    : ["sell", "death", "fall", "breakdown"];
  return definition.event_types.filter((item) => keywords.some((keyword) => item.includes(keyword)));
}

/**
 * 批量回测子表单对外暴露的状态摘要，供 BacktestsView 顶部的 BacktestWorkflow
 * 节点状态判定使用；不传则视为单页内自用。
 */
export type MarketBatchFormState = {
  sourceMode: SourceMode;
  selectedMarket: string;
  selectedSymbolSet: string;
  backtestMode: BatchBacktestMode;
  strategyKind: string;
  signalKey: string;
  interval: string;
  rangePreset: BacktestRangePresetKey;
  maxSymbols: number;
  symbolPoolCount: number;
  marketTotalCount: number;
};

type MarketBatchFormProps = {
  /** 任何本地状态变化都会通过 onStateChange 上抬到父组件。 */
  onStateChange?: (state: MarketBatchFormState) => void;
  signalDefinitions?: MarketDataSignalDefinition[];
};

export function MarketBatchForm({ onStateChange, signalDefinitions = [] }: MarketBatchFormProps = {}) {
  const { isModuleEnabled } = useRuntimeCapabilities();
  const router = useRouter();
  const [messageApi, contextHolder] = message.useMessage();

  // 表单状态
  const [sourceMode, setSourceMode] = useState<SourceMode>("market");
  const [selectedMarket, setSelectedMarket] = useState<string>("HK");
  const [selectedSymbolSet, setSelectedSymbolSet] = useState<string>("");
  const [selectedBacktestMode, setBacktestMode] = useState<BatchBacktestMode>("strategy");
  const backtestMode = isModuleEnabled("signals") ? selectedBacktestMode : "strategy";
  const [strategyKind, setStrategyKind] = useState<string>("grid");
  const [signalKey, setSignalKey] = useState<string>("composite_daily_signal");
  const [interval, setInterval] = useState<string>("1d");
  const [rangePreset, setRangePreset] = useState<BacktestRangePresetKey>("last_1y");
  const [maxSymbols, setMaxSymbols] = useState<number>(50);
  const [submitting, setSubmitting] = useState(false);

  // 市场合约数据
  const [marketFreshness, setMarketFreshness] = useState<MarketFreshness[]>([]);
  const [marketSymbols, setMarketSymbols] = useState<MarketSymbolEntry[]>([]);
  const [marketTotalCount, setMarketTotalCount] = useState(0);
  const [loadingMarket, setLoadingMarket] = useState(false);
  // 标的预览搜索关键字，仅在 market 模式下生效。
  const [symbolKeyword, setSymbolKeyword] = useState("");

  // 数据库标的池
  const [symbolPools, setSymbolPools] = useState<MarketDataSyncOptionItem[]>([]);
  const [loadingSymbolPools, setLoadingSymbolPools] = useState(false);
  const [symbolPoolsError, setSymbolPoolsError] = useState("");

  // 加载所有市场的 freshness
  useEffect(() => {
    let cancelled = false;
    async function loadFreshness() {
      const result = await apiFetchSafe<{ items: MarketFreshness[] }>(
        "/api/market-data/market-universe/freshness?market=all",
      );
      if (cancelled) return;
      if (result.ok) {
        setMarketFreshness(result.data.items);
      }
    }
    void loadFreshness();
    return () => { cancelled = true; };
  }, []);

  // 加载数据库标的池选项
  useEffect(() => {
    let cancelled = false;
    async function loadSymbolPools() {
      setLoadingSymbolPools(true);
      setSymbolPoolsError("");
      const result = await apiFetchSafe<SymbolPoolOptions>("/api/symbol-pools");
      if (cancelled) return;
      if (result.ok) {
        setSymbolPools(result.data.items);
        const defaultKey = result.data.default_symbol_set;
        const defaultExists = result.data.items.some((item) => item.key === defaultKey);
        setSelectedSymbolSet(defaultExists ? defaultKey : (result.data.items[0]?.key ?? ""));
      } else {
        setSymbolPools([]);
        setSelectedSymbolSet("");
        setSymbolPoolsError(result.error.message || "标的池加载失败，请确认后端数据库已完成初始化。");
      }
      setLoadingSymbolPools(false);
    }
    void loadSymbolPools();
    return () => { cancelled = true; };
  }, []);

  // 选择市场时加载合约列表
  useEffect(() => {
    if (sourceMode !== "market" || !selectedMarket) return;
    let cancelled = false;
    async function loadSymbols() {
      setLoadingMarket(true);
      const result = await apiFetchSafe<MarketUniverseResponse>(
        `/api/market-data/market-universe?market=${selectedMarket}&limit=200`,
      );
      if (cancelled) return;
      if (result.ok) {
        setMarketSymbols(result.data.entries);
        setMarketTotalCount(result.data.total_count);
      } else {
        setMarketSymbols([]);
        setMarketTotalCount(0);
      }
      setLoadingMarket(false);
    }
    void loadSymbols();
    return () => { cancelled = true; };
  }, [sourceMode, selectedMarket]);

  // 把 marketFreshness 预收 Map 提到独立 useMemo，供 currentFreshness / marketOptionsWithFreshness
  // 共用 O(1) 查表。原写法 currentFreshness 用 .find() O(N)，marketOptionsWithFreshness
  // 又在闭包里建 Map，freshness 变化时重复劳动；现在一处 build、两处查询。
  const freshnessByMarket = useMemo(
    () => new Map(marketFreshness.map((item) => [item.market_code, item])),
    [marketFreshness],
  );
  // 当前市场的 freshness
  const currentFreshness = useMemo(
    () => freshnessByMarket.get(selectedMarket),
    [freshnessByMarket, selectedMarket],
  );
  // 市场下拉把码表新鲜度拼到 label 上：freshness 变化（轮询）才重算，
  // 父组件状态变化（signal/interval/strategy）不再触发整个 .map。
  const marketOptionsWithFreshness = useMemo(
    () => MARKET_OPTIONS.map((item) => {
      const freshness = freshnessByMarket.get(item.value);
      const countLabel = freshness ? ` (${freshness.count} 个合约)` : "";
      const staleLabel = freshness?.is_stale ? " · 码表过期" : "";
      return {
        value: item.value,
        label: `${item.label}${countLabel}${staleLabel}`,
      };
    }),
    [freshnessByMarket],
  );
  // 标的池 / 信号 catalog 下拉的 {value,label} 形状：与上面同样提到 useMemo，
  // 避免在父组件 re-render 时重建。
  const symbolPoolOptions = useMemo(
    () => symbolPools.map((item) => ({
      value: item.key ?? "",
      label: `${item.label} (${item.symbol_count} 个)`,
    })),
    [symbolPools],
  );
  const signalDefinitionOptions = useMemo(
    () => signalDefinitions.map((item) => ({ label: item.display_name, value: item.key })),
    [signalDefinitions],
  );

  // 父组件 BacktestWorkflow 需要的关键状态摘要；
  // 状态变化时通过 onStateChange 抬出去，父组件不传则不触发任何 effect。
  const selectedSymbolPool = useMemo(
    () => symbolPools.find((item) => item.key === selectedSymbolSet),
    [selectedSymbolSet, symbolPools],
  );
  const selectedSignal = useMemo(
    () => signalDefinitions.find((item) => item.key === signalKey) ?? signalDefinitions[0],
    [signalDefinitions, signalKey],
  );
  const effectiveSignalKey = selectedSignal?.key ?? signalKey;
  const effectiveInterval = backtestMode === "signal"
    && selectedSignal
    && !selectedSignal.supported_intervals.includes(interval)
    ? (selectedSignal.supported_intervals[0] ?? "1d")
    : interval;
  const availableIntervalOptions = useMemo(() => {
    if (backtestMode !== "signal" || !selectedSignal) return intervalOptions;
    return intervalOptions.filter((item) => selectedSignal.supported_intervals.includes(item.value));
  }, [backtestMode, selectedSignal]);

  useEffect(() => {
    if (!onStateChange) return;
    onStateChange({
      sourceMode,
      selectedMarket,
      selectedSymbolSet,
      backtestMode,
      strategyKind,
      signalKey: effectiveSignalKey,
      interval: effectiveInterval,
      rangePreset,
      maxSymbols,
      symbolPoolCount: selectedSymbolPool?.symbol_count ?? 0,
      marketTotalCount,
    });
  }, [
    onStateChange,
    sourceMode,
    selectedMarket,
    selectedSymbolSet,
    backtestMode,
    strategyKind,
    signalKey,
    interval,
    effectiveSignalKey,
    effectiveInterval,
    rangePreset,
    maxSymbols,
    selectedSymbolPool,
    marketTotalCount,
  ]);

  // 预览标的列表：先按搜索关键字过滤，再取前 20 个。
  // 关键字匹配 symbol 或 name 的不区分大小写子串。
  const filteredSymbols = useMemo(() => {
    const keyword = symbolKeyword.trim().toLowerCase();
    if (!keyword) return marketSymbols;
    return marketSymbols.filter((entry) =>
      entry.symbol.toLowerCase().includes(keyword)
      || entry.name.toLowerCase().includes(keyword),
    );
  }, [marketSymbols, symbolKeyword]);

  const previewSymbols = useMemo(
    () => filteredSymbols.slice(0, 20),
    [filteredSymbols],
  );
  const filteredOutCount = marketSymbols.length - filteredSymbols.length;

  // 实际提交标的数
  const effectiveSymbolCount = useMemo(() => {
    if (sourceMode === "symbol_set") {
      return Math.min(selectedSymbolPool?.symbol_count ?? 0, maxSymbols);
    }
    return Math.min(marketTotalCount, maxSymbols);
  }, [sourceMode, marketTotalCount, maxSymbols, selectedSymbolPool]);

  async function handleSubmit() {
    setSubmitting(true);
    try {
      const range = resolvePresetRange(rangePreset);
      const payload: Record<string, unknown> = {
        interval: effectiveInterval,
        backtest_mode: backtestMode,
        strategy_kind: backtestMode === "signal" ? "signal_event" : strategyKind,
        signal_key: backtestMode === "signal" ? selectedSignal?.key : undefined,
        signal_parameters: backtestMode === "signal" ? selectedSignal?.default_parameters : undefined,
        entry_event_types: backtestMode === "signal" ? defaultSignalEventTypes(selectedSignal, "entry") : undefined,
        exit_event_types: backtestMode === "signal" ? defaultSignalEventTypes(selectedSignal, "exit") : undefined,
        validation_start: range.start,
        validation_end: range.end,
        max_symbols: maxSymbols,
      };
      if (backtestMode === "signal" && !selectedSignal) {
        messageApi.warning("信号目录尚未就绪，请刷新后重试。");
        setSubmitting(false);
        return;
      }
      if (sourceMode === "market") {
        if (!selectedMarket) {
          messageApi.warning("请选择目标市场。");
          setSubmitting(false);
          return;
        }
        payload.market_code = selectedMarket;
      } else {
        if (!selectedSymbolSet) {
          messageApi.warning("请选择标的池。");
          setSubmitting(false);
          return;
        }
        payload.symbol_set = selectedSymbolSet;
      }

      const result = await apiFetch<{ id: number; runs: unknown[] }>("/api/backtests/market", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      messageApi.success(
        `批量回测已提交：实验批次 #${result.id}，${result.runs.length} 个子任务。`,
      );
      // 跳转到实验批次详情页
      router.push(`/experiments`);
    } catch (failure) {
      messageApi.error(failure instanceof Error ? failure.message : "批量回测提交失败");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="market-batch-form">
      {contextHolder}

      <section className="bt-block">
        <div className="bt-block-head">
          <div>
            <span className="bt-mini-kicker">数据来源</span>
            <strong>选择标的范围</strong>
          </div>
        </div>
        <div className="bt-block-grid is-two">
          <div>
            <label className="bt-field-label">来源模式</label>
            <Select<SourceMode>
              value={sourceMode}
              onChange={setSourceMode}
              size="middle"
              className="bt-full-width"
              options={[
                { value: "market", label: "按市场选择（从码表读取）" },
                { value: "symbol_set", label: "数据库标的池" },
              ]}
            />
          </div>
          {sourceMode === "market" ? (
            <div>
              <label className="bt-field-label">目标市场</label>
              <Select
                value={selectedMarket}
                onChange={(value) => {
                  setSelectedMarket(value);
                  setSymbolKeyword("");
                }}
                size="middle"
                className="bt-full-width"
                options={marketOptionsWithFreshness}
              />
            </div>
          ) : (
            <div>
              <label className="bt-field-label">标的池</label>
              <Select
                value={selectedSymbolSet}
                onChange={setSelectedSymbolSet}
                size="middle"
                className="bt-full-width"
                loading={loadingSymbolPools}
                placeholder={loadingSymbolPools ? "正在加载标的池" : "请选择标的池"}
                options={symbolPoolOptions}
              />
            </div>
          )}
        </div>

        {sourceMode === "market" && currentFreshness?.is_stale ? (
          <Alert
            type="warning"
            showIcon
            className="bt-alert-top"
            title={`${selectedMarket} 码表已 ${currentFreshness.age_days?.toFixed(0)} 天未更新，建议先刷新码表再批量回测。`}
            action={(
              <Button
                size="small"
                icon={<ReloadOutlined />}
                onClick={() => router.push(`/market-data?market=${selectedMarket}`)}
              >
                立即刷新码表
              </Button>
            )}
          />
        ) : null}
        {sourceMode === "symbol_set" && symbolPoolsError ? (
          <Alert
            type="warning"
            showIcon
            className="bt-alert-top"
            title={symbolPoolsError}
          />
        ) : null}
        {sourceMode === "symbol_set" && selectedSymbolPool ? (
          <div className="market-batch-symbol-set-meta">
            <Tag>{selectedSymbolPool.market_code || "多市场"}</Tag>
            <span>{selectedSymbolPool.description || selectedSymbolPool.label}</span>
            {selectedSymbolPool.source_date ? <span>来源日期：{selectedSymbolPool.source_date}</span> : null}
          </div>
        ) : null}
      </section>

      <section className="bt-block">
        <div className="bt-block-head">
          <div>
            <span className="bt-mini-kicker">回测口径</span>
            <strong>选择策略或信号</strong>
          </div>
          <BacktestSubtypeTabs
            value={backtestMode}
            ariaLabel="批量回测类型"
            onChange={(mode) => {
              setBacktestMode(mode);
              if (mode === "signal" && selectedSignal) {
                setInterval(selectedSignal.supported_intervals[0] ?? "1d");
              }
            }}
          />
        </div>
        <div className="bt-block-grid is-four">
          <div>
            <label className="bt-field-label">{backtestMode === "signal" ? "信号来源" : "策略类型"}</label>
            {backtestMode === "signal" ? (
              <Select
                value={selectedSignal?.key}
                onChange={(value) => {
                  setSignalKey(value);
                  const definition = signalDefinitions.find((item) => item.key === value);
                  setInterval(definition?.supported_intervals[0] ?? "1d");
                }}
                size="middle"
                className="bt-full-width"
                options={signalDefinitionOptions}
                placeholder="请选择已落库信号"
                showSearch
                optionFilterProp="label"
              />
            ) : (
              <Select
                value={strategyKind}
                onChange={setStrategyKind}
                size="middle"
                className="bt-full-width"
                options={strategyOptions}
                showSearch
                optionFilterProp="label"
              />
            )}
          </div>
          <div>
            <label className="bt-field-label">K 线周期</label>
            <Select
              value={effectiveInterval}
              onChange={setInterval}
              size="middle"
              className="bt-full-width"
              options={availableIntervalOptions}
              disabled={availableIntervalOptions.length <= 1}
            />
          </div>
          <div>
            <label className="bt-field-label">回测时间</label>
            <Select
              value={rangePreset}
              onChange={(value) => setRangePreset(value as BacktestRangePresetKey)}
              size="middle"
              className="bt-full-width"
              options={BATCH_RANGE_PRESET_OPTIONS}
            />
          </div>
          <div>
            <label className="bt-field-label">最大标的数</label>
            <InputNumber
              value={maxSymbols}
              onChange={(value) => setMaxSymbols(value ?? 50)}
              min={1}
              max={500}
              size="middle"
              className="bt-full-width"
            />
          </div>
        </div>
        <div className="bt-inline-summary">
          <span className="tag-pill tone-info">
            {BATCH_RANGE_PRESETS.find((item) => item.key === rangePreset)?.label ?? rangePreset}
          </span>
          <span>预计提交 {effectiveSymbolCount} 个标的</span>
          {backtestMode === "signal" && selectedSignal ? <span>{selectedSignal.description}</span> : null}
        </div>
      </section>

      {sourceMode === "market" ? (
        <section className="bt-block">
          <div className="bt-block-head">
            <div>
              <span className="bt-mini-kicker">标的预览</span>
              <strong>
                {selectedMarket} 市场合约
                {marketTotalCount > 0 ? ` (${marketTotalCount} 个)` : ""}
              </strong>
            </div>
            {loadingMarket ? <Spin size="small" /> : null}
          </div>
          <div className="market-batch-preview-toolbar">
            <Input
              allowClear
              prefix={<SearchOutlined />}
              placeholder="按代码或名称过滤，例如 1810 / 腾讯"
              value={symbolKeyword}
              onChange={(event) => setSymbolKeyword(event.target.value)}
              disabled={marketSymbols.length === 0}
            />
            {symbolKeyword.trim() ? (
              <span className="market-batch-preview-stat">
                匹配 {filteredSymbols.length} / {marketSymbols.length}
              </span>
            ) : null}
          </div>
          {loadingMarket ? (
            <Skeleton active paragraph={{ rows: 4 }} />
          ) : marketSymbols.length === 0 ? (
            <Empty
              image={Empty.PRESENTED_IMAGE_SIMPLE}
              description={`${selectedMarket} 暂无缓存合约，请先执行码表刷新。`}
            />
          ) : filteredSymbols.length === 0 ? (
            <Empty
              image={Empty.PRESENTED_IMAGE_SIMPLE}
              description={(
                <span>没有匹配 &ldquo;{symbolKeyword}&rdquo; 的合约，可清空关键字后重试。</span>
              )}
            />
          ) : (
            <>
              <div className="market-batch-symbol-grid">
                {previewSymbols.map((entry) => (
                  <div key={entry.symbol} className="market-batch-symbol-item">
                    <Tag>{entry.symbol}</Tag>
                    <span className="market-batch-symbol-name">{entry.name}</span>
                  </div>
                ))}
              </div>
              <div className="market-batch-symbol-footer">
                {filteredSymbols.length > 20 ? (
                  <span>
                    <CheckCircleOutlined /> 已展示前 20 个匹配，还有 {filteredSymbols.length - 20} 个
                    {marketTotalCount > marketSymbols.length ? `（库内共 ${marketTotalCount} 个）` : ""}
                  </span>
                ) : filteredOutCount > 0 ? (
                  <span>关键字过滤掉 {filteredOutCount} 个未匹配项</span>
                ) : marketTotalCount > marketSymbols.length ? (
                  <span>已加载 {marketSymbols.length} / {marketTotalCount} 个，刷新码表可补齐</span>
                ) : null}
              </div>
            </>
          )}
        </section>
      ) : null}

      <div className="bt-submit-band">
        <div className="bt-config-summary">
          <span>即将提交：</span>
          <span className="tag-pill tone-accent">
            {sourceMode === "market" ? `${selectedMarket} 市场` : (selectedSymbolPool?.label ?? selectedSymbolSet)}
          </span>
          <span className="tag-pill tone-info">{effectiveInterval}</span>
          <span className="tag-pill tone-brand">
            {backtestMode === "signal"
              ? (selectedSignal?.display_name ?? "未选信号")
              : (strategyOptions.find((item) => item.value === strategyKind)?.label ?? strategyKind)}
          </span>
          <span className="tag-pill tone-info">
            {BATCH_RANGE_PRESETS.find((item) => item.key === rangePreset)?.label ?? rangePreset}
          </span>
          <span>· 预计 {effectiveSymbolCount} 个子任务</span>
        </div>
        <Button
          type="primary"
          size="large"
          loading={submitting}
          icon={<ExperimentOutlined />}
          onClick={() => void handleSubmit()}
          disabled={
            (sourceMode === "market" && marketTotalCount === 0)
            || (sourceMode === "symbol_set" && (!selectedSymbolSet || loadingSymbolPools || symbolPools.length === 0))
            || (backtestMode === "signal" && !selectedSignal)
          }
        >
          提交批量回测
        </Button>
      </div>
    </div>
  );
}
