import type { Coordinate } from "klinecharts";
import type { MarketDataIndicatorSeries, MarketDataPriceBar, MarketDataSignalEvent, MarketDataSignalSeries } from "./api-types/market-data";
import { formatKlinePrice, resolveKlinePricePrecision } from "./kline-axis";

export type KlineTradingIndicatorPreset = "none" | "trend" | "volatility" | "momentum" | "volume";

export type KlineTradingChartMode = "candlestick" | "line";

export type KlineVisibleDateRange = {
  startDate: string;
  endDate: string;
};

export type KlineTradingSignalPreset =
  | "none"
  | "custom_multi"
  | "all_signals"
  | "composite_daily_signal"
  | "ema_cross_20_100"
  | "merla_trend_sma_6_13"
  | "macd_cross_12_26_9"
  | "rsi_reversal_14"
  | "bollinger_reversion_20_2"
  | "donchian_breakout_20"
  | "volume_breakout_20";

const PRICE_OVERLAY_INDICATORS = new Set(["sma", "ema", "bollinger"]);

const SIGNAL_PRICE_FIELDS = new Set(["ema20", "ema100", "sma6", "sma13", "middle", "upper", "lower", "breakout_high"]);

const INDICATOR_FIELD_COLORS = ["var(--series-amber)", "var(--series-blue)", "var(--series-purple)", "var(--series-teal)", "var(--series-pink)", "var(--series-slate)"];

const INDICATOR_FIELD_COLOR_MAP: Record<string, Record<string, string>> = {
  sma: { sma: "var(--series-amber)" },
  ema: { ema: "var(--series-blue)" },
  macd: { dif: "var(--series-blue)", dea: "var(--series-amber)", hist: "var(--series-purple)" },
  bollinger: { middle: "var(--series-amber)", upper: "var(--series-blue)", lower: "var(--series-purple)" },
  atr: { atr: "var(--series-pink)" },
  rsi: { rsi: "var(--series-teal)" },
  stochastic: { k: "var(--series-blue)", d: "var(--series-amber)", j: "var(--series-purple)" },
  volume_ma: { volume_ma: "var(--series-pink)" },
  obv: { obv: "var(--series-teal)" },
};

const SIGNAL_FIELD_COLOR_MAP: Record<string, Record<string, string>> = {
  ema_cross_20_100: { ema20: "var(--series-amber)", ema100: "var(--series-blue)" },
  merla_trend_sma_6_13: { sma6: "var(--series-amber)", sma13: "var(--series-teal)" },
  bollinger_reversion_20_2: { middle: "var(--series-amber)", upper: "var(--series-blue)", lower: "var(--series-purple)" },
  donchian_breakout_20: { upper: "var(--series-teal)", lower: "var(--series-pink)", middle: "var(--ink-3)" },
  volume_breakout_20: { breakout_high: "var(--series-pink)" },
};

export const SIGNAL_META: Record<string, { color: string; shortLabel: string; label: string; lane: number; composite?: boolean }> = {
  composite_daily_signal: { color: "var(--ink-1)", shortLabel: "综", label: "综合", lane: 0, composite: true },
  ema_cross_20_100: { color: "var(--series-blue)", shortLabel: "E", label: "EMA", lane: 0 },
  merla_trend_sma_6_13: { color: "var(--series-teal)", shortLabel: "S", label: "SMA", lane: 1 },
  macd_cross_12_26_9: { color: "var(--series-purple)", shortLabel: "M", label: "MACD", lane: 2 },
  rsi_reversal_14: { color: "var(--series-teal)", shortLabel: "R", label: "RSI", lane: 3 },
  bollinger_reversion_20_2: { color: "var(--series-amber)", shortLabel: "B", label: "BOLL", lane: 4 },
  donchian_breakout_20: { color: "var(--series-teal)", shortLabel: "D", label: "通道", lane: 5 },
  volume_breakout_20: { color: "var(--series-pink)", shortLabel: "V", label: "量能", lane: 6 },
};

const SINGLE_SIGNAL_DIRECTION_COLORS: Record<SignalMarkerDirection, string> = {
  buy: "var(--up)",
  sell: "var(--down)",
};

const INDICATOR_DISPLAY_NAMES: Record<string, string> = {
  sma: "SMA",
  ema: "EMA",
  macd: "MACD",
  bollinger: "BOLL",
  atr: "ATR",
  rsi: "RSI",
  stochastic: "KDJ",
  volume_ma: "VOL MA",
  obv: "OBV",
};

