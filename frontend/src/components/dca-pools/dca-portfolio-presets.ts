import { REBALANCE_MODE_LABELS, type PortfolioAllocation, type PortfolioBacktestRequest, type PortfolioRebalanceMode } from "@/lib/dca-portfolio";
import type { DcaScheduleFields } from "@/lib/dca-schedule";

const presetKey = "strategy-studio:dca:portfolio-presets:v1";
const recentKey = "strategy-studio:dca:portfolio-recent:v1";
export type SavedPortfolioPreset = {
  id: string;
  name: string;
  builtin?: boolean;
  allocations: PortfolioAllocation[];
  base_amount?: number;
  schedule?: DcaScheduleFields;
  rebalance_mode?: PortfolioRebalanceMode;
  rebalance_drift_pct?: number;
};

function storage(): Storage | null {
  try { return window.localStorage; } catch { return null; }
}
function read(key: string, data: Storage | null): unknown[] {
  try {
    const value = JSON.parse(data?.getItem(key) ?? "[]");
    return Array.isArray(value) ? value : [];
  } catch { return []; }
}
function write(key: string, value: unknown[], data: Storage | null) {
  try { data?.setItem(key, JSON.stringify(value)); } catch { /* 当前会话仍可使用已保存的草稿。 */ }
}

export function cleanPortfolioAllocations(value: unknown): PortfolioAllocation[] {
  if (!Array.isArray(value)) return [];
  const symbols = new Set<string>();
  const next: PortfolioAllocation[] = [];
  for (const item of value) {
    if (!item || typeof item.symbol !== "string" || typeof item.weight !== "number") continue;
    const symbol = item.symbol.trim().toUpperCase();
    if (!/^[A-Z0-9^][A-Z0-9.^=-]{0,79}$/.test(symbol) || symbols.has(symbol) || !Number.isFinite(item.weight) || item.weight <= 0 || item.weight > 1000) continue;
    symbols.add(symbol);
    next.push({ symbol, weight: item.weight });
    if (next.length === 10) break;
  }
  return next;
}

export function equalizeWeights(allocations: PortfolioAllocation[]): PortfolioAllocation[] {
  return allocations.map(item => ({ ...item, weight: 1 }));
}

function sanitizeSchedule(schedule: Partial<DcaScheduleFields> | undefined): DcaScheduleFields | undefined {
  if (!schedule || (schedule.frequency !== "weekly" && schedule.frequency !== "monthly")) return undefined;
  const weekdays = Array.isArray(schedule.weekdays)
    ? [...new Set(schedule.weekdays.filter(day => Number.isInteger(day) && day >= 1 && day <= 7))].sort((a, b) => a - b) : [];
  const monthDay = schedule.month_day;
  return { frequency: schedule.frequency, weekdays: weekdays.length ? weekdays : [3],
    month_day: monthDay != null && Number.isInteger(monthDay) && monthDay >= 1 && monthDay <= 31 ? monthDay : 1 };
}

function sanitizePreset(value: unknown): SavedPortfolioPreset | null {
  if (!value || typeof value !== "object") return null;
  const preset = value as Partial<SavedPortfolioPreset>;
  const allocations = cleanPortfolioAllocations(preset.allocations);
  const name = typeof preset.name === "string" ? preset.name.trim().slice(0, 32) : "";
  if (!name || typeof preset.id !== "string" || allocations.length < 2) return null;
  const base = preset.base_amount ?? NaN;
  const drift = preset.rebalance_drift_pct ?? NaN;
  return { id: preset.id, name, allocations, schedule: sanitizeSchedule(preset.schedule),
    base_amount: Number.isInteger(base) && base >= 1 && base <= 1e9 ? base : undefined,
    rebalance_mode: preset.rebalance_mode && Object.hasOwn(REBALANCE_MODE_LABELS, preset.rebalance_mode) ? preset.rebalance_mode : undefined,
    rebalance_drift_pct: drift >= .5 && drift <= 50 ? drift : undefined };
}

export function loadPortfolioPresets(data = storage()): SavedPortfolioPreset[] {
  const seen = new Set<string>();
  return read(presetKey, data).flatMap(item => {
    const preset = sanitizePreset(item);
    if (!preset || seen.has(preset.id)) return [];
    seen.add(preset.id);
    return [preset];
  }).slice(0, 12);
}

export function savePortfolioPreset(preset: Omit<SavedPortfolioPreset, "id" | "builtin">, data = storage()): SavedPortfolioPreset[] {
  const existing = loadPortfolioPresets(data);
  const next = sanitizePreset({ ...preset, id: globalThis.crypto?.randomUUID?.() ?? String(Date.now()) });
  if (!next) return existing;
  const presets = [next, ...existing.filter(item => item.name !== next.name)].slice(0, 12);
  write(presetKey, presets, data);
  return presets;
}

export function deletePortfolioPreset(id: string, data = storage()): SavedPortfolioPreset[] {
  const next = loadPortfolioPresets(data).filter(preset => preset.id !== id);
  write(presetKey, next, data);
  return next;
}

export function loadRecentPortfolios(data = storage()): PortfolioBacktestRequest[] {
  return read(recentKey, data).flatMap(item => {
    if (!item || typeof item !== "object") return [];
    const request = item as PortfolioBacktestRequest;
    const allocations = cleanPortfolioAllocations(request.allocations);
    const schedule = sanitizeSchedule(request);
    if (!schedule || allocations.length < 2 || typeof request.start_date !== "string" || typeof request.end_date !== "string") return [];
    return [{ ...request, ...schedule, allocations }];
  }).slice(0, 5);
}

export function rememberPortfolio(request: PortfolioBacktestRequest, data = storage()): PortfolioBacktestRequest[] {
  const recent = [request, ...loadRecentPortfolios(data).filter(item => JSON.stringify(item) !== JSON.stringify(request))].slice(0, 5);
  write(recentKey, recent, data);
  return recent;
}
