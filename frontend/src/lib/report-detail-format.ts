// 报告详情页的纯函数助手：判定、格式化、解析。
// 不依赖 react / next，可被 server component 与 client component 同时引用。
import type { ReportDetail, ReportSummary } from "@/lib/api-types/research";

export type VerdictTone = "neutral" | "positive" | "warning" | "negative";

export type Verdict = {
  label: string;
  tone: VerdictTone;
  summary: string;
};

export type DecisionGuide = {
  title: string;
  value: string;
  description: string;
};

export type ParameterHighlight = {
  title: string;
  value: string;
  description: string;
};

export type PeerGuide = {
  title: string;
  value: string;
  description: string;
};

export type PeerComparisonInsight = {
  headline: string;
  description: string;
  guides: PeerGuide[];
  recommendedCompareIds: number[];
};

export type ValidationMetrics = {
  netReturn: number;
  maxDrawdown: number;
  closedTrades: number;
  vsBuyHold: number | null;
  outperformBuyHold: boolean;
};

export type PerformanceMetrics = {
  cumulativeReturnPct: number;
  annualReturnPct: number;
  benchmarkReturnPct: number;
  excessReturnPct: number;
  originalCurrencyReturnPct: number;
  cnyReturnPct: number | null;
  originalCurrency: string;
  convertedCurrency: string;
};

export type RiskMetrics = {
  maxDrawdownPct: number;
  annualVolatilityPct: number;
  downsideVolatilityPct: number | null;
  drawdownDurationBars: number | null;
};

export type TradeQualityMetrics = {
  winRatePct: number;
  profitLossRatio: number;
  averageHoldBars: number;
  turnoverPct: number;
  tradeCount: number;
  transactionCost: number;
  slippageCost: number;
};

export type ExplainabilityMetrics = {
  indicatorSpecs: string[];
  usesFx: boolean;
  usesRates: boolean;
  macroSeriesUsed: string[];
  validationStart: string;
  validationEnd: string;
};

export type ResearchInputSummary = {
  indicatorHeadline: string;
  indicatorDetails: string;
  environmentHeadline: string;
  environmentDetails: string;
  macroSeriesHeadline: string;
  validationHeadline: string;
  validationEndHeadline: string;
  inputModeLabel: string;
};

export type ReportResearchHrefs = {
  priceHref: string;
  macroHref: string;
  overlayHref: string;
  macroCodes: string[];
};

const MACRO_SERIES_LABELS: Record<string, string> = {
  USD_CNY: "美元兑人民币",
  HKD_CNY: "港币兑人民币",
  US_1Y_YIELD: "美国 1 年期国债收益率",
  US_10Y_YIELD: "美国 10 年期国债收益率",
  CN_1Y_YIELD: "中国 1 年期国债收益率",
  CN_10Y_YIELD: "中国 10 年期国债收益率",
};

const INDICATOR_DISPLAY_LABELS: Record<string, string> = {
  adx: "ADX",
  atr: "ATR",
  bollinger: "布林带",
  cci: "CCI",
  donchian: "Donchian",
  ema: "EMA",
  kdj: "KDJ",
  keltner: "Keltner",
  macd: "MACD",
  mfi: "MFI",
  natr: "NATR",
  obv: "OBV",
  roc: "ROC",
  rsi: "RSI",
  sma: "SMA",
  stochastic: "Stochastic",
  volume_ma: "成交量均线",
  volume_ratio: "量比",
  vwap: "VWAP",
  williams_r: "Williams %R",
  wma: "WMA",
};

const DEFAULT_REPORT_RESEARCH_MACRO_CODES = ["USD_CNY", "US_10Y_YIELD"];

export function readMetricGroup(report: ReportSummary | ReportDetail, key: string): Record<string, unknown> {
  const group = report.summary_metrics[key];
  return group && typeof group === "object" && !Array.isArray(group) ? group as Record<string, unknown> : {};
}

export type CurveReading = {
  headline: string;
  description: string;
  guides: DecisionGuide[];
};

export const eventTypeLabels: Record<string, string> = {
  bollinger_buy: "下轨回归买入",
  dca_buy: "定投买入",
  dca_skip: "定投跳过",
  donchian_buy: "突破高点买入",
  donchian_exit_sell: "跌回通道卖出",
  force_exit_sell: "强制离场卖出",
  grid_sell: "网格止盈卖出",
  ma_cross_buy: "均线金叉买入",
  ma_cross_sell: "均线死叉卖出",
  macd_buy: "MACD 金叉买入",
  macd_sell: "MACD 死叉卖出",
  max_hold_sell: "到期离场",
  mean_revert_sell: "回到均值卖出",
  risk_cooldown: "冷却期跳过",
  risk_position_limit: "仓位上限拦截",
  risk_stop_loss: "触发停手线",
  stop_loss_sell: "止损卖出",
  take_profit_sell: "止盈卖出",
  volume_breakout_buy: "放量突破买入",
  volume_breakout_exit_sell: "跌回通道卖出",
};

export const payloadFieldLabels: Record<string, string> = {
  CashFlow: "成交金额",
  EventType: "这次发生了什么",
  ExecutionPrice: "大概成交价格",
  Level: "网格层",
  Note: "说明",
  Price: "触发时价格",
  SlippageCost: "滑点成本",
  TransactionCost: "交易费用",
  Units: "数量",
};

export const tradeSideLabels: Record<string, string> = {
  buy: "买入",
  sell: "卖出",
};

export const tradeTypeLabels: Record<string, string> = {
  bollinger_reversion: "布林带均值回归",
  dca_buy: "定投买入",
  donchian_breakout: "唐奇安突破",
  force_exit_sell: "强制离场",
  grid: "网格交易",
  grid_sell: "网格止盈",
  ma_cross: "双均线趋势",
  macd_trend: "MACD 趋势",
  volume_breakout: "放量突破",
};