const INDICATOR_FIELD_ORDER: Record<string, string[]> = {
  sma: ["sma"],
  ema: ["ema"],
  macd: ["dif", "dea", "hist"],
  bollinger: ["middle", "upper", "lower"],
  atr: ["atr"],
  rsi: ["rsi"],
  stochastic: ["k", "d", "j"],
  volume_ma: ["volume_ma"],
  obv: ["obv"],
};

const INDICATOR_FIELD_LABELS: Record<string, Record<string, string>> = {
  sma: { sma: "SMA" },
  ema: { ema: "EMA" },
  macd: { dif: "DIF", dea: "DEA", hist: "HIST" },
  bollinger: { middle: "MID", upper: "UP", lower: "LOW" },
  atr: { atr: "ATR" },
  rsi: { rsi: "RSI" },
  stochastic: { k: "K", d: "D", j: "J" },
  volume_ma: { volume_ma: "VOL MA" },
  obv: { obv: "OBV" },
};

const INDICATOR_PRESET_KEYS: Record<KlineTradingIndicatorPreset, string[]> = {
  none: [],
  trend: ["sma", "ema", "macd"],
  volatility: ["bollinger", "atr"],
  momentum: ["rsi", "stochastic"],
  volume: ["volume_ma", "obv"],
};

export function toTimestamp(value: string): number {
  const normalized = value.includes("T") ? value : value.replace(" ", "T");
  const parsed = Date.parse(normalized);
  return Number.isNaN(parsed) ? Date.now() : parsed;
}

function resolveIndicatorFields(series: MarketDataIndicatorSeries): string[] {
  const knownFields = INDICATOR_FIELD_ORDER[series.indicator_key];
  if (knownFields) return knownFields;
  const fieldSet = new Set<string>();
  for (const point of series.points) {
    for (const field of Object.keys(point.values)) {
      fieldSet.add(field);
    }
  }
  return Array.from(fieldSet);
}

export function clamp(value: number, min: number, max: number): number {
  return Math.max(min, Math.min(max, value));
}

type BackendDisplayPoint = {
  barTime: string;
  timestamp: number;
  value: number;
};

export type BackendDisplayLine = {
  id: string;
  label: string;
  color: string;
  points: BackendDisplayPoint[];
  renderKind?: "line" | "bar";
};

export type BackendIndicatorLayer = {
  key: string;
  label: string;
  layerKind: "price" | "sub";
  lines: BackendDisplayLine[];
};

export type PriceOverlayPath = {
  id: string;
  label: string;
  color: string;
  path: string;
};

export type HoverTooltipMetric = {
  label: string;
  value: string;
  color?: string;
};

export type HoverTooltipState = {
  x: number;
  y: number;
  barTime: string;
  title: string;
  changeText: string;
  changeTone: "up" | "down" | "flat";
  metrics: HoverTooltipMetric[];
  indicators: HoverTooltipMetric[];
  signals: string[];
};

export type ChartSignalEvent = MarketDataSignalEvent & {
  signal_key: string;
  signal_name: string;
};

type SignalMarkerDirection = "buy" | "sell";

export type SignalDisplayMarker = {
  id: string;
  x: number;
  y: number;
  anchorX: number;
  anchorY: number;
  color: string;
  label: string;
  title: string;
  direction: SignalMarkerDirection;
  composite: boolean;
  /**
   * 回测交易详情，由图表的 enableMarkerPopover 控制是否展示。
   */
  popoverContent?: TradeMarkerPopoverContent;
};

export type TradeMarkerPopoverContent = {
  trade_time: string;
  side: "buy" | "sell" | string;
  price: number;
  trade_type: string;
  pnl: number | null;
  peak_return_pct_in_position: number | null;
  trough_return_pct_in_position: number | null;
};

type SignalLegendItem = {
  key: string;
  label: string;
  shortLabel: string;
  color: string;
  composite: boolean;
};

export function buildSvgPath(coordinates: Array<Partial<Coordinate>>): string {
  return coordinates
    .filter((point) => typeof point.x === "number" && typeof point.y === "number")
    .map((point, index) => `${index === 0 ? "M" : "L"}${Number(point.x).toFixed(2)},${Number(point.y).toFixed(2)}`)
    .join(" ");
}

export function formatTooltipDateTime(value: string): string {
  return value.replace("T", " ").slice(0, 19);
}

export function formatPriceValue(value: number | null | undefined, precision?: number): string {
  if (value == null || !Number.isFinite(value)) return "—";
  return formatKlinePrice(value, precision ?? resolveKlinePricePrecision([{ open: value, high: value, low: value, close: value }]));
}

