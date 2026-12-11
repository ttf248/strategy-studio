
import type { KlineTradingChartMode, KlineTradingIndicatorPreset, KlineTradingSignalPreset } from "@/lib/kline-chart-model";


import type { RecentSignalSegment } from "@/lib/api-types/signals";
import type { MacroDataPointSeries, MacroDataSeries, MarketDataInstrument, MarketDataPriceBar, MarketDataSignalDefinition } from "@/lib/api-types/market-data";


// 把 K 线页选中的研究上下文（标的 + 周期）翻译成回测预填链接。
// 后端 strategy_kind 必填的常见值用此推断：日线优先 dca，分钟线优先 grid。
// 仅做"一键跳转"预填，用户在 /backtests 仍可自由调整。
export function recommendStrategyFromInterval(interval: string | null | undefined): string {
  if (interval === "1d") return "dca";
  if (interval === "15m" || interval === "1m") return "grid";
  return "grid";
}

export const EMPTY_PRICE_BARS: MarketDataPriceBar[] = [];

export const EMPTY_SIGNAL_SEGMENTS: RecentSignalSegment[] = [];

export const EMPTY_MACRO_SERIES: MacroDataPointSeries[] = [];

// 同样：klineContextResource.data 还在加载时 ?? [] 每次 render 都新建空数组，
// 喂给 InstrumentAutocomplete 后内层 knownIndex useMemo + recentItems useMemo
// 都会跟着失效重算。
export const EMPTY_KNOWN_INSTRUMENTS: MarketDataInstrument[] = [];

export type PriceChartMode = KlineTradingChartMode;

export type ViewMode = "price" | "macro" | "overlay";

export type IndicatorPresetKey = KlineTradingIndicatorPreset;

export type SignalPresetKey = KlineTradingSignalPreset;

export type SignalEducation = {
  title: string;
  logicSummary: string;
  algorithmBasis: string;
  usageNotes: string;
  riskNotes: string;
  referenceNotes?: string;
  parameters?: Record<string, unknown>;
};

export const VIEW_MODE_OPTIONS: Array<{ key: ViewMode; label: string }> = [
  { key: "price", label: "价格" },
  { key: "macro", label: "宏观" },
  { key: "overlay", label: "叠加" },
];

// 模块级预映射成 ToolbarSegment / ChartToolSegment 期望的 {key,label} 形状：
// 原写法 `VIEW_MODE_OPTIONS.map(...)` 每 render 都新建数组，
// 提到模块级后整页 render 期间只生成一次。
export const VIEW_MODE_SEGMENT_OPTIONS: Array<{ key: ViewMode; label: string }> = VIEW_MODE_OPTIONS.map(
  (item) => ({ key: item.key, label: item.label }),
);

export const INDICATOR_PRESETS: Array<{ key: IndicatorPresetKey; label: string; indicators: string[] }> = [
  { key: "none", label: "无指标", indicators: [] },
  { key: "trend", label: "趋势", indicators: ["sma", "ema", "macd"] },
  { key: "volatility", label: "波动", indicators: ["bollinger", "atr"] },
  { key: "momentum", label: "动量", indicators: ["rsi", "stochastic"] },
  { key: "volume", label: "量能", indicators: ["volume_ma", "obv"] },
];

export const INDICATOR_PRESET_OPTIONS: Array<{ key: IndicatorPresetKey; label: string }> = INDICATOR_PRESETS.map(
  (item) => ({ key: item.key, label: item.label }),
);

export const DAILY_SIGNAL_PRESETS: Array<{ key: SignalPresetKey; label: string; signals: string[]; dailyOnly?: boolean }> = [
  { key: "none", label: "无信号", signals: [] },
  { key: "custom_multi", label: "多选", signals: [], dailyOnly: true },
  { key: "composite_daily_signal", label: "综合", signals: ["composite_daily_signal"], dailyOnly: true },
  { key: "all_signals", label: "全部信号", signals: [], dailyOnly: true },
  { key: "ema_cross_20_100", label: "EMA", signals: ["ema_cross_20_100"], dailyOnly: true },
  { key: "merla_trend_sma_6_13", label: "SMA", signals: ["merla_trend_sma_6_13"], dailyOnly: true },
  { key: "macd_cross_12_26_9", label: "MACD", signals: ["macd_cross_12_26_9"], dailyOnly: true },
  { key: "rsi_reversal_14", label: "RSI", signals: ["rsi_reversal_14"], dailyOnly: true },
  { key: "bollinger_reversion_20_2", label: "BOLL", signals: ["bollinger_reversion_20_2"], dailyOnly: true },
  { key: "donchian_breakout_20", label: "通道", signals: ["donchian_breakout_20"], dailyOnly: true },
  { key: "volume_breakout_20", label: "量能", signals: ["volume_breakout_20"], dailyOnly: true },
];