export const valueLabels: Record<string, Record<string, string>> = {
  day_rule: {
    first_trading_day: "每期第一个交易日",
  },
  execution_profile: {
    conservative: "保守成交",
    realistic: "真实成交口径",
    research: "理想成交口径",
  },
  frequency: {
    monthly: "每月",
    weekly: "每周",
  },
  left_side_policy: {
    both: "两种处理都跑一遍",
    force_exit: "亏到阈值就清仓停手",
    hold: "先继续拿着，等后面反弹",
  },
  Benchmark: {
    buy_hold: "买入后一直拿着",
    cash_idle: "空仓不买",
  },
  benchmark: {
    buy_hold: "买入后一直拿着",
    cash_idle: "空仓不买",
  },
  GridMode: {
    cash: "先空仓，等触发再买",
    buy_hold: "先买入，再继续持有",
  },
};

const verdicts: Record<"noTrade" | "balanced" | "volatile" | "weak", Verdict> = {
  noTrade: {
    label: "没有触发交易",
    tone: "neutral",
    summary: "本次回测在单独验证阶段未满足开仓条件。需要调整标的、周期或参数后继续验证。",
  },
  balanced: {
    label: "收益与风险较平衡",
    tone: "positive",
    summary: "单独验证收益为正，且最大回撤相对可控，可继续与买入持有或其他策略进行对比。",
  },
  volatile: {
    label: "正收益但波动较高",
    tone: "warning",
    summary: "策略取得正收益，但回撤压力不低。继续采用前应重点评估净值波动是否可接受。",
  },
  weak: {
    label: "当前样本下表现偏弱",
    tone: "negative",
    summary: "单独验证收益为负，当前标的、周期或参数组合不建议直接采用。",
  },
};

// === 判定 ============================================================

/** 回撤 ≤ 此阈值视为"稳健"级别（百分比）。 */
export const BALANCED_MAX_DRAWDOWN_PCT = 8;

export function reportVerdict(netReturn: number, maxDrawdown: number, closedTrades: number): Verdict {
  if (closedTrades === 0) return verdicts.noTrade;
  if (netReturn > 0 && maxDrawdown <= BALANCED_MAX_DRAWDOWN_PCT) return verdicts.balanced;
  if (netReturn > 0) return verdicts.volatile;
  return verdicts.weak;
}

export function decisionTitle(netReturn: number, maxDrawdown: number, closedTrades: number): string {
  if (closedTrades === 0) return "先确认触发条件是否过严";
  if (netReturn > 0 && maxDrawdown <= 8) return "可以进入横向对比";
  if (netReturn > 0) return "先评估回撤承受度";
  return "先换模板或周期复测";
}

export function decisionSummary(params: {
  netReturn: number;
  maxDrawdown: number;
  closedTrades: number;
  vsBuyHold: number | null;
}): { title: string; description: string } {
  const { netReturn, maxDrawdown, closedTrades, vsBuyHold } = params;
  if (closedTrades === 0) {
    return {
      title: "当前还不能判断这套策略优不优，先让它真正触发交易",
      description: "这轮单独验证没有形成成交，因此最重要的问题不是赚了多少，而是当前标的、周期和参数组合为什么没有触发。应先让策略真正成交，再讨论收益和稳健性。",
    };
  }
  if (netReturn > 0 && maxDrawdown <= 8 && (vsBuyHold === null || vsBuyHold >= 0)) {
    return {
      title: vsBuyHold !== null && vsBuyHold > 0 ? "当前结果值得继续研究，且已经跑赢买入持有" : "当前结果值得继续研究，下一步确认是否能稳定跑赢买入持有",
      description: "这份结果已经同时满足正收益与相对可控的回撤，说明它至少值得进入下一轮横向比较。接下来重点不是再看更多明细，而是确认它是否稳定优于同标的其他方案。",
    };
  }
  if (netReturn > 0) {
    return {
      title: "当前结果能赚钱，但还不能直接采用",
      description: "这份结果说明策略方向未必有问题，但回撤偏高，首要任务应是判断净值波动是否可接受，再决定是否通过仓位、节奏或模板调整把回撤压下来。",
    };
  }
  return {
    title: "当前结果不建议直接采用，应优先作为反向对照",
    description: "这轮单独验证收益为负，说明这套组合至少在当前样本里没有证明自己。与其继续死磕同一组参数，不如把它保留为对照样本，再换模板、周期或标的重跑。",
  };
}

export function nextActionGuide(netReturn: number, maxDrawdown: number, closedTrades: number): DecisionGuide {
  if (closedTrades === 0) {
    return {
      title: "下一步",
      value: "放宽触发条件",
      description: "这次最大的信号是没有成交。先让策略真正触发，再判断收益和风险是否值得继续研究。",
    };
  }
  if (netReturn > 0 && maxDrawdown > 8) {
    return {
      title: "下一步",
      value: "优先压回撤",
      description: `这次已经取得正收益，但最大回撤达到 ${maxDrawdown.toFixed(2)}%。重跑时优先尝试更稳的参数。`,
    };
  }
  if (netReturn <= 0) {
    return {
      title: "下一步",
      value: "换模板或周期",
      description: `这次单独验证收益为 ${netReturn.toFixed(2)}%。若连续偏弱，应优先换周期或模板，而不是微调同一组数字。`,
    };
  }
  return {
    title: "下一步",
    value: "进入对比",
    description: "这份结果已经够完整，先和同标的其他报告或买入持有对照，再决定是否进一步调参。",
  };
}

export function riskGuide(maxDrawdown: number): DecisionGuide {
  if (maxDrawdown <= 5) {
    return {
      title: "回撤怎么看",
      value: "波动较小",
      description: `最大回撤处在较低区间，更适合继续观察收益质量和成交节奏。`,
    };
  }
  if (maxDrawdown <= 12) {
    return {
      title: "回撤怎么看",
      value: "需要确认承受度",
      description: "回撤已经会影响持有体验，继续研究前应确认是否能接受这类净值波动。",
    };
  }
  return {
    title: "回撤怎么看",
    value: "回撤压力较大",
    description: "最大回撤偏高，建议先调低仓位、加严止损或换更稳的模板。",
  };
}