export function formatMetricValue(value: number | null | undefined): string {
  if (value == null || Number.isNaN(value)) return "-";
  if (Math.abs(value) >= 1000000) return `${(value / 1000000).toFixed(2)}M`;
  if (Math.abs(value) >= 1000) return `${(value / 1000).toFixed(2)}K`;
  return value.toFixed(Math.abs(value) >= 100 ? 2 : 4);
}

export function formatVolumeValue(value: number | null | undefined): string {
  if (value == null || Number.isNaN(value)) return "-";
  return Math.round(value).toLocaleString();
}

export function focusDateKey(value: string | null | undefined): string {
  return String(value || "").trim().slice(0, 10);
}

export function resolveFocusDataIndex(bars: MarketDataPriceBar[], focusBarTime: string | null | undefined): number {
  if (bars.length === 0) return -1;
  const normalizedBarTime = String(focusBarTime || "").trim();
  if (!normalizedBarTime) return -1;
  const exactIndex = bars.findIndex((item) => item.bar_time === normalizedBarTime);
  if (exactIndex >= 0) return exactIndex;
  const targetDateKey = focusDateKey(normalizedBarTime);
  if (!targetDateKey) return -1;
  const sameDateIndex = bars.findIndex((item) => focusDateKey(item.bar_time) === targetDateKey);
  if (sameDateIndex >= 0) return sameDateIndex;
  const targetTimestamp = toTimestamp(targetDateKey);
  let nearestIndex = -1;
  let nearestDistance = Number.POSITIVE_INFINITY;
  for (let index = 0; index < bars.length; index += 1) {
    const distance = Math.abs(toTimestamp(bars[index].bar_time) - targetTimestamp);
    if (distance < nearestDistance) {
      nearestDistance = distance;
      nearestIndex = index;
    }
  }
  return nearestIndex;
}

function resolveFallbackFieldColor(scopeKey: string, field: string, index: number, usedColors: Set<string>): string {
  const seed = Array.from(`${scopeKey}:${field}`).reduce((total, char) => total + char.charCodeAt(0), index);
  for (let offset = 0; offset < INDICATOR_FIELD_COLORS.length; offset += 1) {
    const color = INDICATOR_FIELD_COLORS[(seed + offset) % INDICATOR_FIELD_COLORS.length];
    if (!usedColors.has(color)) return color;
  }
  return INDICATOR_FIELD_COLORS[index % INDICATOR_FIELD_COLORS.length];
}

function resolveIndicatorFieldColor(indicatorKey: string, field: string, index: number, usedColors: Set<string>): string {
  const color = INDICATOR_FIELD_COLOR_MAP[indicatorKey]?.[field];
  return color && !usedColors.has(color) ? color : resolveFallbackFieldColor(indicatorKey, field, index, usedColors);
}

function resolveSignalFieldColor(signalKey: string, field: string, index: number, usedColors: Set<string>): string {
  const color = SIGNAL_FIELD_COLOR_MAP[signalKey]?.[field];
  return color && !usedColors.has(color) ? color : resolveFallbackFieldColor(signalKey, field, index, usedColors);
}

function buildIndicatorLayer(series: MarketDataIndicatorSeries): BackendIndicatorLayer | null {
  const fields = resolveIndicatorFields(series);
  const usedColors = new Set<string>();
  const lines = fields
    .map((field, index) => {
      const color = resolveIndicatorFieldColor(series.indicator_key, field, index, usedColors);
      usedColors.add(color);
      return {
        id: `${series.indicator_key}:${field}`,
        label: INDICATOR_FIELD_LABELS[series.indicator_key]?.[field] ?? field.toUpperCase(),
        color,
        renderKind: series.indicator_key === "macd" && field === "hist" ? "bar" as const : "line" as const,
        points: series.points
          .map((point) => {
            const value = point.values[field];
            if (typeof value !== "number") return null;
            return { barTime: point.bar_time, timestamp: toTimestamp(point.bar_time), value };
          })
          .filter((point): point is BackendDisplayPoint => point !== null),
      };
    })
    .filter((line) => line.points.length > 0);
  if (lines.length === 0) return null;
  return {
    key: series.indicator_key,
    label: INDICATOR_DISPLAY_NAMES[series.indicator_key] ?? series.indicator_key.toUpperCase(),
    layerKind: PRICE_OVERLAY_INDICATORS.has(series.indicator_key) ? "price" : "sub",
    lines,
  };
}

export function buildIndicatorLayers(
  preset: KlineTradingIndicatorPreset,
  seriesMap: Record<string, MarketDataIndicatorSeries>,
): BackendIndicatorLayer[] {
  return INDICATOR_PRESET_KEYS[preset]
    .map((indicatorKey) => seriesMap[indicatorKey])
    .filter((series): series is MarketDataIndicatorSeries => Boolean(series))
    .map(buildIndicatorLayer)
    .filter((layer): layer is BackendIndicatorLayer => layer !== null);
}

