import type { DcaOpeningRequestFields } from "./api-types/dca";

export type OpeningInputMode = "amount_return" | "cost_units";

export type OpeningDraftState = {
  enabled: boolean;
  mode: OpeningInputMode;
  amount: string;
  returnPct: string;
  cost: string;
  units: string;
};

export type OpeningValidation = {
  error: string | null;
  fields: DcaOpeningRequestFields;
  preview: {
    estimatedCost: number;
    estimatedProfit: number;
  } | null;
};

const MAX_VALUE = 1e12;
const AMOUNT_DECIMALS = /^\d+(\.\d{1,2})?$/;
const UNITS_DECIMALS = /^\d+(\.\d{1,6})?$/;

export function hasOpeningPosition(fields?: DcaOpeningRequestFields | null): boolean {
  if (!fields) return false;
  return (
    (fields.opening_amount != null && fields.opening_return_pct != null) ||
    (fields.opening_cost != null && fields.opening_units != null)
  );
}

export function openingDraftFromFields(fields?: DcaOpeningRequestFields | null): OpeningDraftState {
  if (fields?.opening_cost != null && fields?.opening_units != null) {
    return {
      enabled: true,
      mode: "cost_units",
      amount: "10000",
      returnPct: "-15",
      cost: String(fields.opening_cost),
      units: String(fields.opening_units),
    };
  }
  if (fields?.opening_amount != null && fields?.opening_return_pct != null) {
    return {
      enabled: true,
      mode: "amount_return",
      amount: String(fields.opening_amount),
      returnPct: String(fields.opening_return_pct),
      cost: "10000",
      units: "100",
    };
  }
  return {
    enabled: false,
    mode: "amount_return",
    amount: "10000",
    returnPct: "-15",
    cost: "10000",
    units: "100",
  };
}

export function validateOpeningDraft(draft: OpeningDraftState): OpeningValidation {
  if (!draft.enabled) {
    return { error: null, fields: {}, preview: null };
  }
  if (draft.mode === "amount_return") {
    const amountText = draft.amount.trim();
    const returnText = draft.returnPct.trim();
    const amount = Number(amountText);
    const returnPct = Number(returnText);
    if (!amountText || !Number.isFinite(amount) || amount <= 0 || amount > MAX_VALUE || !AMOUNT_DECIMALS.test(amountText)) {
      return { error: "期初持有金额须大于 0，最多保留 2 位小数。", fields: {}, preview: null };
    }
    if (!returnText || !Number.isFinite(returnPct) || returnPct <= -100 || returnPct > 100000) {
      return { error: "期初持仓涨跌幅须大于 -100% 且不超过 100000%。", fields: {}, preview: null };
    }
    const factor = 1 + returnPct / 100;
    const estimatedCost = Math.round((amount / factor) * 100) / 100;
    const estimatedProfit = Math.round((amount - estimatedCost) * 100) / 100;
    return {
      error: null,
      fields: { opening_amount: amount, opening_return_pct: returnPct },
      preview: { estimatedCost, estimatedProfit },
    };
  }
  const costText = draft.cost.trim();
  const unitsText = draft.units.trim();
  const cost = Number(costText);
  const units = Number(unitsText);
  if (!costText || !Number.isFinite(cost) || cost <= 0 || cost > MAX_VALUE || !AMOUNT_DECIMALS.test(costText)) {
    return { error: "期初总成本须大于 0，最多保留 2 位小数。", fields: {}, preview: null };
  }
  if (!unitsText || !Number.isFinite(units) || units <= 0 || units > MAX_VALUE || !UNITS_DECIMALS.test(unitsText)) {
    return { error: "期初持股数量须大于 0，最多保留 6 位小数。", fields: {}, preview: null };
  }
  return {
    error: null,
    fields: { opening_cost: cost, opening_units: units },
    preview: null,
  };
}

export function stripOpeningFields<T extends DcaOpeningRequestFields>(params: T): T {
  const next = { ...params };
  delete next.opening_amount;
  delete next.opening_return_pct;
  delete next.opening_cost;
  delete next.opening_units;
  return next;
}

export function applyOpeningFields<T extends DcaOpeningRequestFields>(params: T, fields: DcaOpeningRequestFields): T {
  const clean = stripOpeningFields(params);
  if (fields.opening_amount != null && fields.opening_return_pct != null) {
    return { ...clean, opening_amount: fields.opening_amount, opening_return_pct: fields.opening_return_pct };
  }
  if (fields.opening_cost != null && fields.opening_units != null) {
    return { ...clean, opening_cost: fields.opening_cost, opening_units: fields.opening_units };
  }
  return clean;
}

export function formatOpeningSummary(fields: DcaOpeningRequestFields | null | undefined, currency = ""): string | null {
  if (!fields) return null;
  const suffix = currency ? ` ${currency}` : "";
  if (fields.opening_amount != null && fields.opening_return_pct != null) {
    const sign = fields.opening_return_pct > 0 ? "+" : "";
    return `已有持仓：金额 ${fields.opening_amount.toLocaleString("zh-CN", { maximumFractionDigits: 2 })}${suffix}（${sign}${fields.opening_return_pct}%）`;
  }
  if (fields.opening_cost != null && fields.opening_units != null) {
    return `已有持仓：成本 ${fields.opening_cost.toLocaleString("zh-CN", { maximumFractionDigits: 2 })}${suffix} · ${fields.opening_units.toLocaleString("zh-CN", { maximumFractionDigits: 4 })} 股`;
  }
  return null;
}
