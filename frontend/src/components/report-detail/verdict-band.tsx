import { IntentLink } from "@/components/intent-link";
import { ExperimentOutlined } from "@ant-design/icons";
import { memo } from "react";
import { strategyLabel } from "@/lib/strategy-template-config";
import {
  benchmarkGuide,
  decisionSummary,
  formatSignedPercent,
  getPerformanceMetrics,
  getTradeQualityMetrics,
  nextActionGuide,
  readNumberMetric,
  reportVerdict,
  type VerdictTone,
} from "@/lib/report-detail-format";
import type { ReportDetail } from "@/lib/api-types/research";

type VerdictBandProps = {
  report: ReportDetail;
  templateName: string;
  lowSampleMode?: boolean;
};

function toneToClass(tone: VerdictTone): string {
  switch (tone) {
    case "positive":
      return "tone-success";
    case "warning":
      return "tone-warning";
    case "negative":
      return "tone-danger";
    default:
      return "tone-info";
  }
}

export function VerdictBandImpl({ report, templateName, lowSampleMode = false }: VerdictBandProps) {
  const validation = report.summary_metrics.validation ?? {};
  const performance = getPerformanceMetrics(report);
  const tradeQuality = getTradeQualityMetrics(report);
  const netReturn = performance.cumulativeReturnPct;
  const annualReturn = performance.annualReturnPct;
  const maxDrawdown = Number(validation.MaxDrawdownPct ?? 0);
  const closedTrades = tradeQuality.tradeCount;
  const vsBuyHold = readNumberMetric(validation, "StrategyVsBuyHold", "GridVsBuyHold");
  const sharpeRatio = readNumberMetric(validation, "SharpeRatio");
  const winRate = readNumberMetric(validation, "WinRatePct");
  const isSignalReport = report.backtest_mode === "signal";
  const inputLabel = isSignalReport ? (report.signal_display_name || report.signal_key || "信号事件回测") : strategyLabel(report.strategy_kind);

  const verdict = reportVerdict(netReturn, maxDrawdown, closedTrades);
  const summary = decisionSummary({ netReturn, maxDrawdown, closedTrades, vsBuyHold });
  const benchmark = benchmarkGuide(validation);
  const nextStep = nextActionGuide(netReturn, maxDrawdown, closedTrades);
  const metricCards = [
    {
      label: "累计收益",
      value: formatSignedPercent(netReturn),
      toneClass: netReturn > 0 ? "up-value" : netReturn < 0 ? "down-value" : "",
      detail: vsBuyHold === null ? "暂缺买入持有差值" : `相对基准 ${formatSignedPercent(vsBuyHold)}`,
    },
    {
      label: "年化收益",
      value: formatSignedPercent(annualReturn),
      toneClass: annualReturn > 0 ? "up-value" : annualReturn < 0 ? "down-value" : "",
      detail: `基准 ${formatSignedPercent(performance.benchmarkReturnPct)}`,
    },
    {
      label: "最大回撤",
      value: `${maxDrawdown.toFixed(2)}%`,
      toneClass: maxDrawdown > 0 ? "down-value" : "",
      detail: benchmark.description,
    },
    {
      label: "夏普比率",
      value: sharpeRatio === null ? "—" : sharpeRatio.toFixed(2),
      toneClass: sharpeRatio !== null && sharpeRatio > 0 ? "positive-value" : "",
      detail: sharpeRatio === null ? "当前摘要未写入风险调整收益。" : "用于判断单位波动换来的收益效率。",
    },
    {
      label: "交易次数",
      value: `${closedTrades}`,
      toneClass: closedTrades > 0 ? "positive-value" : "",
      detail: nextStep.description,
    },
    {
      label: "胜率",
      value: winRate === null ? "—" : `${winRate.toFixed(2)}%`,
      toneClass: winRate !== null && winRate >= 50 ? "positive-value" : "",
      detail: `下一步：${nextStep.value}`,
    },
  ] as const;
  const displayedMetricCards = lowSampleMode ? metricCards.slice(0, 4) : metricCards;

  return (
    <section className={`section-card rd-verdict-band${lowSampleMode ? " is-low-sample" : ""}`}>
      <header className="rd-verdict-head">
        <div className="rd-verdict-tags">
          <span className={`tag-pill ${toneToClass(verdict.tone)}`}>{verdict.label}</span>
          <span className="tag-pill">{inputLabel}</span>
          <span className="tag-pill tone-info">{isSignalReport ? "信号回测" : "策略回测"}</span>
          <span className="tag-pill tone-info">{report.interval}</span>
          <span className="tag-pill">{templateName}</span>
        </div>
        <div className="rd-verdict-lead-row">
          <div>
            <span className="rd-verdict-eyebrow">结论</span>
            <h2 className="rd-verdict-title">{verdict.label}</h2>
            <p className="rd-verdict-desc">{summary.title}</p>
          </div>
          <div className="rd-verdict-badge">
            <strong>{nextStep.value}</strong>
            <span>{verdict.summary}</span>
          </div>
        </div>
      </header>

      <div className="rd-verdict-strip-grid">
        {displayedMetricCards.map((card) => (
          <article key={card.label} className="rd-verdict-metric">
            <span>{card.label}</span>
            <strong className={card.toneClass}>{card.value}</strong>
            <p>{card.detail}</p>
          </article>
        ))}
      </div>

      {lowSampleMode ? (
        <div className="rd-low-sample-callouts" aria-label="低样本复盘提示">
          <article className="rd-low-sample-callout">
            <span>为什么先不下结论</span>
            <strong>当前收益几乎没有偏离，但这更像“没触发”而不是“已经验证有效”。</strong>
            <p>先判断触发规则是否过严、样本窗口是否过短，再决定要不要直接淘汰这套参数。</p>
          </article>
          <article className="rd-low-sample-callout">
            <span>更接近设计稿的复盘路径</span>
            <strong>先回到价格结构和联立观察，把同一输入重新放回研究视角里验证一次。</strong>
            <p>等形成至少 1 轮有效成交后，再看净值曲线与成交明细，结论会更稳。</p>
          </article>
        </div>
      ) : null}

      <div className="banner tone-info rd-verdict-summary-banner">
        <ExperimentOutlined />
        <div className="banner-body">
          <span className="banner-title">{summary.title}</span>
          <span className="banner-desc">{summary.description}</span>
        </div>
      </div>

      <div className="rd-verdict-actions">
        <IntentLink className="report-summary-button" href="/reports">
          回到结果库
        </IntentLink>
        <IntentLink className="report-summary-button" href={`/reports?keyword=${encodeURIComponent(report.symbol)}&interval=${report.interval}`}>
          查看同标的其它报告
        </IntentLink>
      </div>
    </section>
  );
}

// React.memo：父容器 report-detail-view 持有大量 state 任何 setState
// 都会让这里重渲染。VerdictBand 内部调 5 个 get/format helper (decisionSummary
// / reportVerdict / nextActionGuide / benchmarkGuide / getPerformanceMetrics)
// + 1 个 displayedMetricCards 数组构建 + 多次 formatSignedPercent + 1 个
// .map()。3 个 props (report / templateName / lowSampleMode) 都是稳定引用
// (templateName 来自 props，lowSampleMode 是 boolean)；prop 没变就跳过整个函数体。
export const VerdictBand = memo(VerdictBandImpl);