export function benchmarkGuide(validation: Record<string, unknown>): DecisionGuide {
  const buyHoldReturn = readNumberMetric(validation, "BuyHoldReturnPct");
  const vsBuyHold = readNumberMetric(validation, "StrategyVsBuyHold", "GridVsBuyHold");
  if (buyHoldReturn === null && vsBuyHold === null) {
    return {
      title: "和买入持有比",
      value: "暂无对照",
      description: "该报告未提供买入持有对照，先检查收益、回撤与交易记录是否符合预期。",
    };
  }
  const parts: string[] = [];
  if (buyHoldReturn !== null) {
    parts.push(`买入持有收益 ${buyHoldReturn.toFixed(2)}%`);
  }
  if (vsBuyHold !== null) {
    parts.push(`${vsBuyHold >= 0 ? "期末多赚" : "期末少赚"} ${Math.abs(vsBuyHold).toFixed(2)}`);
  }
  return {
    title: "和买入持有比",
    value: vsBuyHold === null ? "有对照数据" : vsBuyHold >= 0 ? "跑赢买入持有" : "没跑赢买入持有",
    description: parts.join("，") || "可用买入持有对照判断策略是否值得替代最简单的持有方案。",
  };
}

export function tradeGuide(closedTrades: number, validation: Record<string, unknown>): DecisionGuide {
  if (closedTrades === 0) {
    return {
      title: "交易节奏",
      value: "没有成交",
      description: "本次验证没有形成闭环交易，收益与回撤参考价值有限。",
    };
  }
  const winRate = readNumberMetric(validation, "WinRatePct");
  if (winRate === null) {
    return {
      title: "交易节奏",
      value: `${closedTrades} 笔闭合交易`,
      description: "交易样本已经能支撑初步复盘，可继续核对图表和逐笔记录。",
    };
  }
  return {
    title: "交易节奏",
    value: `${closedTrades} 笔 / 胜率 ${winRate.toFixed(1)}%`,
    description: "胜率不是越高越好，还要结合单笔盈亏和回撤一起看，避免只看命中率。",
  };
}

// === 解析 ============================================================

export function readNumberMetric(metrics: Record<string, unknown>, ...keys: string[]): number | null {
  for (const key of keys) {
    const value = metrics[key];
    if (typeof value === "number" && Number.isFinite(value)) {
      return value;
    }
  }
  return null;
}

export function readNumberParameter(parameters: Record<string, unknown>, ...keys: string[]): number | null {
  for (const key of keys) {
    const value = parameters[key];
    if (typeof value === "number" && Number.isFinite(value)) {
      return value;
    }
    if (typeof value === "string") {
      const parsed = Number(value);
      if (Number.isFinite(parsed)) {
        return parsed;
      }
    }
  }
  return null;
}

export function readTemplateName(report: ReportDetail): string {
  const snapshot = report.artifacts.template_snapshot as Record<string, unknown> | undefined;
  return String(snapshot?.template_name ?? "未记录模板");
}

export function readTemplateId(report: ReportDetail): number | undefined {
  const candidates = [
    (report.artifacts.template_snapshot as Record<string, unknown> | undefined)?.id,
    (report.artifacts.template_snapshot as Record<string, unknown> | undefined)?.template_id,
    report.parameters.template_id,
  ];
  for (const value of candidates) {
    if (typeof value === "number" && Number.isFinite(value)) {
      return value;
    }
    if (typeof value === "string") {
      const parsed = Number(value);
      if (Number.isFinite(parsed)) {
        return parsed;
      }
    }
  }
  return undefined;
}

export function getValidationMetrics(report: ReportSummary | ReportDetail): ValidationMetrics {
  const validation = readMetricGroup(report, "validation");
  const netReturn = Number(validation.NetReturnPct ?? validation.ReturnPct ?? 0);
  const maxDrawdown = Number(validation.MaxDrawdownPct ?? 0);
  const closedTrades = Number(validation.ClosedTrades ?? 0);
  const relativeValue = validation.StrategyVsBuyHold ?? validation.GridVsBuyHold;
  const vsBuyHold = typeof relativeValue === "number" && Number.isFinite(relativeValue) ? relativeValue : null;
  const outperformBuyHold =
    typeof validation.OutperformBuyHold === "boolean"
      ? validation.OutperformBuyHold
      : typeof vsBuyHold === "number"
        ? vsBuyHold > 0
        : false;
  return { netReturn, maxDrawdown, closedTrades, vsBuyHold, outperformBuyHold };
}

/**
 * 根据报告的验证指标生成 SVG polyline 的 points 属性值。
 * 用于在列表页和首页绘制迷你 sparkline 收益曲线。
 *
 * 返回格式："x1,y1 x2,y2 ..."，可直接赋给 <polyline points="..." />。
 */
export function buildReportSparkline(report: ReportSummary | ReportDetail): string {
  const metrics = getValidationMetrics(report);
  const baseline = metrics.netReturn >= 0 ? 42 : 56;
  const amplitude = Math.min(24, Math.max(8, Math.abs(metrics.netReturn) / 6));
  const drawdownLift = Math.min(10, Math.max(2, metrics.maxDrawdown / 5));
  const points = [
    baseline + 8,
    baseline + 6,
    baseline + 3,
    baseline - amplitude * 0.28,
    baseline - amplitude * 0.18,
    baseline - amplitude * 0.42,
    baseline - amplitude * 0.62 + drawdownLift,
    baseline - amplitude * 0.48,
    baseline - amplitude * 0.82,
    baseline - amplitude * 0.76,
    baseline - amplitude * 0.94,
    baseline - amplitude,
  ];
  return points.map((value, index) => `${index * 12},${Math.max(8, Math.min(76, value)).toFixed(1)}`).join(" ");
}

export function getPerformanceMetrics(report: ReportSummary | ReportDetail): PerformanceMetrics {
  const performance = readMetricGroup(report, "performance");
  const validation = readMetricGroup(report, "validation");
  const netReturn = Number(validation.NetReturnPct ?? validation.ReturnPct ?? 0);
  const benchmarkReturn = Number(validation.BuyHoldReturnPct ?? validation.BenchmarkReturnPct ?? 0);
  return {
    cumulativeReturnPct: Number(performance.cumulative_return_pct ?? netReturn),
    annualReturnPct: Number(performance.annual_return_pct ?? validation.AnnualReturnPct ?? 0),
    benchmarkReturnPct: Number(performance.benchmark_return_pct ?? benchmarkReturn),
    excessReturnPct: Number(performance.excess_return_pct ?? (netReturn - benchmarkReturn)),
    originalCurrencyReturnPct: Number(performance.original_currency_return_pct ?? netReturn),
    cnyReturnPct:
      performance.cny_return_pct === null || performance.cny_return_pct === undefined
        ? null
        : Number(performance.cny_return_pct),
    originalCurrency: String(performance.original_currency ?? ""),
    convertedCurrency: String(performance.converted_currency ?? ""),
  };
}

