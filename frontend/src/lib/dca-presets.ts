import { normalizeDcaParameters, type DcaParameters } from "./dca-config-rules";
import { applyOpeningFields } from "./dca-opening";
import type { RollingStartStep } from "@/lib/dca-rolling";

const LAST_PARAMS_KEY = "strategy-studio:dca:last-parameters:v1";
const PRESETS_KEY = "strategy-studio:dca:presets:v1";
const ROLLING_START_STEP_KEY = "strategy-studio:dca:rolling-start-step:v1";
const MAX_PRESETS = 12;

export type DcaSavedPreset = {
  id: string;
  name: string;
  parameters: DcaParameters;
  updatedAt: number;
  builtin?: boolean;
};

function getStorage(): Storage | null {
  try {
    if (typeof window !== "undefined" && window.localStorage) {
      return window.localStorage;
    }
  } catch {
    return null;
  }
  return null;
}

export function sanitizeSavedParameters(raw: unknown, fallback: DcaParameters): DcaParameters {
  if (!raw || typeof raw !== "object") return structuredClone(fallback);
  const src = raw as Record<string, unknown>;
  const next: DcaParameters = { ...structuredClone(fallback) };
  if (src.investment_mode === "amount" || src.investment_mode === "ideal_amount" || src.investment_mode === "quantity") {
    next.investment_mode = src.investment_mode;
  }
  if (src.base_amount === null || (typeof src.base_amount === "number" && Number.isInteger(src.base_amount) && src.base_amount >= 1 && src.base_amount <= 1e9)) {
    next.base_amount = src.base_amount;
  }
  if (src.base_quantity === null || (typeof src.base_quantity === "number" && Number.isInteger(src.base_quantity) && src.base_quantity >= 1 && src.base_quantity <= 1e9)) {
    next.base_quantity = src.base_quantity;
  }
  if (Array.isArray(src.weekdays)) {
    const validDays = Array.from(new Set(src.weekdays.filter((d): d is number => typeof d === "number" && Number.isInteger(d) && d >= 1 && d <= 7))).sort((a, b) => a - b);
    if (validDays.length > 0) next.weekdays = validDays;
  }
  if (src.frequency === "weekly" || src.frequency === "monthly") next.frequency = src.frequency;
  if (typeof src.month_day === "number" && Number.isInteger(src.month_day) && src.month_day >= 1 && src.month_day <= 31) {
    next.month_day = src.month_day;
  }
  if (src.ma_window === 180 || src.ma_window === 250 || src.ma_window === 500) next.ma_window = src.ma_window;
  if (src.danjuan_mode === "buy_less" || src.danjuan_mode === "fixed_minimum") next.danjuan_mode = src.danjuan_mode;
  if (typeof src.reference_symbol === "string" && /^[A-Z0-9^][A-Z0-9.^=-]{0,79}$/i.test(src.reference_symbol.trim())) {
    next.reference_symbol = src.reference_symbol.trim().toUpperCase();
  }
  if (typeof src.fee_rate_bps === "number" && Number.isFinite(src.fee_rate_bps) && src.fee_rate_bps >= 0 && src.fee_rate_bps <= 1000) {
    next.fee_rate_bps = src.fee_rate_bps;
  }
  if (typeof src.minimum_fee === "number" && Number.isFinite(src.minimum_fee) && src.minimum_fee >= 0 && src.minimum_fee <= 1e6) {
    next.minimum_fee = src.minimum_fee;
  }
  if (src.execution_mode === "close" || src.execution_mode === "bounded_close") next.execution_mode = src.execution_mode;
  if (typeof src.slippage_bps === "number" && Number.isFinite(src.slippage_bps) && src.slippage_bps >= 0 && src.slippage_bps <= 1000) {
    next.slippage_bps = src.slippage_bps;
  }
  if (typeof src.price_limit_bps === "number" && Number.isFinite(src.price_limit_bps) && src.price_limit_bps >= 0 && src.price_limit_bps <= 10000) {
    next.price_limit_bps = src.price_limit_bps;
  }
  if (typeof src.volume_participation_pct === "number" && Number.isFinite(src.volume_participation_pct) && src.volume_participation_pct > 0 && src.volume_participation_pct <= 100) {
    next.volume_participation_pct = src.volume_participation_pct;
  }
  if (typeof src.reinvest_dividends === "boolean") next.reinvest_dividends = src.reinvest_dividends;
  if (typeof src.risk_free_rate_pct === "number" && Number.isFinite(src.risk_free_rate_pct) && src.risk_free_rate_pct >= 0 && src.risk_free_rate_pct <= 20) {
    next.risk_free_rate_pct = src.risk_free_rate_pct;
  }
  if (src.max_total_investment === null || (typeof src.max_total_investment === "number" && Number.isInteger(src.max_total_investment) && src.max_total_investment >= 1 && src.max_total_investment <= 1e9)) {
    next.max_total_investment = src.max_total_investment;
  }
  if (src.take_profit_mode === "none" || src.take_profit_mode === "target_return" || src.take_profit_mode === "trailing_stop") {
    next.take_profit_mode = src.take_profit_mode;
  }
  if (typeof src.take_profit_pct === "number" && Number.isFinite(src.take_profit_pct) && src.take_profit_pct >= 1 && src.take_profit_pct <= 1000) {
    next.take_profit_pct = src.take_profit_pct;
  }
  if (typeof src.trailing_drawdown_pct === "number" && Number.isFinite(src.trailing_drawdown_pct) && src.trailing_drawdown_pct >= 0.5 && src.trailing_drawdown_pct <= 90) {
    next.trailing_drawdown_pct = src.trailing_drawdown_pct;
  }
  if (typeof src.take_profit_sell_ratio_pct === "number" && Number.isFinite(src.take_profit_sell_ratio_pct) && src.take_profit_sell_ratio_pct >= 10 && src.take_profit_sell_ratio_pct <= 100) {
    next.take_profit_sell_ratio_pct = src.take_profit_sell_ratio_pct;
  }
  if (typeof src.opening_amount === "number" && src.opening_amount > 0 && typeof src.opening_return_pct === "number" && src.opening_return_pct > -100) {
    next.opening_amount = src.opening_amount;
    next.opening_return_pct = src.opening_return_pct;
  } else if (typeof src.opening_cost === "number" && src.opening_cost > 0 && typeof src.opening_units === "number" && src.opening_units > 0) {
    next.opening_cost = src.opening_cost;
    next.opening_units = src.opening_units;
  }
  return applyOpeningFields(next, next);
}

