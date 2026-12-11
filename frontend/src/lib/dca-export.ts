import type { DcaComparisonResponse, DcaTransaction, StrategyKey } from "./api-types/dca";
import type { PoolJob, PoolMode, PoolRow, PoolStrategy } from "./dca-pools";
import { ROLLING_STRATEGIES, rollingDuration, type RollingResult, type RollingStrategy } from "./dca-rolling";
import { formatScheduleSummary } from "./dca-schedule";
import { poolMetricText, poolMetricKeys, POOL_METRICS } from "./dca-pool-metrics";

function csvCell(value: unknown): string {
  const text = value == null ? "" : String(value);
  return /[",\n\r]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
}

function fmtNum(v: number | null | undefined, digits = 2): string {
  return v == null || !Number.isFinite(v) ? "—" : v.toFixed(digits);
}

function fmtPct(v: number | null | undefined): string {
  return v == null || !Number.isFinite(v) ? "—" : `${v.toFixed(2)}%`;
}

export function buildHistoryDcaMarkdown(data: DcaComparisonResponse, strategy: StrategyKey): string {
  const row = data.strategies.find((s) => s.strategy === strategy);
  const lines = [
    `# ${data.symbol} 历史定投回测报告`,
    "",
    `- **区间**：${data.data_start_date ?? "—"} ～ ${data.valuation_date ?? "—"}`,
    `- **周期**：${formatScheduleSummary(data.parameters)}`,
    `- **币种**：${data.currency}`,
    `- **红利再投资**：${data.parameters.reinvest_dividends ? "是" : "否"}`,
    `- **止盈规则**：${data.parameters.take_profit_mode === "target_return" ? `目标止盈 +${data.parameters.take_profit_pct ?? 20}%` : data.parameters.take_profit_mode === "trailing_stop" ? `移动止盈 +${data.parameters.take_profit_pct ?? 20}% / 回撤 ${data.parameters.trailing_drawdown_pct ?? 8}%` : "不止盈"}`,
    "",
    "## 四算法对比汇总",
    "",
    "| 算法 | 累计投入 | 期末总资产 | 期末盈亏 | 累计收益率 | XIRR | 最大回撤 | 年化波动率 | 夏普比率 | 止盈次数 |",
    "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
  ];
  for (const item of data.strategies) {
    const label = ROLLING_STRATEGIES.find((s) => s.key === item.strategy)?.label ?? item.strategy;
    lines.push(
      `| ${label} | ${fmtNum(item.invested_amount)} | ${fmtNum(item.final_value)} | ${fmtNum(item.recovery_summary ? item.total_profit : item.profit)} | ${fmtPct(item.recovery_summary ? item.total_return_pct : item.return_pct)} | ${fmtPct(item.xirr_pct)} | ${fmtPct(item.max_drawdown_pct)} | ${fmtPct(item.risk_metrics?.annualized_volatility_pct)} | ${fmtNum(item.risk_metrics?.sharpe_ratio)} | ${item.take_profit_count ?? 0} |`,
    );
  }
  if (row?.recovery_summary) {
    const rec = row.recovery_summary;
    lines.push(
      "",
      "## 已有持仓历史回本与旧仓对照",
      "",
      `- **期初成本 / 市值**：${fmtNum(rec.opening_cost)} / ${fmtNum(rec.opening_market_value)} ${data.currency}`,
      `- **定投回本结果**：${rec.recovered ? `已回本（${rec.recovery_date}，耗时 ${rec.recovery_days ?? 0} 天）` : "区间末未回本"}`,
      `- **较旧仓不动提速**：${rec.recovery_days_saved_vs_hold != null ? `${rec.recovery_days_saved_vs_hold} 天` : "—"}`,
      `- **较旧仓不动超额盈亏**：${fmtNum(rec.excess_profit_vs_hold)} ${data.currency}`,
    );
  }
  if (data.lump_sum_benchmark) {
    const ls = data.lump_sum_benchmark;
    lines.push(
      "",
      "## 首日一次性投入（Lump Sum）对照",
      "",
      `- **同额本金**：${fmtNum(ls.invested_amount)} ${data.currency}（起投日 ${ls.invest_date}）`,
      `- **一次性投入盈亏 / 收益率**：${fmtNum(ls.profit)}（${fmtPct(ls.return_pct)}）`,
      `- **一次性最大本金浮亏**：${fmtPct(ls.max_loss_pct)}（定投少承受 ${fmtNum(ls.principal_loss_saved_pp)} pp）`,
    );
  }
  return lines.join("\n");
}

export function buildHistoryTransactionsCsv(transactions: DcaTransaction[]): string {
  const headers = ["期数", "交易日期", "状态", "本期注资", "买入价格", "买入股数", "成交额", "费用", "累计股数", "累计注资", "现金余额", "说明"];
  const rows = transactions.map((t) => [
    t.sequence, t.trade_date, t.status === "filled" ? "成交" : "跳过", t.contribution,
    t.execution_price ?? t.price, t.units, t.amount, t.fee, t.total_units, t.invested_amount, t.cash_balance, t.reason ?? "",
  ]);
  return "\uFEFF" + [headers, ...rows].map((row) => row.map(csvCell).join(",")).join("\r\n");
}

export function buildRollingDcaMarkdown(result: RollingResult, months: number, strategy: RollingStrategy): string {
  const rows = result.duration_rows.find((r) => r.months === months)?.strategies ?? [];
  const active = rows.find((r) => r.strategy === strategy);
  const activeLabel = ROLLING_STRATEGIES.find((s) => s.key === strategy)?.label ?? strategy;
  const lines = [
    `# ${result.symbol} 定投滚动历史回测报告（${rollingDuration(months)}）`,
    "",
    `- **历史范围**：${result.data_start_date} ～ ${result.data_end_date}（${result.bar_count} 根日线，${result.eligible_starts} 个候选起点）`,
    `- **定投周期**：${formatScheduleSummary(result.parameters)} · 抽样粒度：${result.start_step === "weekly" ? "每周快速" : "每日精确"}`,
    `- **选中算法**：${activeLabel} · 币种：${result.currency}`,
  ];
  if (active?.recovery) {
    lines.push(
      "",
      `## 历史上多久能回本（${activeLabel}）`,
      "",
      `- **回本成功率**：${fmtPct(active.recovery.recovery_rate_pct)}（已回本 ${active.recovery.recovered_count} / 样本 ${active.recovery.sample_count}）`,
      `- **回本耗时分位数**：最快 ${fmtNum(active.recovery.min_days, 0)} 天 / P25 ${fmtNum(active.recovery.p25_days, 0)} 天 / 中位 P50 ${fmtNum(active.recovery.p50_days, 0)} 天 / P75 ${fmtNum(active.recovery.p75_days, 0)} 天 / P90 ${fmtNum(active.recovery.p90_days, 0)} 天 / 最慢 ${fmtNum(active.recovery.max_days, 0)} 天`,
    );
  }
  lines.push(
    "",
    `## 四算法到期收益与波动对比（${rollingDuration(months)}）`,
    "",
    "| 算法 | 历史胜率 | 中位盈亏 | 中位收益率 | P10 ～ P90 | 回本中位天数 | 年化波动率 P50 | 夏普 P50 |",
    "| --- | ---: | ---: | ---: | --- | ---: | ---: | ---: |",
  );
  for (const s of ROLLING_STRATEGIES) {
    const r = rows.find((item) => item.strategy === s.key);
    lines.push(
      `| ${s.label} | ${fmtPct(r?.win_rate_pct)} | ${fmtNum(r?.profit_distribution?.p50)} | ${fmtPct(r?.median_return_pct)} | ${fmtPct(r?.p10_return_pct)} ～ ${fmtPct(r?.p90_return_pct)} | ${fmtNum(r?.recovery?.p50_days, 0)} | ${fmtPct(r?.volatility?.annualized_volatility_pct?.p50)} | ${fmtNum(r?.volatility?.sharpe_ratio?.p50)} |`,
    );
  }
  return lines.join("\n");
}

export function buildRollingDcaCsv(result: RollingResult): string {
  const headers = ["持有月数", "算法", "有效样本", "历史胜率%", "中位盈亏", "中位收益率%", "P10收益率%", "P90收益率%", "回本成功率%", "中位回本天数", "年化波动率P50%", "夏普P50"];
  const rows: unknown[][] = [];
  for (const period of result.duration_rows) {
    for (const r of period.strategies) {
      rows.push([
        period.months,
        ROLLING_STRATEGIES.find((s) => s.key === r.strategy)?.label ?? r.strategy,
        r.sample_count,
        r.win_rate_pct,
        r.profit_distribution?.p50,
        r.median_return_pct,
        r.p10_return_pct,
        r.p90_return_pct,
        r.recovery?.recovery_rate_pct,
        r.recovery?.p50_days,
        r.volatility?.annualized_volatility_pct?.p50,
        r.volatility?.sharpe_ratio?.p50,
      ]);
    }
  }
  return "\uFEFF" + [headers, ...rows].map((row) => row.map(csvCell).join(",")).join("\r\n");
}

export function buildPoolResultsCsv(rows: PoolRow[], mode: PoolMode, strategy: PoolStrategy): string {
  const keys = poolMetricKeys(mode, strategy);
  const headers = ["代码", "名称", "币种", "状态", ...keys.map((k) => POOL_METRICS[k][0])];
  const body = rows.map((row) => [
    row.symbol, row.name, row.currency, row.status,
    ...keys.map((k) => row[k] ?? ""),
  ]);
  return "\uFEFF" + [headers, ...body].map((r) => r.map(csvCell).join(",")).join("\r\n");
}

export function buildPoolResultsMarkdown(job: PoolJob, rows: PoolRow[], strategy: PoolStrategy, months: number): string {
  const label = ROLLING_STRATEGIES.find((s) => s.key === strategy)?.label ?? strategy;
  const cols = job.mode === "history"
    ? (["return_pct", "xirr_pct", "annualized_volatility_pct", "sharpe_ratio", "max_drawdown", "profit", "invested_amount"] as const)
    : (["win_rate_pct", "median_return_pct", "profit_p50", "recovery_rate_pct", "recovery_p50_days", "volatility_p50", "sharpe_p50"] as const);
  const lines = [
    `# 股票池定投报告：${job.pool_name}`,
    "",
    `- **模式**：${job.mode === "history" ? `历史定投（${job.parameters.start_date} ～ ${job.parameters.end_date}）` : `全历史滚动回测（持有 ${months} 个月）`}`,
    `- **算法**：${label} · 周期：${formatScheduleSummary(job.parameters)}`,
    "",
    `| 代码 | 名称 | 币种 | ${cols.map((k) => POOL_METRICS[k][0]).join(" | ")} |`,
    `| --- | --- | --- | ${cols.map(() => "---:").join(" | ")} |`,
  ];
  for (const row of rows) {
    lines.push(`| ${row.symbol} | ${row.name} | ${row.currency} | ${cols.map((k) => poolMetricText(row, k)).join(" | ")} |`);
  }
  return lines.join("\n");
}

export function downloadTextFile(filename: string, content: string, mimeType = "text/plain;charset=utf-8"): void {
  if (typeof window === "undefined") return;
  const blob = new Blob([content], { type: mimeType });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}