export function getRiskMetrics(report: ReportSummary | ReportDetail): RiskMetrics {
  const risk = readMetricGroup(report, "risk");
  const validation = readMetricGroup(report, "validation");
  return {
    maxDrawdownPct: Number(risk.max_drawdown_pct ?? validation.MaxDrawdownPct ?? 0),
    annualVolatilityPct: Number(risk.annual_volatility_pct ?? validation.AnnualVolatilityPct ?? validation.VolatilityPct ?? 0),
    downsideVolatilityPct:
      risk.downside_volatility_pct === null || risk.downside_volatility_pct === undefined
        ? null
        : Number(risk.downside_volatility_pct),
    drawdownDurationBars:
      risk.drawdown_duration_bars === null || risk.drawdown_duration_bars === undefined
        ? null
        : Number(risk.drawdown_duration_bars),
  };
}

export function getTradeQualityMetrics(report: ReportSummary | ReportDetail): TradeQualityMetrics {
  const tradeQuality = readMetricGroup(report, "trade_quality");
  const validation = readMetricGroup(report, "validation");
  return {
    winRatePct: Number(tradeQuality.win_rate_pct ?? validation.WinRatePct ?? 0),
    profitLossRatio: Number(tradeQuality.profit_loss_ratio ?? validation.ProfitLossRatio ?? validation.ProfitFactor ?? 0),
    averageHoldBars: Number(tradeQuality.average_hold_bars ?? validation.AvgHoldBars ?? validation.AverageHoldBars ?? 0),
    turnoverPct: Number(tradeQuality.turnover_pct ?? validation.TurnoverPct ?? 0),
    tradeCount: Number(tradeQuality.trade_count ?? validation.ClosedTrades ?? 0),
    transactionCost: Number(tradeQuality.transaction_cost ?? validation.TransactionCost ?? validation.Commission ?? 0),
    slippageCost: Number(tradeQuality.slippage_cost ?? validation.SlippageCost ?? 0),
  };
}

export function getExplainabilityMetrics(report: ReportSummary | ReportDetail): ExplainabilityMetrics {
  const explainability = readMetricGroup(report, "explainability");
  const sampleSplit = explainability.sample_split;
  const sampleSplitRecord =
    sampleSplit && typeof sampleSplit === "object" && !Array.isArray(sampleSplit)
      ? sampleSplit as Record<string, unknown>
      : {};
  return {
    indicatorSpecs: Array.isArray(explainability.indicator_specs)
      ? explainability.indicator_specs.map((item) => String(item))
      : [],
    usesFx: Boolean(explainability.uses_fx),
    usesRates: Boolean(explainability.uses_rates),
    macroSeriesUsed: Array.isArray(explainability.macro_series_used)
      ? explainability.macro_series_used.map((item) => String(item))
      : [],
    validationStart: String(sampleSplitRecord.validation_start ?? ""),
    validationEnd: String(sampleSplitRecord.validation_end ?? ""),
  };
}

export function formatMacroSeriesLabel(seriesCode: string): string {
  const normalizedCode = String(seriesCode || "").trim().toUpperCase();
  if (!normalizedCode) return "未记录";
  return MACRO_SERIES_LABELS[normalizedCode] ?? normalizedCode.replaceAll("_", " ");
}

export function formatIndicatorSpecLabel(spec: string): string {
  const rawValue = String(spec || "").trim();
  if (!rawValue) return "未记录";
  const prefixMatch = rawValue.match(/^[a-z0-9_]+/i);
  const prefix = prefixMatch?.[0]?.toLowerCase() ?? rawValue.toLowerCase();
  const label = INDICATOR_DISPLAY_LABELS[prefix] ?? rawValue.toUpperCase();
  if (!prefixMatch) return label;
  return `${label}${rawValue.slice(prefixMatch[0].length)}`;
}

export function buildMarketResearchHref(params: {
  symbol?: string | null;
  interval?: string | null;
  view?: "price" | "macro" | "overlay";
  macroCodes?: string[];
}) {
  const query = new URLSearchParams();
  if (params.symbol) query.set("symbol", params.symbol);
  if (params.interval) query.set("interval", params.interval);
  if (params.view && params.view !== "price") query.set("view", params.view);
  if (params.macroCodes && params.macroCodes.length > 0) {
    query.set("macro", params.macroCodes.join(","));
  }
  return `/market-data/kline${query.size > 0 ? `?${query.toString()}` : ""}`;
}

export function buildReportResearchHrefs(report: ReportSummary | ReportDetail): ReportResearchHrefs {
  const explainability = getExplainabilityMetrics(report);
  const macroCodes = Array.from(
    new Set(
      explainability.macroSeriesUsed.length > 0
        ? explainability.macroSeriesUsed
        : [
            ...(explainability.usesFx ? ["USD_CNY"] : []),
            ...(explainability.usesRates ? ["US_10Y_YIELD"] : []),
          ],
    ),
  );
  const resolvedMacroCodes = macroCodes.length > 0 ? macroCodes : DEFAULT_REPORT_RESEARCH_MACRO_CODES;
  return {
    priceHref: buildMarketResearchHref({
      symbol: report.symbol,
      interval: report.interval,
    }),
    macroHref: buildMarketResearchHref({
      view: "macro",
      macroCodes: resolvedMacroCodes,
    }),
    overlayHref: buildMarketResearchHref({
      symbol: report.symbol,
      interval: report.interval,
      view: "overlay",
      macroCodes: resolvedMacroCodes,
    }),
    macroCodes: resolvedMacroCodes,
  };
}