export const SYNTHETIC_SIGNAL_EDUCATION: Partial<Record<SignalPresetKey, SignalEducation>> = {
  none: {
    title: "无信号",
    logicSummary: "关闭买卖点和信号价格线，只保留原始 K 线、成交量和当前启用的指标。",
    algorithmBasis: "不请求日线信号批量接口，也不绘制信号事件。",
    usageNotes: "适合先检查价格形态、数据连续性或手动画线。",
    riskNotes: "关闭信号后不会看到已有落库买卖事件，需要重新启用信号层核对。",
  },
  all_signals: {
    title: "全部信号",
    logicSummary: "同时展示综合信号和单项信号，用于比较多个规则是否在同一交易日给出一致判断。",
    algorithmBasis: "前端批量读取 catalog 中可用的日线信号，主图按综合优先和单项分轨展示事件点。",
    usageNotes: "适合复盘信号共振，先看综合买卖点，再用 EMA、MACD、RSI、BOLL、通道和量能解释原因。",
    riskNotes: "全部信号模式不绘制价格辅助线，避免图面拥挤；具体数值请到底部事件表核对。",
  },
  custom_multi: {
    title: "多选信号",
    logicSummary: "按当前勾选的多个日线信号批量读取并叠加，便于比较少量规则之间的共振与分歧。",
    algorithmBasis: "前端把已选 signal_key 列表一次性送到 batch 接口，并按信号来源区分买卖点颜色与图例。",
    usageNotes: "适合只看 2 到 4 个重点信号，而不是把全部规则都叠上来。",
    riskNotes: "多信号模式下底部闭环会分别读取各 signal_key，再合并展示，请优先关注信号标签列。",
  },
};

export const MACRO_COLORS = ["var(--series-teal)", "var(--series-purple)", "var(--accent-ink)", "var(--series-blue)", "var(--series-pink)", "var(--series-teal)"];

export function normalizeSymbol(value: string): string {
  return value.trim().toUpperCase();
}

export function normalizeViewMode(value: string | null): ViewMode {
  return value === "macro" || value === "overlay" ? value : "price";
}

export function parseRouteSignalKeys(value: string | null): string[] {
  const seen = new Set<string>();
  const normalized: string[] = [];
  for (const rawValue of String(value || "").split(",")) {
    const signalKey = rawValue.trim().toLowerCase();
    if (!signalKey || seen.has(signalKey)) continue;
    seen.add(signalKey);
    normalized.push(signalKey);
  }
  return normalized;
}

export function normalizeFocusDate(value: string | null): string {
  return String(value || "").trim().slice(0, 10);
}

export function resolveBarLimit(interval: string): number {
  if (interval === "1m") return 1200;
  if (interval === "15m") return 1500;
  // 覆盖十年日线，包括全年交易的合约。
  return 4000;
}

export function parseMacroRoute(value: string | null): string[] {
  return String(value || "")
    .split(",")
    .map((item) => item.trim())
    .filter(Boolean);
}

export function areSameStringList(left: string[], right: string[]): boolean {
  if (left.length !== right.length) return false;
  return left.every((item, index) => item === right[index]);
}

export function resolveSelectedSignalKeys(
  rawKeys: string[],
  catalog: MarketDataSignalDefinition[],
): string[] {
  if (rawKeys.length === 0 || catalog.length === 0) return [];
  const requested = new Set(rawKeys.map((item) => item.trim().toLowerCase()).filter(Boolean));
  return catalog
    .map((item) => item.key)
    .filter((signalKey) => requested.has(signalKey));
}

