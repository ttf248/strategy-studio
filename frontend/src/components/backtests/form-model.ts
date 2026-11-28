
import dayjs from "dayjs";


import type { BacktestJob, StrategyTemplate } from "@/lib/api-types/research";
import type { MarketDataSignalDefinition } from "@/lib/api-types/market-data";


import { type BacktestRangePresetKey } from "@/lib/backtest-range-presets";


export type KnownInstrumentOption = { symbol: string; name: string; exchange: string; intervals: string[] };

export const ACTIVE_BACKTEST_STATUSES = ["queued", "running", "cancel_requested"] as const;

export const DEFAULT_BACKTEST_FORM_VALUES = {
  backtest_mode: "strategy",
  interval: "15m",
  strategy_kind: "grid",
  signal_key: "composite_daily_signal",
  execution_profile: "realistic",
  jobs: 1,
  commission_bps: 8,
  slippage_bps: 2,
  max_position_ratio: 0.95,
  stop_loss_pct: 0.2,
  cooldown_bars: 5,
  benchmark: "buy_hold",
  left_side_policy: "both",
  force_exit_loss_pct: 0.05,
  lookback_days: 120,
  validation_ratio: 0.25,
  range_preset: "custom",
  validation_start: undefined,
  validation_end: undefined,
};

export function normalizeSymbolValue(value: string | null | undefined): string {
  return String(value ?? "").trim().toUpperCase();
}

export function cleanSubmittedBacktestValues(values: Record<string, unknown>): Record<string, unknown> {
  return Object.fromEntries(
    Object.entries(values).filter(([, value]) => {
      if (value === undefined || value === null) return false;
      if (dayjs.isDayjs(value)) return value.isValid();
      return String(value).trim() !== "";
    }),
  );
}

export function buildFieldTip(purpose: string, usage: string): string {
  return `参数用途：${purpose} 当前策略是否使用：${usage}`;
}

export function isActiveBacktestStatus(status: string): boolean {
  return ACTIVE_BACKTEST_STATUSES.includes(status as (typeof ACTIVE_BACKTEST_STATUSES)[number]);
}

export function hasActiveBacktestJobs(jobs: BacktestJob[] | null): boolean {
  return Boolean(jobs?.some((item) => isActiveBacktestStatus(item.status)));
}

export function buildTemplateFieldValues(template: StrategyTemplate) {
  const execution = template.execution_overrides_json ?? {};
  return {
    template_id: template.id,
    strategy_kind: template.strategy_kind,
    interval: template.interval,
    execution_profile: template.execution_profile,
    range_preset: "custom" as BacktestRangePresetKey,
    validation_start: undefined,
    validation_end: undefined,
    lookback_days: template.lookback_days ?? DEFAULT_BACKTEST_FORM_VALUES.lookback_days,
    validation_ratio: template.validation_ratio ?? DEFAULT_BACKTEST_FORM_VALUES.validation_ratio,
    jobs: template.jobs ?? DEFAULT_BACKTEST_FORM_VALUES.jobs,
    commission_bps: execution.commission_bps ?? DEFAULT_BACKTEST_FORM_VALUES.commission_bps,
    slippage_bps: execution.slippage_bps ?? DEFAULT_BACKTEST_FORM_VALUES.slippage_bps,
    max_position_ratio: execution.max_position_ratio ?? DEFAULT_BACKTEST_FORM_VALUES.max_position_ratio,
    stop_loss_pct: execution.stop_loss_pct ?? DEFAULT_BACKTEST_FORM_VALUES.stop_loss_pct,
    cooldown_bars: execution.cooldown_bars ?? DEFAULT_BACKTEST_FORM_VALUES.cooldown_bars,
    benchmark: execution.benchmark ?? DEFAULT_BACKTEST_FORM_VALUES.benchmark,
    left_side_policy: execution.left_side_policy ?? DEFAULT_BACKTEST_FORM_VALUES.left_side_policy,
    force_exit_loss_pct: execution.force_exit_loss_pct ?? DEFAULT_BACKTEST_FORM_VALUES.force_exit_loss_pct,
  };
}

export function estimateParameterCombinationCount(parameterSpace: Record<string, unknown> | null | undefined): number {
  if (!parameterSpace) return 0;
  let total = 1;
  let hasDimension = false;
  for (const value of Object.values(parameterSpace)) {
    if (Array.isArray(value) && value.length > 0) {
      total *= value.length;
      hasDimension = true;
    }
  }
  return hasDimension ? total : 0;
}

export function defaultSignalEventTypes(definition: MarketDataSignalDefinition | null, mode: "entry" | "exit"): string[] {
  if (!definition) return [];
  const keywords = mode === "entry"
    ? ["buy", "golden", "rebound", "breakout"]
    : ["sell", "death", "fall", "breakdown"];
  return definition.event_types.filter((item) => keywords.some((keyword) => item.includes(keyword)));
}

// 设计稿 ui/回测实验.png 的"批次配置"区给出 P-001 ~ P-004 四行参数组合预览，
// 让用户在提交前直观看到参数寻优会探索哪些点位。当前平台用 parameter_space_json
// 描述每个维度的候选值列表（例如 step_pct: [1.0, 1.5, 2.0, 2.5, 3.0]），
// 这里把每个维度按"开头 / 三分之一 / 三分之二 / 末尾"四个分位点抽样，
// 拼成 4 行组合预览。若维度本身长度不足 4，自动按现有长度循环取值。
export type BatchPreviewParameter = {
  key: string;
  label: string;
  values: Array<string | number>;
};

export type BatchPreviewRow = {
  id: string;
  description: string;
  values: Array<{ key: string; label: string; value: string }>;
};

export function buildBatchParameterPreview(
  parameterSpace: Record<string, unknown> | null | undefined,
  rowCount: number = 4,
): { parameters: BatchPreviewParameter[]; rows: BatchPreviewRow[] } {
  if (!parameterSpace) return { parameters: [], rows: [] };
  const parameters: BatchPreviewParameter[] = [];
  for (const [key, raw] of Object.entries(parameterSpace)) {
    if (!Array.isArray(raw) || raw.length === 0) continue;
    const flat = raw.filter((item): item is string | number => typeof item === "string" || typeof item === "number");
    if (flat.length === 0) continue;
    parameters.push({ key, label: key, values: flat });
    if (parameters.length >= 4) break; // 设计稿表格主流量保留前 4 个维度
  }
  if (parameters.length === 0) return { parameters: [], rows: [] };
  const positions = Array.from({ length: rowCount }, (_, idx) =>
    rowCount <= 1 ? 0 : idx / (rowCount - 1),
  );
  const rows: BatchPreviewRow[] = positions.map((position, index) => {
    const values = parameters.map((param) => {
      const targetIndex = Math.min(
        param.values.length - 1,
        Math.max(0, Math.round(position * (param.values.length - 1))),
      );
      return { key: param.key, label: param.label, value: String(param.values[targetIndex]) };
    });
    const description = values.length > 0
      ? values.map((item) => `${item.label} ${item.value}`).slice(0, 3).join(" · ")
      : "保留默认参数";
    return {
      id: `P-${String(index + 1).padStart(3, "0")}`,
      description,
      values,
    };
  });
  return { parameters, rows };
}
