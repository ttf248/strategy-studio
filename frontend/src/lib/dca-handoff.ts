import { DEFAULT_DCA_PARAMETERS, isDcaIsoDate, type DcaParameters } from "./dca-config-rules";
import { sanitizeSavedParameters } from "./dca-presets";
import type { StrategyKey } from "./api-types/dca";
import type { DcaMode } from "./dca-workspace";
import type { RollingStartStep } from "./dca-rolling";

export const DCA_HANDOFF_STORAGE_PREFIX = "strategy-studio:dca:handoff:v1:";
export const DCA_HANDOFF_TTL_MS = 10 * 60 * 1000;
export const DCA_HANDOFF_MAX_ENTRIES = 16;
export type DcaKlineHandoffPayload = {
  version: 1;
  createdAt: number;
  source: "pool-table" | "pool-detail" | "pool-rolling-extreme";
  sourceLabel: string;
  symbol: string;
  mode: DcaMode;
  strategy: StrategyKey;
  parameters: DcaParameters;
  startDate?: string | null;
  endDate?: string | null;
  rollingMonths?: number | null;
  rollingStartStep?: RollingStartStep | null;
};

export function parseHandoffStrategy(value: unknown): StrategyKey | null {
  return value === "fixed" || value === "alipay" || value === "alipay_change" || value === "danjuan" ? value : null;
}

function entries(storage: Storage, now: number) {
  const keys = Array.from({ length: storage.length }, (_, i) => storage.key(i));
  return keys.flatMap((key, index) => {
    if (!key?.startsWith(DCA_HANDOFF_STORAGE_PREFIX)) return [];
    try {
      const data = JSON.parse(storage.getItem(key) ?? "null");
      if (data?.version === 1 && Number.isFinite(data.createdAt) && data.createdAt <= now
        && now - data.createdAt < DCA_HANDOFF_TTL_MS) return [{ key, createdAt: data.createdAt as number, index }];
    } catch { /* 损坏的凭证不再保留。 */ }
    storage.removeItem(key);
    return [];
  }).sort((left, right) => right.createdAt - left.createdAt || right.index - left.index);
}

export function pruneExpiredHandoffs(now = Date.now()): void {
  try { entries(window.sessionStorage, now); } catch { /* 存储可能不可用。 */ }
}

export function createPoolToKlineHref(payload: Omit<DcaKlineHandoffPayload, "version" | "createdAt">): string {
  const query = new URLSearchParams({ symbol: payload.symbol, interval: "1d", dca_mode: payload.mode, dca_strategy: payload.strategy });
  if (payload.startDate) query.set("dca_start", payload.startDate);
  if (payload.endDate) query.set("dca_end", payload.endDate);
  try {
    const storage = window.sessionStorage;
    const now = Date.now();
    const existing = entries(storage, now);
    for (const entry of existing.slice(DCA_HANDOFF_MAX_ENTRIES - 1)) storage.removeItem(entry.key);
    const token = globalThis.crypto?.randomUUID?.() ?? `${now}-${Math.random().toString(36).slice(2)}`;
    storage.setItem(DCA_HANDOFF_STORAGE_PREFIX + token, JSON.stringify({ ...payload, createdAt: now, version: 1 }));
    query.set("dca_handoff", token);
  } catch { /* 可读 URL 参数支持降级访问。 */ }
  return `/market-data/kline?${query}`;
}

export function consumeDcaKlineHandoff(token: string | null, expectedSymbol: string): DcaKlineHandoffPayload | null {
  if (!token || !/^[\w-]{1,100}$/.test(token)) return null;
  try {
    const storage = window.sessionStorage;
    const key = DCA_HANDOFF_STORAGE_PREFIX + token;
    if (!entries(storage, Date.now()).some(entry => entry.key === key)) return null;
    const data = JSON.parse(storage.getItem(key) ?? "null");
    if (!data || typeof data.symbol !== "string" || data.symbol.toUpperCase() !== expectedSymbol.toUpperCase()) return null;
    storage.removeItem(key);
    if (!["pool-table", "pool-detail", "pool-rolling-extreme"].includes(data.source) || typeof data.sourceLabel !== "string"
      || (data.mode !== "history" && data.mode !== "rolling") || !parseHandoffStrategy(data.strategy)
      || !data.parameters || typeof data.parameters !== "object" || Array.isArray(data.parameters)) return null;
    if (data.mode === "history" && (!isDcaIsoDate(data.startDate) || !isDcaIsoDate(data.endDate) || data.startDate > data.endDate)) return null;
    return {
      ...data, parameters: sanitizeSavedParameters(data.parameters, DEFAULT_DCA_PARAMETERS),
      startDate: isDcaIsoDate(data.startDate) ? data.startDate : null,
      endDate: isDcaIsoDate(data.endDate) ? data.endDate : null,
      rollingMonths: Number.isInteger(data.rollingMonths) && data.rollingMonths >= 3 && data.rollingMonths <= 1200 ? data.rollingMonths : null,
      rollingStartStep: data.rollingStartStep === "daily" || data.rollingStartStep === "weekly" ? data.rollingStartStep : null,
    };
  } catch { return null; }
}