export function loadSavedDcaParameters(fallback: DcaParameters, storage: Storage | null = getStorage()): DcaParameters {
  if (!storage) return structuredClone(fallback);
  try {
    const raw = storage.getItem(LAST_PARAMS_KEY);
    if (!raw) return structuredClone(fallback);
    return sanitizeSavedParameters(JSON.parse(raw), fallback);
  } catch {
    return structuredClone(fallback);
  }
}

export function saveLastDcaParameters(parameters: DcaParameters, storage: Storage | null = getStorage()): void {
  if (!storage) return;
  try {
    storage.setItem(LAST_PARAMS_KEY, JSON.stringify(parameters));
  } catch {
    // 忽略配额或隐私模式写入异常
  }
}

export function loadSavedRollingStartStep(storage: Storage | null = getStorage()): RollingStartStep {
  if (!storage) return "daily";
  try {
    const raw = storage.getItem(ROLLING_START_STEP_KEY);
    return raw === "weekly" ? "weekly" : "daily";
  } catch {
    return "daily";
  }
}

export function saveRollingStartStep(step: RollingStartStep, storage: Storage | null = getStorage()): void {
  if (!storage) return;
  try {
    storage.setItem(ROLLING_START_STEP_KEY, step);
  } catch {
    // 忽略配额或隐私模式写入异常
  }
}

