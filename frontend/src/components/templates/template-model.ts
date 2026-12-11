
import type { TemplateReportContext, StrategyTemplate } from "@/lib/api-types/research";
import { buildDefaultParameterSpace, decodeNumericArray, encodeParameterSpace, parameterFieldSpecsByStrategy, strategyLabel } from "@/lib/strategy-template-config";


import { INTERVAL_RANK } from "@/lib/interval-rank";

export type TemplateFormValues = {
  template_key?: string;
  template_name?: string;
  strategy_kind?: string;
  interval?: string;
  execution_profile?: string;
  validation_start?: string;
  validation_end?: string;
  lookback_days?: number;
  validation_ratio?: number;
  jobs?: number;
  description?: string;
  is_active?: boolean;
  is_default?: boolean;
  parameter_space_values?: Record<string, string>;
  parameter_space_json_text?: string;
  execution_overrides_json_text?: string;
};

export type ParameterRow = {
  key: string;
  label: string;
  defaultValue: string;
  minValue: string;
  maxValue: string;
  stepValue: string;
  kindLabel: string;
  description: string;
};

export const executionProfiles = [
  { label: "真实成交口径", value: "realistic" },
  { label: "理想成交口径", value: "research" },
];

export const PARAMETER_DESCRIPTIONS: Record<string, string> = {
  spacings: "相邻批次之间的价格间隔，控制挂单分散程度。",
  grid_counts: "分批建仓的总层数，影响策略持仓节奏。",
  take_profits: "每一批次的默认止盈或回补目标。",
  investment_amount: "每期默认投入金额，用于定投节奏管理。",
  frequency: "定投触发频率。",
  day_rule: "定投触发日规则。",
  max_position_ratio: "控制单标的最大资金占比。",
  short_window: "短周期信号的观察窗口。",
  long_window: "长周期基准窗口。",
  signal_buffer_pct: "减少假突破的缓冲比例。",
  fast_window: "MACD 快线窗口。",
  slow_window: "MACD 慢线窗口。",
  signal_window: "MACD 信号线窗口。",
  histogram_confirm_pct: "柱体确认阈值，用于避免弱势追单。",
  stop_loss_pct: "整体止损比例。",
  breakout_window: "突破识别窗口。",
  exit_window: "退出或确认回撤窗口。",
  confirm_buffer_pct: "突破确认比例。",
  volume_window: "量能均值窗口。",
  volume_multiplier: "量能放大倍数阈值。",
  ma_window: "均线或布林带计算窗口。",
  band_width: "布林带宽度。",
  rsi_entry: "RSI 入场阈值。",
  max_hold_bars: "最大持仓 K 线数。",
  lookback_bars: "回看最近行情的 K 线数量。",
  drop_entry_pct: "急跌入场阈值。",
  stop_loss_atr: "基于 ATR 的止损强度。",
  deviation_entry_pct: "价格偏离均线后的入场阈值。",
  fade_filter_upper_shadow_pct: "上影线过滤阈值。",
  fade_filter_block_bars: "过滤后的屏蔽 bar 数。",
};

export function stringifyJsonObject(value: Record<string, unknown> | null | undefined): string {
  return JSON.stringify(value ?? {}, null, 2);
}

export function parseJsonObjectText(raw: string | undefined, label: string): Record<string, unknown> {
  const trimmed = (raw ?? "").trim();
  if (!trimmed) return {};
  let parsed: unknown;
  try {
    parsed = JSON.parse(trimmed);
  } catch (error) {
    throw new Error(`${label} 不是合法 JSON：${error instanceof Error ? error.message : "解析失败"}`);
  }
  if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
    throw new Error(`${label} 必须是 JSON 对象。`);
  }
  return parsed as Record<string, unknown>;
}

export function buildParameterFieldValues(strategyKind: string, parameterSpace: Record<string, unknown>): Record<string, string> {
  const encoded = encodeParameterSpace(parameterSpace);
  const specs = parameterFieldSpecsByStrategy[strategyKind] ?? [];
  return Object.fromEntries(
    specs.map((spec) => {
      const rawValue = parameterSpace[spec.key];
      const fallback = Array.isArray(rawValue) ? rawValue.join(",") : rawValue == null ? "" : String(rawValue);
      return [spec.key, encoded[spec.key] || fallback];
    }),
  );
}

