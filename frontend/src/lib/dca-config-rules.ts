import type { DcaComparisonRequest, DcaComparisonResponse } from "./api-types/dca";
import { applyOpeningFields, openingDraftFromFields, validateOpeningDraft } from "./dca-opening";
import type { RollingStartStep } from "./dca-rolling";
import { detectSchedulePreset, formatScheduleSummary, WEEKDAY_LABELS } from "./dca-schedule";

export type DcaParameters = Omit<DcaComparisonRequest, "symbol" | "start_date" | "end_date" | "include_curves">;
export const DEFAULT_DCA_PARAMETERS: DcaParameters = {
  investment_mode: "amount", base_amount: null, base_quantity: null, weekdays: [3, 5], ma_window: 250, danjuan_mode: "buy_less",
  fee_rate_bps: 0, minimum_fee: 0, frequency: "weekly", month_day: 1, reference_symbol: "510300.SS",
  execution_mode: "close", slippage_bps: 0, price_limit_bps: 200, volume_participation_pct: 100,
  reinvest_dividends: false, risk_free_rate_pct: 0, max_total_investment: null,
  take_profit_mode: "none", take_profit_pct: 20, trailing_drawdown_pct: 8, take_profit_sell_ratio_pct: 100,
};

export type DcaConfigSurface = "kline-history" | "kline-rolling" | "pool-history" | "pool-rolling";
type Field = keyof DcaParameters | "dates" | "pool_key" | "opening";
export type DcaConfigValidationResult = {
  valid: boolean;
  error: string | null;
  fieldErrors: Partial<Record<Field, string>>;
  customizedAdvancedCount: number;
  naturalSummary: string;
};

const advancedFields = [
  "reference_symbol", "ma_window", "danjuan_mode", "execution_mode", "price_limit_bps", "slippage_bps",
  "volume_participation_pct", "fee_rate_bps", "minimum_fee", "risk_free_rate_pct", "max_total_investment",
] as const;