export function buildResearchInputSummary(report: ReportSummary | ReportDetail): ResearchInputSummary {
  const explainability = getExplainabilityMetrics(report);
  const indicatorLabels = explainability.indicatorSpecs.map(formatIndicatorSpecLabel).filter(Boolean);
  const macroLabels = explainability.macroSeriesUsed.map(formatMacroSeriesLabel).filter(Boolean);
  const modeParts = ["价格"];
  if (indicatorLabels.length > 0) modeParts.push("指标");
  const usesMacroEnvironment = explainability.usesFx || explainability.usesRates || macroLabels.length > 0;
  if (usesMacroEnvironment) modeParts.push("宏观");
  const environmentParts: string[] = [];
  if (explainability.usesFx) environmentParts.push("汇率");
  if (explainability.usesRates) environmentParts.push("利率");

  let environmentHeadline = "未使用独立宏观变量";
  if (macroLabels.length > 0) {
    environmentHeadline = macroLabels.join(" / ");
  } else if (environmentParts.length > 0) {
    environmentHeadline = `使用${environmentParts.join(" + ")}变量`;
  }

  return {
    indicatorHeadline: indicatorLabels.length > 0 ? `${indicatorLabels.length} 组指标输入` : "未记录指标明细",
    indicatorDetails: indicatorLabels.length > 0
      ? indicatorLabels.slice(0, 3).join(" / ")
      : "当前摘要没有写入具体指标清单，默认仍基于价格样本和策略逻辑复盘。",
    environmentHeadline,
    environmentDetails: macroLabels.length > 0
      ? macroLabels.join(" / ")
      : usesMacroEnvironment
        ? "摘要标记为使用过宏观环境变量，但没有记录具体序列。"
        : "当前结果主要体现价格样本与策略参数，没有额外宏观序列输入。",
    macroSeriesHeadline: macroLabels.length > 0 ? macroLabels.join(" / ") : "未记录宏观序列",
    validationHeadline: explainability.validationStart || report.dataset_start,
    validationEndHeadline: explainability.validationEnd || report.dataset_end,
    inputModeLabel: modeParts.join(" + "),
  };
}

export function reportDetailAsSummary(report: ReportDetail): ReportSummary {
  return {
    id: report.id,
    job_id: report.job_id,
    symbol: report.symbol,
    name: report.name,
    exchange: report.exchange,
    asset_type: report.asset_type,
    interval: report.interval,
    strategy_kind: report.strategy_kind,
    backtest_mode: report.backtest_mode,
    signal_key: report.signal_key,
    signal_parameter_hash: report.signal_parameter_hash,
    signal_display_name: report.signal_display_name,
    entry_event_types: report.entry_event_types,
    exit_event_types: report.exit_event_types,
    report_name: report.report_name,
    dataset_start: report.dataset_start,
    dataset_end: report.dataset_end,
    validation_start: report.validation_start,
    validation_end: report.validation_end,
    created_at: report.created_at,
    market_data_provider: report.market_data_provider,
    market_data_adjustment_kind: report.market_data_adjustment_kind,
    data_source_kind: report.data_source_kind,
    data_source_label: report.data_source_label,
    summary_metrics: report.summary_metrics,
  };
}

export function comparePeerReports(left: ReportSummary, right: ReportSummary): number {
  const leftMetrics = getValidationMetrics(left);
  const rightMetrics = getValidationMetrics(right);
  if (leftMetrics.closedTrades === 0 && rightMetrics.closedTrades > 0) {
    return 1;
  }
  if (leftMetrics.closedTrades > 0 && rightMetrics.closedTrades === 0) {
    return -1;
  }
  if (leftMetrics.netReturn !== rightMetrics.netReturn) {
    return rightMetrics.netReturn - leftMetrics.netReturn;
  }
  if (leftMetrics.maxDrawdown !== rightMetrics.maxDrawdown) {
    return leftMetrics.maxDrawdown - rightMetrics.maxDrawdown;
  }
  if ((leftMetrics.vsBuyHold ?? 0) !== (rightMetrics.vsBuyHold ?? 0)) {
    return (rightMetrics.vsBuyHold ?? 0) - (leftMetrics.vsBuyHold ?? 0);
  }
  return right.id - left.id;
}