export function resolveMacroKeys(rawValues: string[], catalog: MacroDataSeries[]): string[] {
  if (rawValues.length === 0) return [];
  const byKey = new Map(catalog.map((item) => [item.series_key.toLowerCase(), item.series_key]));
  const byCode = new Map(catalog.map((item) => [item.series_code.toLowerCase(), item.series_key]));
  const resolved: string[] = [];
  for (const rawValue of rawValues) {
    const needle = rawValue.toLowerCase();
    const seriesKey = byKey.get(needle) ?? byCode.get(needle);
    if (seriesKey && !resolved.includes(seriesKey)) {
      resolved.push(seriesKey);
    }
  }
  return resolved.slice(0, 3);
}

export function buildMacroSelectionOptions(catalog: MacroDataSeries[]) {
  return catalog.map((item) => ({
    label: `${item.series_name} · ${item.series_code}`,
    value: item.series_key,
  }));
}

export function buildSignalEducation(definition: MarketDataSignalDefinition | undefined): SignalEducation | undefined {
  if (!definition) return undefined;
  return {
    title: definition.display_name,
    logicSummary: definition.logic_summary || definition.description,
    algorithmBasis: definition.algorithm_basis || definition.description,
    usageNotes: definition.usage_notes || "适合在日 K 研究中作为辅助判断，并结合价格结构核对。",
    riskNotes: definition.risk_notes || "技术信号不构成交易指令，震荡或消息冲击阶段可能误判。",
    referenceNotes: definition.reference_notes,
    parameters: definition.default_parameters,
  };
}

export function buildMacroOnlyChartOption(seriesList: MacroDataPointSeries[]) {
  const categorySet = new Set<string>();
  for (const series of seriesList) {
    for (const point of series.points) {
      categorySet.add(point.data_date);
    }
  }
  const categories = Array.from(categorySet).sort();
  if (categories.length === 0) return null;
  const chartSeries = seriesList.map((series, index) => {
    const pointMap = new Map(series.points.map((item) => [item.data_date, item.value]));
    return {
      name: `${series.series_name} (${series.unit || "-"})`,
      type: "line",
      data: categories.map((item) => pointMap.get(item) ?? null),
      symbol: "none",
      connectNulls: false,
      lineStyle: { width: 2, color: MACRO_COLORS[index % MACRO_COLORS.length] },
    };
  });
  return {
    animation: false,
    tooltip: {
      trigger: "axis",
      axisPointer: { type: "cross" },
      backgroundColor: "rgba(var(--shadow-color-rgb), 0.94)",
      borderWidth: 0,
      textStyle: { color: "var(--ink-inverse)" },
    },
    legend: {
      top: 4,
      data: chartSeries.map((item) => item.name),
      textStyle: { color: "var(--ink-3)" },
    },
    grid: [{ left: 56, right: 24, top: 40, height: "70%" }],
    xAxis: [
      {
        type: "category",
        data: categories,
        boundaryGap: false,
        axisLine: { lineStyle: { color: "var(--line)" } },
        axisLabel: {
          color: "var(--ink-3)",
          formatter: (value: string) => value.slice(2, 16).replace(" ", "\n"),
          margin: 12,
        },
      },
    ],
    yAxis: [
      {
        scale: true,
        splitLine: { lineStyle: { color: "var(--chart-grid)" } },
        axisLabel: { color: "var(--ink-3)" },
      },
    ],
    dataZoom: [
      { type: "inside", xAxisIndex: [0], start: 0, end: 100 },
      {
        type: "slider",
        xAxisIndex: [0],
        left: 56,
        right: 24,
        bottom: 10,
        height: 24,
        borderColor: "var(--line)",
        fillerColor: "rgba(var(--brand-rgb), 0.14)",
        backgroundColor: "rgba(var(--bg-soft-rgb), 0.45)",
        moveHandleStyle: { color: "var(--series-blue)" },
        handleStyle: { color: "var(--ink-inverse)", borderColor: "var(--series-blue)" },
        textStyle: { color: "var(--ink-3)" },
      },
    ],
    series: chartSeries,
  };
}