export function isDcaIsoDate(value: unknown): value is string {
  if (typeof value !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
  const date = new Date(value);
  return Number.isFinite(date.valueOf()) && date.toISOString().slice(0, 10) === value;
}

export function normalizeDcaParameters(draft: DcaParameters, surface: DcaConfigSurface): DcaParameters {
  const next = applyOpeningFields({ ...DEFAULT_DCA_PARAMETERS, ...draft }, draft);
  next.reference_symbol = next.reference_symbol.trim().toUpperCase();
  next.weekdays = [...new Set(next.weekdays)].sort((a, b) => a - b);
  if (surface.startsWith("pool-") && next.investment_mode !== "quantity" && next.base_amount == null) next.base_amount = 1000;
  if (next.investment_mode === "ideal_amount") {
    Object.assign(next, { fee_rate_bps: 0, minimum_fee: 0, slippage_bps: 0, execution_mode: "close", volume_participation_pct: 100 });
  }
  if (next.execution_mode === "close") next.price_limit_bps = DEFAULT_DCA_PARAMETERS.price_limit_bps;
  return next;
}

export function countCustomizedAdvancedFields(params: DcaParameters): number {
  const normalized = normalizeDcaParameters(params, "kline-history");
  return advancedFields.filter(key => normalized[key] !== DEFAULT_DCA_PARAMETERS[key]).length;
}

export function formatDcaNaturalSummary(params: DcaParameters, options: {
  currency?: string; poolLabel?: string; dateRangeLabel?: string; startStep?: RollingStartStep;
} = {}): string {
  const quantity = params.investment_mode === "quantity";
  const amount = quantity ? params.base_quantity : params.base_amount;
  const investment = amount == null ? "自动一手" : `每期 ${amount.toLocaleString("zh-CN")}${quantity ? " 股／份" : options.currency ? ` ${options.currency}` : ""}`;
  const profit = params.take_profit_mode === "target_return" ? "目标止盈"
    : params.take_profit_mode === "trailing_stop" ? "移动止盈" : null;
  const preset = detectSchedulePreset(params);
  const schedule = preset === "weekly_single" ? `每${WEEKDAY_LABELS[(params.weekdays[0] ?? 3) - 1]}`
    : preset === "daily" ? "每个交易日" : formatScheduleSummary(params).split(" · ").at(-1);
  return [options.poolLabel, options.dateRangeLabel, schedule, investment,
    params.reinvest_dividends && "红利复投", profit && `${profit} +${params.take_profit_pct ?? 20}%`,
    options.startStep && (options.startStep === "weekly" ? "每周快速" : "每日精确")].filter(Boolean).join(" · ");
}

export function validateDcaConfig({ draft, surface, orderRule, poolKey, startDate, endDate, todayIso }: {
  draft: DcaParameters; surface: DcaConfigSurface; orderRule?: DcaComparisonResponse["order_rule"] | null;
  poolKey?: string; startDate?: string; endDate?: string; todayIso?: string;
}): DcaConfigValidationResult {
  const fieldErrors: DcaConfigValidationResult["fieldErrors"] = {};
  const valid = (value: number | null | undefined, min: number, max: number, integer = false) =>
    value != null && Number.isFinite(value) && value >= min && value <= max && (!integer || Number.isInteger(value));
  const params = normalizeDcaParameters(draft, surface);
  const pool = surface.startsWith("pool-");
  if (pool && !poolKey) fieldErrors.pool_key = "请选择股票池。";
  if (surface.endsWith("-history") && (pool || startDate !== undefined || endDate !== undefined)
    && (!isDcaIsoDate(startDate) || !isDcaIsoDate(endDate) || startDate > endDate || (todayIso && endDate > todayIso))) {
    fieldErrors.dates = "请填写有效的起止日期，截止日期不能晚于今天。";
  }
  if (params.investment_mode !== "quantity" && (pool || draft.base_amount != null) && !valid(draft.base_amount, 1, 1e9, true)) {
    fieldErrors.base_amount = "基准金额须为 1 至 1000000000 的整数。";
  }
  const quantity = params.base_quantity;
  if (params.investment_mode === "quantity" && quantity != null && (!valid(quantity, 1, 1e9, true) || orderRule &&
    (quantity < orderRule.minimum_quantity || (quantity - orderRule.minimum_quantity) % orderRule.quantity_step !== 0
      || (orderRule.maximum_quantity != null && quantity > orderRule.maximum_quantity)))) {
    fieldErrors.base_quantity = "基准股数须符合标的最小数量、递增单位及单笔上限。";
  }
  if (!params.weekdays.length || params.weekdays.some(day => !valid(day, 1, 7, true))) fieldErrors.weekdays = "每周至少保留一个有效买入日。";
  if (!valid(params.month_day, 1, 31, true)) fieldErrors.month_day = "每月日期需为 1 至 31。";
  const openingDraft = openingDraftFromFields(params);
  const opening = validateOpeningDraft(openingDraft);
  if (opening.error) fieldErrors.opening = opening.error;
  if (!opening.error && !openingDraft.enabled &&
    [draft.opening_amount, draft.opening_return_pct, draft.opening_cost, draft.opening_units].some(value => value != null)) {
    fieldErrors.opening = "请完整填写已有持仓的金额及涨跌幅，或总成本及持股数量。";
  }
  if (!/^[A-Z0-9^][A-Z0-9.^=-]{0,79}$/i.test(params.reference_symbol)) fieldErrors.reference_symbol = "请填写有效的均线参考代码。";
  const ranges = [
    ["fee_rate_bps", 0, 1000, "综合交易费率"], ["minimum_fee", 0, 1e6, "每笔最低费用"],
    ["slippage_bps", 0, 1000, "滑点"], ["price_limit_bps", 0, 10000, "买入上限幅度"],
    ["volume_participation_pct", .0001, 100, "成交量参与率"],
    ["risk_free_rate_pct", 0, 20, "无风险利率"],
    ...(params.take_profit_mode !== "none" ? [
      ["take_profit_pct", 1, 1000, "止盈触发收益率"], ["take_profit_sell_ratio_pct", 10, 100, "止盈卖出比例"],
    ] as const : []),
    ...(params.take_profit_mode === "trailing_stop" ? [["trailing_drawdown_pct", .5, 90, "高点回撤"]] as const : []),
  ] as const;
  for (const [key, min, max, label] of ranges) {
    if (!valid(params[key] ?? DEFAULT_DCA_PARAMETERS[key], min, max)) fieldErrors[key] = `${label}须为 ${min} 至 ${max}。`;
  }
  if (params.max_total_investment != null && !valid(params.max_total_investment, 1, 1e9, true)) {
    fieldErrors.max_total_investment = "累计投入上限须为 1 至 1000000000 的整数。";
  }
  const error = Object.values(fieldErrors)[0] ?? null;
  return { valid: !error, error, fieldErrors, customizedAdvancedCount: countCustomizedAdvancedFields(params), naturalSummary: formatDcaNaturalSummary(params) };
}