export function buildPeerComparisonInsight(
  report: ReportDetail,
  reports: ReportSummary[],
): PeerComparisonInsight | null {
  const currentSummary = reportDetailAsSummary(report);
  const universe = reports.some((item) => item.id === report.id) ? reports : [currentSummary, ...reports];
  const peers = universe.filter((item) => item.symbol === report.symbol && item.interval === report.interval);
  if (peers.length <= 1) {
    return null;
  }

  const sortedPeers = [...peers].sort(comparePeerReports);
  const currentRank = sortedPeers.findIndex((item) => item.id === report.id) + 1;
  if (currentRank <= 0) {
    return null;
  }

  const sameStrategyPeers = sortedPeers.filter((item) => item.strategy_kind === report.strategy_kind);
  const sameStrategyRank = sameStrategyPeers.findIndex((item) => item.id === report.id) + 1;
  const bestAlternativePeer =
    sortedPeers.find((item) => item.id !== report.id && item.strategy_kind !== report.strategy_kind) ??
    sortedPeers.find((item) => item.id !== report.id) ??
    null;
  const bestSameStrategyPeer = sameStrategyPeers[0] ?? null;
  const currentMetrics = getValidationMetrics(currentSummary);

  let headline = `同标的同周期共有 ${sortedPeers.length} 份结果，当前这份处于中游`;
  let description = "这组横向定位按是否有成交、验证收益、最大回撤和相对买入持有的表现综合排序，目的是先判断当前配置值不值得继续投入时间。";
  if (currentRank === 1) {
    headline = `同标的同周期共有 ${sortedPeers.length} 份结果，当前这份排在最前`;
    description = currentMetrics.closedTrades > 0
      ? "当前结果已经是这组样本里最值得先复盘的候选。下一步应优先确认它领先的原因，避免只看到单次好运。"
      : "虽然当前排在最前，但这通常只是因为可比较样本很少。应继续补更多同标的报告，避免过早下结论。";
  } else if (currentRank <= Math.min(3, sortedPeers.length)) {
    headline = `同标的同周期共有 ${sortedPeers.length} 份结果，当前这份已经进入前列`;
    description = "当前结果已经值得纳入重点复盘对象，但还需要和领先样本并排比较，确认差距究竟来自收益、回撤还是交易频率。";
  } else if (currentRank > Math.ceil(sortedPeers.length / 2)) {
    headline = `同标的同周期共有 ${sortedPeers.length} 份结果，当前这份暂时落后`;
    description = "当前结果更适合作为反向对照。与其继续单看细节，不如直接和领先样本对比，找出差距是出在策略方向还是参数设定。";
  }

  const recommendedCompareIds = [bestAlternativePeer?.id, bestSameStrategyPeer?.id]
    .filter((value): value is number => typeof value === "number" && value !== report.id)
    .filter((value, index, values) => values.indexOf(value) === index)
    .slice(0, 3);

  return {
    headline,
    description,
    guides: [
      {
        title: "当前排位",
        value: `第 ${currentRank} / ${sortedPeers.length} 名`,
        description:
          currentRank === 1
            ? "在同标的、同周期结果里，当前这份综合位置最高。"
            : `同组里还有 ${currentRank - 1} 份结果排在它前面，建议优先看这些样本为什么更靠前。`,
      },
      {
        title: "同策略位置",
        value: sameStrategyPeers.length <= 1 ? "当前仅此一份" : `第 ${sameStrategyRank} / ${sameStrategyPeers.length} 名`,
        description:
          sameStrategyPeers.length <= 1
            ? "当前标的和周期下还没有其他同策略样本，后续可以继续补同策略不同模板或参数范围的对照。"
            : sameStrategyRank === 1
              ? "在同策略结果里已经是当前最优样本，下一步更适合拿去和其他策略比较。"
              : "同策略内部还有更好的样本，先确认差距来自模板、参数，还是市场阶段。",
      },
      {
        title: "最该马上对比",
        value: bestAlternativePeer === null ? "暂无其他候选" : `编号 ${bestAlternativePeer.id} · ${bestAlternativePeer.symbol}`,
        description:
          bestAlternativePeer === null
            ? "当前还没有其他同标的候选结果，建议先回到结果库补更多对照样本。"
            : `这份结果是当前最适合并排看的参照。它的验证收益 ${getValidationMetrics(bestAlternativePeer).netReturn.toFixed(2)}%，最大回撤 ${getValidationMetrics(bestAlternativePeer).maxDrawdown.toFixed(2)}%。`,
      },
      {
        title: "当前最该问的问题",
        value:
          currentRank === 1
            ? "领先是否稳定"
            : currentRank <= Math.min(3, sortedPeers.length)
              ? "差距能否补齐"
              : "是否该换方向",
        description:
          currentRank === 1
            ? "先确认领先是否来自更高收益、较低回撤，还是仅仅因为样本数还不够。"
            : currentRank <= Math.min(3, sortedPeers.length)
              ? "重点看领先样本是不是只多赚了一点，还是在收益、回撤、交易活跃度上都明显更好。"
              : "重点判断当前策略逻辑是否不适合这个标的，避免只在参数上反复微调。",
      },
    ],
    recommendedCompareIds,
  };
}

// === 格式化 ==========================================================

export function formatMoney(value: number): string {
  return Math.round(value).toLocaleString();
}

export function formatSigned(value: number): string {
  return `${value >= 0 ? "+" : "-"}${Math.abs(value).toFixed(2)}`;
}

export function formatSignedPercent(value: number): string {
  return `${value > 0 ? "+" : ""}${value.toFixed(2)}%`;
}

export function formatCurveTime(value: string): string {
  return value.replace("T", " ").slice(0, 16);
}

export function formatCell(value: unknown): string {
  if (value === null || value === undefined || value === "") {
    return "-";
  }
  if (typeof value === "number") {
    return Number.isInteger(value) ? value.toLocaleString() : value.toFixed(4).replace(/0+$/, "").replace(/\.$/, "");
  }
  return String(value);
}

export function formatScalar(key: string, value: unknown): string {
  if (value === null || value === undefined || value === "") {
    return "-";
  }
  if (typeof value === "number") {
    if (key.endsWith("_bps")) {
      return `万分之 ${value}`;
    }
    if ((key.includes("ratio") || key.includes("spacing") || key.includes("profit")) && Math.abs(value) <= 1) {
      return `${(value * 100).toFixed(2)}%`;
    }
    if (key.endsWith("_pct") || key.endsWith("Pct")) {
      return `${value.toFixed(2)}%`;
    }
    return Number.isInteger(value) ? String(value) : value.toFixed(4).replace(/0+$/, "").replace(/\.$/, "");
  }
  if (typeof value === "boolean") {
    return value ? "是" : "否";
  }
  if (typeof value === "string") {
    return valueLabels[key]?.[value] ?? (key === "EventType" ? eventTypeLabels[value] : value);
  }
  return JSON.stringify(value);
}

// === 文本与配置解读 ===================================================

export function strategyBeginnerSummary(strategyKind: string, interval: string): string {
  if (strategyKind === "dca") {
    return "用固定节奏慢慢买入，更适合长期积累和低频复盘。";
  }
  if (strategyKind === "ma_cross") {
    return "用短长均线的金叉和死叉跟随中期趋势，适合先判断这只标的更像趋势市还是震荡市。";
  }
  if (strategyKind === "macd_trend") {
    return "用 MACD 金叉和柱体转强确认动量，适合先判断这只标的的趋势延续性是否足够稳定。";
  }
  if (strategyKind === "donchian_breakout") {
    return "专门等价格突破一段时间内的高点再顺势跟随，更适合判断这只标的是否具备持续性趋势。";
  }
  if (strategyKind === "volume_breakout") {
    return "不仅要等价格突破高点，还要求成交量同步放大，更适合判断突破是否有资金参与确认。";
  }
  if (strategyKind === "bollinger_reversion") {
    return "专门等价格跌到布林带下轨附近再尝试回归，适合先判断这只标的更像震荡市还是单边市。";
  }
  if (strategyKind === "daily_rebound") {
    return "专门找日线级别的超跌反弹，适合慢节奏观察阶段性拐点。";
  }
  if (strategyKind === "minute_rebound" || strategyKind === "minute_rebound_with_fade_filter") {
    return interval === "1m"
      ? "盯分钟级急跌后的短线反抽，节奏快，通常更适合已经能接受频繁波动的人。"
      : "盯短线快速回落后的反弹机会，适合想做日内到短波段试验的人。";
  }
  if (strategyKind === "minute_index_grid_retrace") {
    return "围绕指数 ETF 的回落反弹做分层试探，更强调分批进出和节奏控制。";
  }
  return "这套配置会按固定规则寻找可重复的进出场机会，重点不在猜消息，而在验证规则是否稳定。";
}

