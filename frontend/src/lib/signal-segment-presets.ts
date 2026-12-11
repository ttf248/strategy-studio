import type { SignalSegmentDirection, SignalSegmentFilterPayload } from "@/lib/api-types/signals";

export type ScopeFilterValue = "" | `market:${string}` | `pool:${string}`;
export type SignalClosedFilter = "all" | "closed" | "open";

export const DEFAULT_SIGNAL_KEY = "merla_trend_sma_6_13";
export const DEFAULT_DAYS = 60;
export const DEFAULT_SORT = "direction_return:desc";

function cleanPayload(
  payload: SignalSegmentFilterPayload | undefined | null,
): SignalSegmentFilterPayload {
  const result: SignalSegmentFilterPayload = {};
  if (!payload) return result;
  for (const [key, raw] of Object.entries(payload)) {
    if (raw === undefined || raw === null) continue;
    if (typeof raw === "string" && raw.trim() === "") continue;
    (result as Record<string, unknown>)[key] = raw;
  }
  return result;
}

export interface ResolvedPresetApplication {
  signalKey: string;
  scope: ScopeFilterValue;
  closedFilter: SignalClosedFilter;
  direction: SignalSegmentDirection;
  days: number;
  startYear: number | null;
  endYear: number | null;
  startDate: string | null;
  endDate: string | null;
  sort: string;
  eventType: string;
  minHoldingDays: number | undefined;
  minReturn: number | undefined;
  minWinRate: number | undefined;
  minSignalCount: number | undefined;
  capitalLimits: Record<string, number | null>;
  includeSignalKey: boolean;
  includeScope: boolean;
  includeClosed: boolean;
  includeDirection: boolean;
  includeDays: boolean;
  includeEventType: boolean;
  includeMinHoldingDays: boolean;
  includeMinReturn: boolean;
  includeMinWinRate: boolean;
  includeMinSignalCount: boolean;
  includeCapitalLimits: boolean;
}

export function resolvePresetApplication(
  payload: SignalSegmentFilterPayload,
): ResolvedPresetApplication {
  const cleaned = cleanPayload(payload);
  const market = typeof cleaned.market === "string" ? cleaned.market : "";
  const pool = typeof cleaned.symbol_pool === "string" ? cleaned.symbol_pool : "";
  const scope: ScopeFilterValue = pool
    ? (`pool:${pool}` as ScopeFilterValue)
    : market
      ? (`market:${market}` as ScopeFilterValue)
      : "";
  const closedFilter: SignalClosedFilter =
    cleaned.closed === undefined ? "all" : cleaned.closed ? "closed" : "open";
  const direction = (cleaned.direction ?? "all") as SignalSegmentDirection;
  const days = typeof cleaned.days === "number" ? cleaned.days : DEFAULT_DAYS;
  const startYear = typeof cleaned.start_year === "number" ? cleaned.start_year : null;
  const endYear = typeof cleaned.end_year === "number" ? cleaned.end_year : null;
  // 日期窗口与年份窗口并存：新字段优先；preset 中只填了年份时仍可正常回放。
  const isValidIsoDate = (value: unknown): value is string =>
    typeof value === "string" && /^\d{4}-\d{2}-\d{2}$/.test(value.trim());
  const startDate = isValidIsoDate(cleaned.start_date) ? cleaned.start_date.trim() : null;
  const endDate = isValidIsoDate(cleaned.end_date) ? cleaned.end_date.trim() : null;
  const sort = cleaned.sort_by && cleaned.sort_order
    ? `${cleaned.sort_by}:${cleaned.sort_order}`
    : cleaned.sort_by
      ? `${cleaned.sort_by}:desc`
      : DEFAULT_SORT;
  const eventType = typeof cleaned.event_type === "string" ? cleaned.event_type : "";
  const minHoldingDays = typeof cleaned.min_holding_days === "number" && cleaned.min_holding_days > 0
    ? cleaned.min_holding_days
    : undefined;
  const minReturn = typeof cleaned.min_direction_return === "number"
    ? cleaned.min_direction_return
    : undefined;
  // 百分比胜率：仅接受正数，其它归零当未设置（避免 preset 里误传非数字）
  const minWinRate = typeof cleaned.min_win_rate === "number" && cleaned.min_win_rate >= 0
    ? cleaned.min_win_rate
    : undefined;
  const minSignalCount = typeof cleaned.min_signal_count === "number" && cleaned.min_signal_count > 0
    ? cleaned.min_signal_count
    : undefined;
  const capitalLimits = cleaned.capital_limits && typeof cleaned.capital_limits === "object"
    ? Object.fromEntries(
        Object.entries(cleaned.capital_limits as Record<string, unknown>)
          .filter(([marketKey, value]) => marketKey.trim() !== "" && typeof value === "number" && Number.isFinite(value) && value >= 0)
          .map(([marketKey, value]) => [marketKey, value as number]),
      ) as Record<string, number | null>
    : {};
  return {
    signalKey: typeof cleaned.signal_key === "string" && cleaned.signal_key
      ? cleaned.signal_key
      : DEFAULT_SIGNAL_KEY,
    scope,
    closedFilter,
    direction,
    days,
    startYear,
    endYear,
    startDate,
    endDate,
    sort,
    eventType,
    minHoldingDays,
    minReturn,
    minWinRate,
    minSignalCount,
    capitalLimits,
    includeSignalKey: cleaned.signal_key !== undefined,
    includeScope: cleaned.market !== undefined || cleaned.symbol_pool !== undefined,
    includeClosed: cleaned.closed !== undefined,
    includeDirection: cleaned.direction !== undefined,
    includeDays: cleaned.days !== undefined,
    includeEventType: cleaned.event_type !== undefined,
    includeMinHoldingDays: cleaned.min_holding_days !== undefined,
    includeMinReturn: cleaned.min_direction_return !== undefined,
    includeMinWinRate: cleaned.min_win_rate !== undefined,
    includeMinSignalCount: cleaned.min_signal_count !== undefined,
    includeCapitalLimits: cleaned.capital_limits !== undefined,
  };
}
