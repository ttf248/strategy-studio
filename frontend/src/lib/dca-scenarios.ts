import type { DcaComparisonResponse, DcaDetailsResponse, DcaStrategyResult, DcaEquityPoint } from "./api-types/dca";
import type { MarketDataPriceBar } from "./api-types/market-data";
import type { DcaParameters } from "@/components/market-data/dca-settings-form";

export type ScenarioKey = "fall" | "flat" | "rise" | "volatile";
export type StrategyKey = DcaStrategyResult["strategy"];
export type Percentiles<T = number> = { p10: T; p50: T; p90: T };
export type ScenarioAssumption = { return_pct: number; volatility_multiplier: number; half_life_days: number };
export const SCENARIO_NAMES = ["大幅下跌", "低波动横盘", "大幅上涨", "高波动震荡"];
export type ScenarioContext = {
  symbol: string; currency: string; currency_source: string; valuation_date: string; price: number; age_days: number;
  fingerprint: string; model_version: "dca-scenario-v5"; order_rule: DcaComparisonResponse["order_rule"];
  annual_volatility_pct: number | null; sample_count: number; reference_error: string | null;
  correlation: number; beta: number; reference_volatility: number; reference_price: number | null;
  reference_sample_count: number; assumed_volume: number | null; warnings: string[];
};
export type ScenarioDraft = {
  cost: number | null; units: number | null; months: number; seed: number;
  manual_volatility: number | null; assumptions: ScenarioAssumption[]; parameters: DcaParameters;
};
export type ScenarioRequest = ScenarioDraft & {
  cost: number; units: number; symbol: string; fingerprint: string; model_version: "dca-scenario-v5";
};
export type ScenarioMetrics = "profit" | "total_profit" | "return_pct" | "total_return_pct" | "final_value" |
  "market_value" | "cash_balance" | "max_drawdown_pct" | "pending_units" | "unfilled_units" | "buy_count" |
  "skip_count" | "units" | "excess_hold" | "excess_fixed" | "additional_contributions" | "fees" | "base_contributions" | "supplemental_contributions" | "budget_cash";
export type ScenarioStrategy = {
  strategy: StrategyKey; status: "ok" | "unavailable"; reason?: string;
  metrics?: Record<ScenarioMetrics, Percentiles>;
  loss_fraction?: number; recovery_fraction?: number; representatives?: Percentiles;
  profit_curve?: Percentiles<number[]>;
};
export type ScenarioResponse = {
  context: ScenarioContext; seed: number; path_count: number; months: number; dates: string[];
  opening: { cost: number; units: number; market_value: number; profit: number; average_cost: number };
  assumptions: ScenarioAssumption[];
  scenarios: { key: ScenarioKey; label: string; strategies: ScenarioStrategy[];
    price_curve: Percentiles<number[]>; hold_profit_curve: Percentiles<number[]> }[];
};
export type ScenarioDetails = {
  context: ScenarioContext; scenario: ScenarioKey; path_id: number;
  price_bars: MarketDataPriceBar[];
  details: Omit<DcaDetailsResponse, "result" | "equity_curve"> & {
    result: DcaStrategyResult & { total_profit: number; total_return_pct: number; additional_contributions: number; units: number };
    equity_curve: (DcaEquityPoint & { total_profit: number; total_return_pct: number })[];
  };
};
export type ScenarioState = {
  draft: ScenarioDraft; submitted: ScenarioRequest | null; result: ScenarioResponse | null;
  loading: boolean; error: string | null; scenario: ScenarioKey; strategy: StrategyKey;
  progress: ScenarioProgress | null; pathId: number | null; returnBasis: "future" | "total";
};
export type ScenarioProgress = { type: "progress"; completed: number; total: number; scenario: ScenarioKey | null; stage: string };
export type ScenarioEvent = ScenarioProgress | { type: "result"; data: ScenarioResponse } | { type: "error"; message: string };
export function createScenarioState(parameters: DcaParameters, strategy: StrategyKey): ScenarioState {
  return { draft: { cost: null, units: null, months: 12, seed: 42, manual_volatility: null,
    assumptions: [[-40, 1], [0, .35], [40, 1], [0, 1.5]].map(([return_pct, volatility_multiplier]) => ({ return_pct, volatility_multiplier, half_life_days: 20 })),
    parameters: { ...parameters } }, submitted: null, result: null, loading: false, error: null,
    scenario: "fall", strategy, progress: null, pathId: null, returnBasis: "future" };
}


export function validateScenarioDraft(draft: ScenarioDraft, context: ScenarioContext | null): string | null {
  if (!context) return "请先加载当前持仓估值。";
  if (draft.cost == null || !Number.isFinite(draft.cost) || draft.cost <= 0 || draft.cost > 1e12) return "请填写当前剩余持仓总成本。";
  if (draft.units == null || !Number.isFinite(draft.units) || draft.units <= 0 || draft.units > 1e12) return "请填写当前持股数量。";
  if (Number(draft.cost.toFixed(2)) !== draft.cost) return "持仓总成本最多保留两位小数。";
  if (Number(draft.units.toFixed(6)) !== draft.units) return "持股数量最多保留六位小数。";
  if (draft.manual_volatility != null && (!Number.isFinite(draft.manual_volatility) || draft.manual_volatility < 0 || draft.manual_volatility > 300)) return "人工波动率须为 0～300%。";
  if (context.annual_volatility_pct == null && draft.manual_volatility == null) return "历史样本不足，请明确填写并确认人工年化波动率。";
  if (context.assumed_volume == null && draft.parameters.investment_mode !== "ideal_amount") return "缺少成交量，请先补齐行情。";
  if (!Number.isInteger(draft.seed) || draft.seed < 0 || draft.seed > 2147483647) return "随机种子须为 0～2147483647 的整数。";
  if (draft.assumptions.some((a) => !Number.isFinite(a.return_pct) || a.return_pct < -95 || a.return_pct > 500 || !Number.isFinite(a.volatility_multiplier) || a.volatility_multiplier < 0 || a.volatility_multiplier > 3 || !Number.isInteger(a.half_life_days) || a.half_life_days < 1 || a.half_life_days > 252)) return "请检查情景涨跌幅、波动倍数和回复半衰期。";
  return null;
}