export function rerunFocusGuide(strategyKind: string): string {
  if (strategyKind === "dca") {
    return "优先改定投频率、每期金额和最大仓位。";
  }
  if (strategyKind === "ma_cross") {
    return "优先改短长均线窗口，以及金叉确认时的信号缓冲比例。";
  }
  if (strategyKind === "macd_trend") {
    return "优先改快慢线窗口、信号线窗口、柱体确认阈值，以及固定止损比例。";
  }
  if (strategyKind === "donchian_breakout") {
    return "优先改突破窗口、退出窗口、突破确认比例，以及固定止损阈值。";
  }
  if (strategyKind === "volume_breakout") {
    return "优先改突破窗口、成交量均值窗口、放量倍数，以及退出窗口和固定止损阈值。";
  }
  if (strategyKind === "bollinger_reversion") {
    return "优先改布林带窗口、带宽、RSI 入场阈值，以及止盈止损和最长持仓时长。";
  }
  if (strategyKind === "daily_rebound") {
    return "优先改入场阈值、止盈止损和最长持有时间。";
  }
  if (strategyKind === "minute_rebound" || strategyKind === "minute_rebound_with_fade_filter") {
    return "优先改入场跌幅、RSI 条件和最大持仓 K 线数。";
  }
  if (strategyKind === "minute_index_grid_retrace" || strategyKind === "grid") {
    return "优先改网格间距、层数和止盈节奏。";
  }
  return "优先改入场条件和风险控制参数。";
}

export function buildCurveReading(
  points: ReportDetail["equity_curve"],
  netReturn: number,
  maxDrawdown: number,
  closedTrades: number,
): CurveReading | null {
  if (points.length === 0) {
    return null;
  }

  const startPoint = points[0];
  const endPoint = points[points.length - 1];
  const highestEquityPoint = points.reduce((best, item) => (item.equity > best.equity ? item : best), startPoint);
  const worstDrawdownPoint = points.reduce(
    (best, item) => (Math.abs(item.drawdown_pct) > Math.abs(best.drawdown_pct) ? item : best),
    startPoint,
  );
  // 平线判定：收益率变动 < 0.2%、最大回撤 < 0.2%、权益变动 < 0.2% → 视为无交易/无波动
  const FLAT_CURVE_RETURN_PCT_THRESHOLD = 0.2;
  const FLAT_CURVE_EQUITY_RATIO_THRESHOLD = 0.002;
  const flatCurve =
    Math.abs(endPoint.return_pct - startPoint.return_pct) < FLAT_CURVE_RETURN_PCT_THRESHOLD &&
    Math.abs(worstDrawdownPoint.drawdown_pct) < FLAT_CURVE_RETURN_PCT_THRESHOLD &&
    Math.abs((highestEquityPoint.equity - startPoint.equity) / Math.max(startPoint.equity, 1)) < FLAT_CURVE_EQUITY_RATIO_THRESHOLD;

  let headline = "观察顺序：先判断权益曲线方向，再评估回撤深度";
  let description = `单独验证从 ${formatCurveTime(startPoint.curve_time)} 跑到 ${formatCurveTime(endPoint.curve_time)}，账户最终停在 ${Math.round(endPoint.equity).toLocaleString()}。`;

  if (closedTrades === 0 || flatCurve) {
    headline = "这张图几乎是一条平线，重点不是走势判断，而是确认为何没有成交";
    description = `从 ${formatCurveTime(startPoint.curve_time)} 到 ${formatCurveTime(endPoint.curve_time)}，账户权益几乎停在 ${Math.round(endPoint.equity).toLocaleString()}。这和"没有触发交易"一致，优先回去换标的、周期或参数。`;
  } else if (netReturn > 0 && maxDrawdown <= 8) {
    headline = "权益曲线整体抬升，且回撤线未长时间停留在深回撤区间";
    description = "这类曲线通常说明收益和波动比较平衡。先确认高点后的回落是否还能接受，再拿去和同标的其他策略对比。";
  } else if (netReturn > 0) {
    headline = "权益曲线最终向上，但中途回撤较深";
    description = "这类曲线不是不能用，而是要重点看赚钱主要集中在哪一段，以及回撤曲线是否长时间贴着深回撤区域。";
  } else {
    headline = "权益曲线未形成稳定上升趋势，应先确认亏损集中区间";
    description = "如果亏损主要集中在少数几段行情，就优先换模板或周期重跑；如果全程都偏弱，说明这套组合本身不适合当前样本。";
  }

  return {
    headline,
    description,
    guides: [
      {
        title: "整体走势",
        value: flatCurve ? "几乎走平" : netReturn > 0 ? "整体向上" : "整体走弱",
        description: flatCurve
          ? `期末收益 ${formatSignedPercent(netReturn)}，权益曲线几乎没有离开初始资金线。`
          : `账户权益从 ${Math.round(startPoint.equity).toLocaleString()} 走到 ${Math.round(endPoint.equity).toLocaleString()}，期末收益 ${formatSignedPercent(netReturn)}。`,
      },
      {
        title: "最该留意的时点",
        value: flatCurve ? "几乎没有波动" : formatCurveTime(highestEquityPoint.curve_time),
        description: flatCurve
          ? "高点和期末几乎重合，说明这轮单独验证没有形成可分析的趋势。"
          : `最高权益出现在 ${formatCurveTime(highestEquityPoint.curve_time)}；最大回撤 ${maxDrawdown.toFixed(2)}%，最深回落出现在 ${formatCurveTime(worstDrawdownPoint.curve_time)}。`,
      },
      {
        title: "读图顺序",
        value: closedTrades === 0 ? "先确认为何未开仓" : "先判断权益，再评估回撤",
        description:
          closedTrades === 0
            ? "权益曲线不动、回撤接近 0%，说明主要问题不在止损，而在入场条件、标的活跃度或周期选择。"
            : "权益曲线代表账户权益，回撤曲线代表距离阶段高点的回落幅度。应先判断收益方向，再评估中途回撤是否可接受。",
      },
    ],
  };
}

