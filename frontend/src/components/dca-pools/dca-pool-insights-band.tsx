"use client";
import { useEffect, useMemo, useState } from "react";
import { Button } from "antd";
import { BarChartOutlined } from "@ant-design/icons";
import { ThemedECharts } from "@/components/themed-echarts";
import { formatNumber, formatPercent } from "@/components/market-data/dca-format";
import { useStudioTheme } from "@/hooks/use-studio-theme";
import { buildPoolRankingOption, buildPoolScatterOption, poolIdentityLabel, poolIdentityTitle, summarizePoolRows } from "@/lib/dca-pool-insights";
import type { PoolMode, PoolResults } from "@/lib/dca-pools";

const chartsKey = "strategy-studio:dca-pools:charts-open:v1";

export function DcaPoolInsightsBand({ results, mode, onDetail }: { results: PoolResults; mode: PoolMode; onDetail: (symbol: string) => void }) {
  const [open, setOpen] = useState(false);
  const theme = useStudioTheme();
  useEffect(() => {
    const frame = requestAnimationFrame(() => {
      try { setOpen(localStorage.getItem(chartsKey) === "true"); } catch { /* 继续显示默认状态。 */ }
    });
    return () => cancelAnimationFrame(frame);
  }, []);
  const summary = useMemo(() => results.summary ?? summarizePoolRows(results.items, mode), [results, mode]);
  if (!summary.valid_count) return <section className="dca-pool-insights-band" aria-label="全池洞察">当前筛选条件下暂无可评估结果。</section>;
  const history = mode === "history";
  const best = summary.top_performers[0];
  const worst = summary.bottom_performers[0] ?? summary.top_performers.at(-1);
  const tokens = theme.tokens;
  const onEvents = { click: ({ name }: { name?: string }) => { if (name) onDetail(name); } };
  const toggleCharts = () => {
    setOpen(!open);
    try { localStorage.setItem(chartsKey, String(!open)); } catch { /* 保留本次选择。 */ }
  };
  return <section className="dca-pool-insights-band" aria-label="全池洞察">
    <div className="dca-pool-insights-strip">
      <strong className="dca-pool-insights-title">全池洞察</strong>
      {!results.summary && <small>基于当前页统计</small>}
      {summary.currency_count > 1 && <small>含多币种，金额按原币展示。</small>}
      <div className="dca-pool-kpi-band">
        <div><span>{history ? "中位收益率" : "中位到期胜率"}</span><strong>{formatPercent(history ? summary.median_return_pct : summary.median_win_rate_pct)}</strong>
          {history && <small>P25 {formatPercent(summary.p25_return_pct)} ～ P75 {formatPercent(summary.p75_return_pct)}</small>}</div>
        <div><span>{history ? "正收益占比" : "胜率 ≥80% 的标的"}</span><strong>{formatPercent(history ? summary.positive_return_ratio_pct : summary.high_win_ratio_pct)}</strong>
          <small>{history ? summary.positive_return_count : summary.high_win_count} / {summary.valid_count} 只</small></div>
        <div><span>{history ? "中位最大净值回撤" : "中位回本天数"}</span><strong>{history ? formatPercent(summary.median_max_drawdown_pct)
          : summary.median_recovery_days == null ? "—" : `${formatNumber(summary.median_recovery_days)} 天`}</strong></div>
        <div><span>领跑 / 垫底标的</span>{[best, worst].map((item, index) => item && <Button key={index} type="text" size="small"
          className="dca-pool-extreme-chip" title={poolIdentityTitle(item)} onClick={() => onDetail(item.symbol)}>{index ? "↓" : "↑"} <span
            className="dca-pool-extreme-name">{poolIdentityLabel(item)}</span> · {formatPercent(item.primary_value)}</Button>)}</div>
      </div>
      <Button className="dca-pool-charts-toggle" type="text" size="small" icon={<BarChartOutlined aria-hidden />} aria-expanded={open} onClick={toggleCharts}>可视化排行与风险散点</Button>
    </div>
    {open && <div className="dca-pool-charts-grid">
      <ThemedECharts option={buildPoolRankingOption(summary, tokens.up, tokens.down)} onEvents={onEvents} style={{ height: 260 }} />
      {summary.scatter_points.length > 0 && <ThemedECharts option={buildPoolScatterOption(summary, tokens.down)} onEvents={onEvents} style={{ height: 260 }} />}
    </div>}
  </section>;
}