function resolveActiveSignalKeys(
  preset: KlineTradingSignalPreset,
  signalSeries: Record<string, MarketDataSignalSeries>,
  selectedSignalKeys: string[] = [],
): string[] {
  if (preset === "none") return [];
  if (preset === "custom_multi") return selectedSignalKeys.filter((key) => Boolean(signalSeries[key]));
  if (preset === "all_signals") return Object.keys(signalSeries);
  return [preset].filter((key) => Boolean(signalSeries[key]));
}

export function buildSignalLines(
  preset: KlineTradingSignalPreset,
  signalSeries: Record<string, MarketDataSignalSeries>,
  selectedSignalKeys: string[] = [],
): BackendDisplayLine[] {
  if (preset === "all_signals" || preset === "custom_multi") return [];
  const activeKeys = resolveActiveSignalKeys(preset, signalSeries, selectedSignalKeys);
  return activeKeys.flatMap((signalKey) => {
    const signal = signalSeries[signalKey];
    const style = SIGNAL_META[signalKey] ?? { color: "var(--series-slate)", shortLabel: signal.display_name.slice(0, 1), label: signal.display_name, lane: 0 };
    const usedColors = new Set<string>();
    const priceLines = signal.series.filter((line) => SIGNAL_PRICE_FIELDS.has(line.field));
    return priceLines
      .map((line, index) => {
        const color = resolveSignalFieldColor(signalKey, line.field, index, usedColors);
        usedColors.add(color);
        return {
          id: `signal:${signalKey}:${line.field}`,
          label: `${style.shortLabel} ${line.name}`,
          color,
          points: line.points
            .filter((point) => typeof point.value === "number")
            .map((point) => ({ barTime: point.bar_time, timestamp: toTimestamp(point.bar_time), value: point.value as number })),
        };
      });
  });
}

export function buildSignalEvents(
  preset: KlineTradingSignalPreset,
  signalSeries: Record<string, MarketDataSignalSeries>,
  selectedSignalKeys: string[] = [],
): ChartSignalEvent[] {
  const MAX_EVENTS = 500;
  const events = resolveActiveSignalKeys(preset, signalSeries, selectedSignalKeys)
    .flatMap((signalKey) => {
      const signal = signalSeries[signalKey];
      return signal.events
        .filter((event) => event.price != null)
        .map((event) => ({
          ...event,
          signal_key: signalKey,
          signal_name: signal.display_name,
        }));
    })
    .sort((left, right) => left.bar_time.localeCompare(right.bar_time));
  return events.length > MAX_EVENTS ? events.slice(-MAX_EVENTS) : events;
}

export function isBuySignalEvent(eventType: string): boolean {
  return /buy|golden|rebound|breakout|trend_up|bullish/i.test(eventType);
}

export function signalDirection(eventType: string): SignalMarkerDirection {
  return isBuySignalEvent(eventType) ? "buy" : "sell";
}

export function markerWidth(label: string, composite: boolean): number {
  return Math.max(composite ? 42 : 30, label.length * 13 + 12);
}

export function resolveSignalMarkerColor(preset: KlineTradingSignalPreset, direction: SignalMarkerDirection, sourceColor: string): string {
  return preset === "all_signals" || preset === "custom_multi" ? sourceColor : SINGLE_SIGNAL_DIRECTION_COLORS[direction];
}

export function buildSignalLegendItems(events: ChartSignalEvent[]): SignalLegendItem[] {
  const seen = new Set<string>();
  return events
    .map((event) => event.signal_key)
    .sort((left, right) => {
      const leftMeta = SIGNAL_META[left];
      const rightMeta = SIGNAL_META[right];
      if (leftMeta?.composite && !rightMeta?.composite) return -1;
      if (!leftMeta?.composite && rightMeta?.composite) return 1;
      return (leftMeta?.lane ?? 99) - (rightMeta?.lane ?? 99);
    })
    .filter((signalKey) => {
      if (seen.has(signalKey)) return false;
      seen.add(signalKey);
      return true;
    })
    .map((signalKey) => {
      const meta = SIGNAL_META[signalKey] ?? { color: "var(--series-slate)", shortLabel: "信", label: signalKey, lane: 0 };
      return {
        key: signalKey,
        label: meta.label,
        shortLabel: meta.shortLabel,
        color: meta.color,
        composite: Boolean(meta.composite),
      };
    });
}