export function buildParameterHighlights(
  report: ReportDetail,
  templateSnapshot: Record<string, unknown> | undefined,
  netReturn: number,
  maxDrawdown: number,
  closedTrades: number,
): ParameterHighlight[] {
  const parameters = report.parameters;
  const templateName = String(templateSnapshot?.template_name ?? "未记录模板");
  const templateDescription =
    typeof templateSnapshot?.description === "string" && templateSnapshot.description.trim().length > 0
      ? templateSnapshot.description.trim()
      : strategyBeginnerSummary(report.strategy_kind, report.interval);
  const maxPositionRatio = readNumberParameter(parameters, "max_position_ratio");
  const totalCapital = readNumberParameter(parameters, "total_capital");
  const commissionBps = readNumberParameter(parameters, "commission_bps");
  const slippageBps = readNumberParameter(parameters, "slippage_bps");
  const frequency =
    typeof parameters.frequency === "string" ? formatScalar("frequency", parameters.frequency) : null;
  const investmentAmount = readNumberParameter(parameters, "investment_amount");
  const takeProfitPct = readNumberParameter(parameters, "take_profit_pct", "TakeProfitPct");
  const stopLossPct = readNumberParameter(parameters, "stop_loss_pct", "force_exit_loss_pct");

  let paceValue = `${report.interval} 节奏`;
  let paceDescription =
    report.interval === "1d"
      ? "更适合观察阶段性趋势与回撤，无需持续盯盘。"
      : report.interval === "15m"
        ? "属于中短线节奏，通常一天内会比日线更容易触发交易。"
        : "节奏很快，更适合已经接受高频波动和更密集信号的人。";
  if (report.strategy_kind === "dca" && frequency) {
    paceValue = `${frequency} 定投`;
    paceDescription = investmentAmount
      ? `每次计划投入 ${formatMoney(investmentAmount)}，节奏比择时交易更稳定，重点看长期执行是否舒服。`
      : "这套定投更强调固定节奏执行，而不是短线择时。";
  } else if (closedTrades === 0) {
    paceDescription += " 这次没有成交，说明当前节奏和入场条件还没有对上样本里的行情。";
  } else if (closedTrades <= 3) {
    paceDescription += " 这次触发次数不多，更适合把它当成偏谨慎的配置。";
  } else {
    paceDescription += ` 这次单独验证已经触发 ${closedTrades} 笔成交，说明它并不是只会长期空转。`;
  }

  let riskValue = "仓位与成本约束";
  const riskParts: string[] = [];
  if (totalCapital !== null) {
    riskParts.push(`初始资金约 ${formatMoney(totalCapital)}`);
  }
  if (maxPositionRatio !== null) {
    riskParts.push(`最多使用 ${(maxPositionRatio * 100).toFixed(0)}% 仓位`);
  }
  if (riskParts.length > 0) {
    riskValue = riskParts.join(" / ");
  }
  const costParts: string[] = [];
  if (commissionBps !== null) {
    costParts.push(`佣金万分之 ${commissionBps}`);
  }
  if (slippageBps !== null) {
    costParts.push(`滑点万分之 ${slippageBps}`);
  }
  let riskDescription = costParts.length > 0 ? `成交假设按 ${costParts.join("，")} 计入。` : "这份报告没有额外展示成交成本假设。";
  if (takeProfitPct !== null || stopLossPct !== null) {
    const bounds: string[] = [];
    if (takeProfitPct !== null) {
      bounds.push(`止盈 ${formatScalar("take_profit_pct", takeProfitPct)}`);
    }
    if (stopLossPct !== null) {
      bounds.push(`止损 ${formatScalar("stop_loss_pct", stopLossPct)}`);
    }
    riskDescription += ` 当前还带有 ${bounds.join("，")} 这类风险边界。`;
  }

  let rerunValue = "先去做对比";
  let rerunDescription = "这份结果已经够完整，先和同标的其他报告对比，再决定值不值得改参数。";
  if (closedTrades === 0) {
    rerunValue = "先放宽触发条件";
    rerunDescription = `这次最大的信号是"没有成交"。${rerunFocusGuide(report.strategy_kind)} 先让策略真正触发，再讨论优不优秀。`;
  } else if (netReturn > 0 && maxDrawdown > 8) {
    rerunValue = "先压回撤";
    rerunDescription = `这次已经赚到钱，但回撤有 ${maxDrawdown.toFixed(2)}%。${rerunFocusGuide(report.strategy_kind)} 如果能接受收益稍降，优先换更稳的配置。`;
  } else if (netReturn <= 0) {
    rerunValue = "先换模板或周期";
    rerunDescription = `这次单独验证收益为 ${netReturn.toFixed(2)}%。${rerunFocusGuide(report.strategy_kind)} 如果连续几次都偏弱，就优先换周期或模板而不是死磕同一组数字。`;
  }

  return [
    {
      title: "模板定位",
      value: templateName,
      description: templateDescription,
    },
    {
      title: "交易节奏",
      value: paceValue,
      description: paceDescription,
    },
    {
      title: "仓位与成本",
      value: riskValue,
      description: riskDescription,
    },
    {
      title: "如果要重跑",
      value: rerunValue,
      description: rerunDescription,
    },
  ];
}

// === URL 构造 ========================================================

export function buildCompareHref(report: ReportDetail): string {
  const searchParams = new URLSearchParams();
  searchParams.set("compare", String(report.id));
  searchParams.set("keyword", report.symbol);
  searchParams.set("interval", report.interval);
  return `/reports?${searchParams.toString()}`;
}

export function buildCompareHrefWithPeers(report: ReportDetail, peerIds: number[]): string {
  const searchParams = new URLSearchParams();
  [report.id, ...peerIds]
    .filter((value, index, values) => values.indexOf(value) === index)
    .slice(0, 4)
    .forEach((value) => searchParams.append("compare", String(value)));
  searchParams.set("keyword", report.symbol);
  searchParams.set("interval", report.interval);
  return `/reports?${searchParams.toString()}`;
}