export function buildParameterSpaceFromForm(values: TemplateFormValues, strategyKind: string, interval: string): Record<string, unknown> {
  const specs = parameterFieldSpecsByStrategy[strategyKind] ?? [];
  const fallback = buildDefaultParameterSpace(strategyKind, interval);
  const jsonSpace = parseJsonObjectText(values.parameter_space_json_text, "参数空间 JSON");
  const parameterSpace: Record<string, unknown> = Object.keys(jsonSpace).length > 0 ? { ...jsonSpace } : { ...fallback };

  for (const spec of specs) {
    const raw = values.parameter_space_values?.[spec.key] ?? "";
    if (!raw.trim()) {
      delete parameterSpace[spec.key];
      continue;
    }
    parameterSpace[spec.key] = decodeNumericArray(raw, spec.kind);
  }
  return parameterSpace;
}

export function validateJsonObjectText(label: string, value: string | undefined): Promise<void> {
  try {
    parseJsonObjectText(value, label);
    return Promise.resolve();
  } catch (error) {
    return Promise.reject(error instanceof Error ? error : new Error(`${label} 不是合法 JSON。`));
  }
}

export function executionProfileLabel(profile: string): string {
  return executionProfiles.find((item) => item.value === profile)?.label ?? profile;
}

export function compareTemplateSort(left: StrategyTemplate, right: StrategyTemplate): number {
  if (left.is_default !== right.is_default) return left.is_default ? -1 : 1;
  if (left.is_active !== right.is_active) return left.is_active ? -1 : 1;
  const leftRank = INTERVAL_RANK[left.interval] ?? 99;
  const rightRank = INTERVAL_RANK[right.interval] ?? 99;
  if (leftRank !== rightRank) return leftRank - rightRank;
  return left.template_name.localeCompare(right.template_name);
}

export function normalizeSearch(value: string): string {
  return value.trim().toLowerCase();
}

export function inferParameterLabel(key: string): string {
  const spec = Object.values(parameterFieldSpecsByStrategy)
    .flat()
    .find((item) => item.key === key);
  return spec?.label ?? key;
}

export function inferParameterKindLabel(value: unknown): string {
  if (typeof value === "string") return "文本";
  if (Number.isInteger(value)) return "整数";
  if (typeof value === "number") return "小数";
  return "混合";
}

export function formatParameterValue(value: unknown): string {
  if (typeof value === "number") {
    return Number.isInteger(value) ? `${value}` : value.toFixed(2);
  }
  return String(value ?? "—");
}

export function formatNumericStep(values: number[]): string {
  if (values.length < 2) return "—";
  const step = Math.abs(values[1] - values[0]);
  return Number.isInteger(step) ? `${step}` : step.toFixed(2);
}

export function buildParameterRows(template: StrategyTemplate | null): ParameterRow[] {
  if (!template) return [];
  const parameterSpace = template.parameter_space_json ?? {};
  return Object.entries(parameterSpace).map(([key, rawValue]) => {
    const values = Array.isArray(rawValue) ? rawValue : [rawValue];
    const numericValues = values.filter((item): item is number => typeof item === "number").sort((left, right) => left - right);
    const defaultValue = values[0];
    return {
      key,
      label: inferParameterLabel(key),
      defaultValue: formatParameterValue(defaultValue),
      minValue: numericValues.length > 0 ? formatParameterValue(numericValues[0]) : "—",
      maxValue: numericValues.length > 0 ? formatParameterValue(numericValues[numericValues.length - 1]) : "—",
      stepValue: numericValues.length > 1 ? formatNumericStep(numericValues) : values.length > 1 ? "枚举" : "—",
      kindLabel: inferParameterKindLabel(defaultValue),
      description: PARAMETER_DESCRIPTIONS[key] ?? "当前模板中未提供更多说明。",
    };
  });
}

export function buildDefaultPreviewSentence(template: StrategyTemplate | null, parameterRows: ParameterRow[]): string {
  if (!template || parameterRows.length === 0) return "当前模板尚未定义显式参数组合。";
  const selectedRows = parameterRows.slice(0, 4).map((row) => `${row.label} ${row.defaultValue}`);
  return `${strategyLabel(template.strategy_kind)}模板默认使用 ${selectedRows.join("，")}。`;
}

