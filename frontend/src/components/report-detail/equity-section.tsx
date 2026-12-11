import { ExperimentOutlined } from "@ant-design/icons";
import { Empty, Skeleton } from "antd";
import { memo } from "react";
import { EquityChart } from "@/components/equity-chart";
import {
  buildCurveReading,
  formatSignedPercent,
  getPerformanceMetrics,
  getRiskMetrics,
  getTradeQualityMetrics,
  readNumberMetric,
  type CurveReading,
} from "@/lib/report-detail-format";
import type { ReportDetail } from "@/lib/api-types/research";

type EquitySectionProps = {
  report: ReportDetail;
  detailsLoaded: boolean;
  netReturn: number;
  maxDrawdown: number;
  closedTrades: number;
  lowSampleMode?: boolean;
};

export function EquitySectionImpl({
  report,
  detailsLoaded,
  netReturn,
  maxDrawdown,
  closedTrades,
  lowSampleMode = false,
}: EquitySectionProps) {
  const reading: CurveReading | null = buildCurveReading(report.equity_curve, netReturn, maxDrawdown, closedTrades);
  const hasCurve = report.equity_curve.length > 0;
  const performance = getPerformanceMetrics(report);
  const risk = getRiskMetrics(report);
  const tradeQuality = getTradeQualityMetrics(report);
  const validation = report.summary_metrics.validation ?? {};
  const sharpeRatio = readNumberMetric(validation, "SharpeRatio");
  const calmarRatio = readNumberMetric(validation, "CalmarRatio")
    ?? (Math.abs(risk.maxDrawdownPct) > 0.001 ? performance.annualReturnPct / Math.abs(risk.maxDrawdownPct) : null);
  const metricCards = [
    {
      label: "累计收益",
      value: formatSignedPercent(performance.cumulativeReturnPct),
      toneClass: performance.cumulativeReturnPct > 0 ? "up-value" : performance.cumulativeReturnPct < 0 ? "down-value" : "",
      detail: `基准 ${formatSignedPercent(performance.benchmarkReturnPct)}`,
    },
    {
      label: "年化收益",
      value: formatSignedPercent(performance.annualReturnPct),
      toneClass: performance.annualReturnPct > 0 ? "up-value" : performance.annualReturnPct < 0 ? "down-value" : "",
      detail: `超额 ${formatSignedPercent(performance.excessReturnPct)}`,
    },
    {
      label: "最大回撤",
      value: `${risk.maxDrawdownPct.toFixed(2)}%`,
      toneClass: risk.maxDrawdownPct > 0 ? "down-value" : "",
      detail: risk.drawdownDurationBars === null ? "摘要未记录持续时长" : `深回撤持续 ${risk.drawdownDurationBars} 根 bar`,
    },
    {
      label: "夏普比率",
      value: sharpeRatio === null ? "—" : sharpeRatio.toFixed(2),
      toneClass: sharpeRatio !== null && sharpeRatio > 0 ? "positive-value" : "",
      detail: `年化波动 ${risk.annualVolatilityPct.toFixed(2)}%`,
    },
    {
      label: "Calmar 比率",
      value: calmarRatio === null ? "—" : calmarRatio.toFixed(2),
      toneClass: calmarRatio !== null && calmarRatio > 0 ? "positive-value" : "",
      detail: "用收益与最大回撤一起判断净值质量。",
    },
    {
      label: "胜率",
      value: `${tradeQuality.winRatePct.toFixed(2)}%`,
      toneClass: tradeQuality.winRatePct >= 50 ? "positive-value" : "",
      detail: `${tradeQuality.tradeCount} 笔闭合交易 / 盈亏比 ${tradeQuality.profitLossRatio.toFixed(2)}`,
    },
  ] as const;
  const lowSampleGuides = [
    {
      label: "净值几乎平直",
      value: formatSignedPercent(performance.cumulativeReturnPct),
      detail: "优先排查是否根本没有进场，而不是直接判断策略强弱。",
    },
    {
      label: "基准仍有波动",
      value: formatSignedPercent(performance.benchmarkReturnPct),
      detail: "市场本身在走动，但当前配置没有形成有效跟随。",
    },
    {
      label: "成交仍是 0",
      value: `${tradeQuality.tradeCount}`,
      detail: "建议检查阈值、窗口长度和入场频率是否过严。",
    },
  ] as const;

  return (
    <section className={`section-card rd-equity-panel${lowSampleMode ? " is-low-sample" : ""}`}>
      <header className="rd-section-head">
        <h3 className="rd-section-title">净值曲线</h3>
        {hasCurve ? <span className="rd-section-meta">共 {report.equity_curve.length} 个采样点</span> : null}
      </header>
      <div className="rd-section-body">
        {!detailsLoaded ? (
          <Skeleton active paragraph={{ rows: 6 }} />
        ) : !hasCurve || !reading ? (
          <div className="banner tone-warning">
            <ExperimentOutlined />
            <div className="banner-body">
              <span className="banner-title">本报告没有可用权益曲线</span>
              <span className="banner-desc">后端未返回任何采样点，可能是数据缺失或策略提前终止。</span>
            </div>
          </div>
        ) : (
          <div className="rd-equity-workbench">
            <article className="rd-equity-chart-card">
              <div className="rd-equity-chart-head">
                <div className="rd-equity-summary">
                  <strong>{reading.headline}</strong>
                  <p>{reading.description}</p>
                </div>
                <div className="rd-curve-toolbar" aria-label="净值曲线观察维度">
                  <span className="tag-pill tone-info">线性</span>
                  <span className="tag-pill">对数</span>
                  <span className="tag-pill">全窗</span>
                </div>
              </div>
              {lowSampleMode ? (
                <div className="rd-low-sample-curve-band">
                  {lowSampleGuides.map((item) => (
                    <article key={item.label} className="rd-low-sample-curve-card">
                      <span>{item.label}</span>
                      <strong>{item.value}</strong>
                      <p>{item.detail}</p>
                    </article>
                  ))}
                </div>
              ) : null}
              <p className="curve-legend-note">
                <strong>图例说明：</strong>
                <span>实线展示账户权益与回撤，虚线展示累计收益率，具体曲线见图例。红色▲标记买入点，绿色◆标记卖出点，阴影区间为最大回撤段。下方滑块可缩放时间范围。</span>
              </p>
              <EquityChart
                points={report.equity_curve}
                trades={report.trades.map((t) => ({
                  trade_time: String(t.trade_time ?? ""),
                  side: String(t.side ?? ""),
                  price: Number(t.price ?? 0),
                  pnl: t.pnl ?? null,
                  trade_type: String(t.trade_type ?? ""),
                }))}
              />
              <div className="rd-equity-reading-grid">
                {reading.guides.map((item) => (
                  <article key={item.title} className="pf-guide-card">
                    <span>{item.title}</span>
                    <strong>{item.value}</strong>
                    <p>{item.description}</p>
                  </article>
                ))}
              </div>
            </article>
            <div className="rd-equity-metric-grid">
              {metricCards.map((card) => (
                <article key={card.label} className="rd-metric-card">
                  <span className="rd-metric-kicker">{card.label}</span>
                  <strong className={`rd-metric-value ${card.toneClass}`}>{card.value}</strong>
                  <p className="rd-metric-note">{card.detail}</p>
                </article>
              ))}
            </div>
          </div>
        )}
        {detailsLoaded && hasCurve && report.equity_curve.length === 0 ? <Empty description="无净值数据" /> : null}
      </div>
    </section>
  );
}

// React.memo：父容器 report-detail-view 持有大量 state (tab 切换、
// modal 打开/关闭、note saving、download 状态、收藏状态、activeWindowLabel 等)
// 任何 setState 都会让这里重渲染。6 个 props 全部稳定 (report 来自后端响应，
// netReturn / maxDrawdown / closedTrades 派生自 report，detailsLoaded /
// lowSampleMode 是 boolean)；prop 没变就跳过整个函数体。
export const EquitySection = memo(EquitySectionImpl);