export function builtinDcaPresets(fallback: DcaParameters): DcaSavedPreset[] {
  return [
    {
      id: "builtin-weekly-1000",
      name: "每周稳健",
      builtin: true,
      updatedAt: 0,
      parameters: { ...structuredClone(fallback), frequency: "weekly", weekdays: [3], base_amount: 1000 },
    },
    {
      id: "builtin-daily-200",
      name: "日定投平滑",
      builtin: true,
      updatedAt: 0,
      parameters: { ...structuredClone(fallback), frequency: "weekly", weekdays: [1, 2, 3, 4, 5], base_amount: 200 },
    },
    {
      id: "builtin-monthly-3000-tp",
      name: "月定投+20%止盈",
      builtin: true,
      updatedAt: 0,
      parameters: {
        ...structuredClone(fallback),
        frequency: "monthly",
        month_day: 1,
        base_amount: 3000,
        take_profit_mode: "target_return",
        take_profit_pct: 20,
        reinvest_dividends: true,
      },
    },
    {
      id: "builtin-opening-recovery",
      name: "水下持仓回本",
      builtin: true,
      updatedAt: 0,
      parameters: applyOpeningFields({ ...structuredClone(fallback), weekdays: [3], base_amount: 1000 },
        { opening_amount: 10000, opening_return_pct: -20 }),
    },
  ];
}

export function matchDcaPreset(value: DcaParameters, preset: DcaParameters): boolean {
  const current = normalizeDcaParameters(value, "kline-history");
  const target = normalizeDcaParameters(preset, "kline-history");
  const keys = new Set([...Object.keys(current), ...Object.keys(target)] as (keyof DcaParameters)[]);
  return [...keys].every(key => JSON.stringify(current[key]) === JSON.stringify(target[key]));
}

export function loadUserDcaPresets(fallback: DcaParameters, storage: Storage | null = getStorage()): DcaSavedPreset[] {
  if (!storage) return [];
  try {
    const raw = storage.getItem(PRESETS_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed
      .filter((item): item is Record<string, unknown> => Boolean(item && typeof item === "object" && typeof (item as Record<string, unknown>).name === "string"))
      .slice(0, MAX_PRESETS)
      .map((item) => ({
        id: typeof item.id === "string" ? item.id : `preset-${Date.now()}`,
        name: String(item.name).trim().slice(0, 32),
        parameters: sanitizeSavedParameters(item.parameters, fallback),
        updatedAt: typeof item.updatedAt === "number" ? item.updatedAt : Date.now(),
      }))
      .filter((item) => item.name.length > 0);
  } catch {
    return [];
  }
}

export function saveUserDcaPreset(
  name: string,
  parameters: DcaParameters,
  fallback: DcaParameters,
  storage: Storage | null = getStorage(),
): DcaSavedPreset[] {
  const cleanName = name.trim().slice(0, 32);
  const existing = loadUserDcaPresets(fallback, storage);
  if (!cleanName) return existing;
  const now = Date.now();
  const nextItem: DcaSavedPreset = {
    id: `user-${now}-${Math.random().toString(36).slice(2, 6)}`,
    name: cleanName,
    parameters: structuredClone(parameters),
    updatedAt: now,
  };
  const deduped = [nextItem, ...existing.filter((item) => item.name !== cleanName)].slice(0, MAX_PRESETS);
  if (storage) {
    try {
      storage.setItem(PRESETS_KEY, JSON.stringify(deduped));
    } catch {
      // 忽略写入异常
    }
  }
  return deduped;
}

export function deleteUserDcaPreset(
  id: string,
  fallback: DcaParameters,
  storage: Storage | null = getStorage(),
): DcaSavedPreset[] {
  const next = loadUserDcaPresets(fallback, storage).filter((item) => item.id !== id);
  if (storage) {
    try {
      storage.setItem(PRESETS_KEY, JSON.stringify(next));
    } catch {
      // 忽略写入异常
    }
  }
  return next;
}