export function inferLibraryFilterMatch(template: StrategyTemplate, showOnlyCustom: boolean): boolean {
  // 仅支持 "全部 / 我创建的" 二态；更细的"已启用 / 默认 / 高频使用"
  // 维度原本通过顶部状态条 cell 触发，发现该模式让中部看起来像核心
  // 菜单、与详情面板无任何关联，语义错位。本任务把 stat 收回 hero meta，
  // 过滤仅保留"我创建的"这一最有用的维度。
  if (!showOnlyCustom) return true;
  return !template.is_default;
}

export function buildTemplateTags(template: StrategyTemplate): Array<{ label: string; tone: string }> {
  // 中卡 / 详情卡统一从这里取 tag：策略与周期都是中性信息，"默认模板"才
  // 是状态（保留 warning）。"已发布"原本会与顶部 Switch 重复，移除。
  const tags: Array<{ label: string; tone: string }> = [
    { label: strategyLabel(template.strategy_kind), tone: "" },
    { label: template.interval, tone: "" },
  ];
  if (template.is_default) tags.push({ label: "默认模板", tone: "tone-warning" });
  return tags;
}

// 推断模板卡的状态 chip：仅默认模板展示 chip（brand-tone，与主卡的
// brand-soft 背景 + brand 左 border 同一色系，视觉信号收敛成一处）。
// 启用 / 停用状态由顶部 Switch 与左侧主备卡层级承担，不再堆 chip。
export function inferTemplateStatus(template: StrategyTemplate): { tone: "tone-brand"; label: string } | null {
  if (template.is_default) return { tone: "tone-brand", label: "默认" };
  return null;
}

// 按 (strategy_kind × interval) 把模板分组。组内沿用 compareTemplateSort
// （默认在前、active 在前、同周期按名字）。同组里的模板共享研究上下
// 文与默认候选，研究员先在组内做主备切换、再跨组比较其它策略。
export function groupTemplatesByStrategyInterval(
  templates: StrategyTemplate[],
): Array<{ key: string; label: string; templates: StrategyTemplate[] }> {
  const groups = new Map<string, StrategyTemplate[]>();
  for (const template of templates) {
    const key = `${template.strategy_kind}::${template.interval}`;
    const existing = groups.get(key);
    if (existing) {
      existing.push(template);
    } else {
      groups.set(key, [template]);
    }
  }
  return Array.from(groups.entries())
    .map(([key, items]) => {
      const [strategyKind, interval] = key.split("::");
      return {
        key,
        label: `${strategyLabel(strategyKind)} · ${interval}`,
        templates: [...items].sort(compareTemplateSort),
      };
    })
    .sort((left, right) => left.label.localeCompare(right.label, "zh-CN"));
}

// 把参数空间里的数值数组压缩成单格展示：
// - 数值数组 → [min..max, step N] 或 [v1, v2, v3] 枚举形式
// - 非数值（文本/单值）直接 stringify
export function summarizeParameterSearchRange(values: ReadonlyArray<unknown>, stepValue: string, kindLabel: string): string {
  if (values.length === 0) return "—";
  if (kindLabel === "文本") return values.map((item) => String(item)).join(", ");
  const numeric: number[] = values.filter((item): item is number => typeof item === "number");
  if (numeric.length === values.length && numeric.length >= 2) {
    const sorted = [...numeric].sort((left, right) => left - right);
    if (stepValue !== "—" && stepValue !== "枚举") {
      return `[${formatParameterValue(sorted[0])}..${formatParameterValue(sorted[sorted.length - 1])} step ${stepValue}]`;
    }
    return `[${sorted.map((item) => formatParameterValue(item)).join(", ")}]`;
  }
  return values.map((item) => formatParameterValue(item)).join(", ");
}

export function buildRiskRows(template: StrategyTemplate | null): Array<{ key: string; label: string; value: string }> {
  if (!template) return [];
  const executionOverrides = template.execution_overrides_json ?? {};
  return Object.entries(executionOverrides).map(([key, value]) => ({
    key,
    label: key,
    value: formatParameterValue(value),
  }));
}

export function buildSuitableSymbols(reports: TemplateReportContext[], template: StrategyTemplate | null): string[] {
  if (!template) return [];
  return Array.from(
    new Set(
      reports
        .filter((item) => item.strategy_kind === template.strategy_kind && item.interval === template.interval)
        .map((item) => item.symbol),
    ),
  ).slice(0, 6);
}
