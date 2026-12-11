import type { DcaRiskMetrics } from "./api-types/dca";

export type PortfolioRebalanceMode = "none" | "quarterly" | "semiannual" | "annual" | "drift";

export type PortfolioAllocation = {
  symbol: string;
  weight: number;
};

export type PortfolioBacktestRequest = {
  allocations: PortfolioAllocation[];
  start_date: string;
  end_date: string;
  base_amount: number;
  frequency: "weekly" | "monthly";
  weekdays: number[];
  month_day: number;
  rebalance_mode: PortfolioRebalanceMode;
  rebalance_drift_pct: number;
  reinvest_dividends: boolean;
  fee_rate_bps: number;
  slippage_bps: number;
  risk_free_rate_pct: number;
};

export type PortfolioAssetBreakdown = {
  symbol: string;
  name: string;
  currency: string;
  target_weight_pct: number;
  final_weight_pct: number;
  invested_amount: number;
  final_value: number;
  standalone_return_pct: number | null;
  standalone_max_drawdown_pct: number;
  annualized_volatility_pct: number | null;
};

export type PortfolioRebalanceEvent = {
  date: string;
  turnover: number;
  fee: number;
  max_drift_pct_before: number;
  weights_before: Record<string, number>;
  weights_after: Record<string, number>;
};

export type PortfolioEquityPoint = {
  date: string;
  invested_amount: number;
  total_assets: number;
  profit: number;
  return_pct: number | null;
  drawdown_pct: number | null;
  unit_nav: number | null;
  weights: Record<string, number>;
};

export type PortfolioBacktestResponse = {
  data_start_date: string;
  valuation_date: string;
  trading_days: number;
  buy_count: number;
  rebalance_count: number;
  invested_amount: number;
  final_value: number;
  profit: number;
  return_pct: number | null;
  xirr_pct: number | null;
  xirr_reason: string | null;
  fees: number;
  dividend_income: number;
  max_drawdown_pct: number;
  risk_metrics: DcaRiskMetrics | null;
  diversification: {
    weighted_avg_volatility_pct: number | null;
    portfolio_volatility_pct: number | null;
    volatility_reduction_pct: number | null;
    diversification_ratio: number | null;
  };
  correlation: {
    symbols: string[];
    matrix: Array<Array<number | null>>;
  };
  assets: PortfolioAssetBreakdown[];
  rebalance_events: PortfolioRebalanceEvent[];
  equity_curve: PortfolioEquityPoint[];
};

export const PORTFOLIO_PRESETS: Array<{ label: string; allocations: PortfolioAllocation[] }> = [
  {
    label: "股债平衡（60/40）",
    allocations: [
      { symbol: "510300.SS", weight: 60 },
      { symbol: "511090.SS", weight: 40 },
    ],
  },
  {
    label: "中美宽基 + 国债（40/40/20）",
    allocations: [
      { symbol: "510300.SS", weight: 40 },
      { symbol: "QQQ", weight: 40 },
      { symbol: "511090.SS", weight: 20 },
    ],
  },
  {
    label: "红利低波 + 标普500（50/50）",
    allocations: [
      { symbol: "512890.SS", weight: 50 },
      { symbol: "SPY", weight: 50 },
    ],
  },
];

export const REBALANCE_MODE_LABELS: Record<PortfolioRebalanceMode, string> = {
  none: "不再平衡（仅按权重定投）",
  quarterly: "每季度再平衡",
  semiannual: "每半年再平衡",
  annual: "每年再平衡",
  drift: "权重偏离度触发再平衡",
};

export function buildPortfolioEquityChart(data: PortfolioBacktestResponse) {
  return {
    tooltip: { trigger: "axis" },
    legend: { top: 0, data: ["组合总资产", "累计投入本金"] },
    grid: { left: 64, right: 20, top: 38, bottom: 52 },
    xAxis: { type: "category", data: data.equity_curve.map((p) => p.date) },
    yAxis: { type: "value" },
    dataZoom: [{ type: "inside" }, { type: "slider", height: 18, bottom: 0 }],
    series: [
      {
        name: "组合总资产",
        type: "line",
        showSymbol: false,
        lineStyle: { width: 2, color: "var(--series-blue)" },
        itemStyle: { color: "var(--series-blue)" },
        data: data.equity_curve.map((p) => p.total_assets),
      },
      {
        name: "累计投入本金",
        type: "line",
        showSymbol: false,
        lineStyle: { width: 1.5, type: "dashed", color: "var(--ink-3)" },
        itemStyle: { color: "var(--ink-3)" },
        data: data.equity_curve.map((p) => p.invested_amount),
      },
    ],
  };
}

export function buildPortfolioMarkdown(data: PortfolioBacktestResponse, rebalanceMode: PortfolioRebalanceMode): string {
  const fmt = (v: number | null | undefined, digits = 2) => (v == null || !Number.isFinite(v) ? "—" : v.toFixed(digits));
  const pct = (v: number | null | undefined) => (v == null || !Number.isFinite(v) ? "—" : `${v.toFixed(2)}%`);
  const lines = [
    "# 多标的组合定投回测报告",
    "",
    `- **重叠历史区间**：${data.data_start_date} ～ ${data.valuation_date}（${data.trading_days} 个交易日）`,
    `- **再平衡策略**：${REBALANCE_MODE_LABELS[rebalanceMode]}（实际触发 ${data.rebalance_count} 次）`,
    `- **累计投入 / 期末资产 / 总盈亏**：${fmt(data.invested_amount)} / ${fmt(data.final_value)} / ${fmt(data.profit)}（${pct(data.return_pct)}）`,
    `- **XIRR / 最大回撤 / 夏普比率**：${pct(data.xirr_pct)} / ${pct(data.max_drawdown_pct)} / ${fmt(data.risk_metrics?.sharpe_ratio)}`,
    `- **组合分散化效果**：单资产加权波动 ${pct(data.diversification.weighted_avg_volatility_pct)} → 组合波动 ${pct(data.diversification.portfolio_volatility_pct)}（降低 ${pct(data.diversification.volatility_reduction_pct)}，分散化比率 ${fmt(data.diversification.diversification_ratio)}）`,
    "",
    "## 组合持仓归因",
    "",
    "| 代码 | 名称 | 目标权重 | 期末权重 | 累计分配 | 期末市值 | 单独定投收益率 | 单资产年化波动率 |",
    "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |",
  ];
  for (const a of data.assets) {
    lines.push(`| ${a.symbol} | ${a.name} | ${pct(a.target_weight_pct)} | ${pct(a.final_weight_pct)} | ${fmt(a.invested_amount)} | ${fmt(a.final_value)} | ${pct(a.standalone_return_pct)} | ${pct(a.annualized_volatility_pct)} |`);
  }
  return lines.join("\n");
}
