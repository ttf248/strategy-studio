import { useRuntimeCapabilities } from "@/components/runtime-capabilities-context";
import { IntentLink } from "@/components/intent-link";
import { memo } from "react";
import {
  buildReportResearchHrefs,
  buildResearchInputSummary,
  formatMacroSeriesLabel,
  getExplainabilityMetrics,
  getPerformanceMetrics,
  readTemplateName,
} from "@/lib/report-detail-format";
import { assetTypeLabel, formatReportScope, marketLabel } from "@/lib/platform-meta";
import { strategyLabel } from "@/lib/strategy-template-config";
import type { ReportDetail } from "@/lib/api-types/research";

type ContextGridProps = {
  report: ReportDetail;
};

export function ContextGridImpl({ report }: ContextGridProps) {
  const { isModuleEnabled } = useRuntimeCapabilities();
  const templateName = readTemplateName(report);
  const market = marketLabel(report.exchange, report.symbol);
  const performance = getPerformanceMetrics(report);
  const explainability = getExplainabilityMetrics(report);
  const inputSummary = buildResearchInputSummary(report);
  const indicatorLabels = explainability.indicatorSpecs.filter(Boolean);
  const macroSeriesList = explainability.macroSeriesUsed.map(formatMacroSeriesLabel).filter(Boolean);
  const researchHrefs = buildReportResearchHrefs(report);
  const currencyScope = performance.originalCurrency && performance.convertedCurrency
    ? performance.originalCurrency === performance.convertedCurrency
      ? performance.originalCurrency
      : `${performance.originalCurrency} → ${performance.convertedCurrency}`
    : performance.originalCurrency || performance.convertedCurrency || "未记录";
  const rows = [
    {
      label: "标的与市场",
      value: `${report.symbol} · ${report.name || "—"} · ${market}`,
    },
    {
      label: "策略口径",
      value: `${strategyLabel(report.strategy_kind)} · ${report.interval} · ${formatReportScope(report)}`,
    },
    {
      label: "模板",
      value: templateName,
    },
    {
      label: "行情区间",
      value: `${report.dataset_start} → ${report.dataset_end}`,
    },
    {
      label: "收益口径",
      value: currencyScope,
    },
    {
      label: "验证起点",
      value: inputSummary.validationHeadline,
    },
    {
      label: "验证终点",
      value: inputSummary.validationEndHeadline,
    },
    {
      label: "生成时间",
      value: report.created_at,
    },
  ];
  const inputRows = [
    { label: "研究模式", value: inputSummary.inputModeLabel },
    { label: "指标输入", value: inputSummary.indicatorHeadline },
    { label: "宏观环境", value: inputSummary.environmentHeadline },
    { label: "验证起点", value: inputSummary.validationHeadline },
    { label: "验证终点", value: inputSummary.validationEndHeadline },
  ];
  const researchLayerCards = [
    {
      key: "price",
      toneClass: "is-price",
      title: "价格样本",
      status: `${report.symbol} · ${report.interval}`,
      detail: `样本覆盖 ${report.dataset_start} → ${report.dataset_end}，价格条连续性与基础行情事实决定这份结果是否有复盘价值。`,
    },
    {
      key: "indicator",
      toneClass: "is-indicator",
      title: "指标派生",
      status: indicatorLabels.length > 0 ? `${indicatorLabels.length} 组已记录` : "未记录具体指标",
      detail: inputSummary.indicatorDetails,
    },
    {
      key: "macro",
      toneClass: "is-macro",
      title: "宏观环境",
      status: inputSummary.environmentHeadline,
      detail: inputSummary.environmentDetails,
    },
  ] as const;
  const researchReviewCards = [
    {
      key: "price",
      title: "回到价格结构",
      description: `${report.symbol} · ${report.interval}，继续检查价格条连续性与指标触发点。`,
      href: researchHrefs.priceHref,
    },
    {
      key: "macro",
      title: "回到宏观环境",
      description: macroSeriesList.length > 0
        ? `直接查看 ${macroSeriesList.join(" / ")} 的时间序列与最新状态。`
        : "当前报告没有记录具体宏观序列，改为打开默认宏观看板继续排查环境变量。",
      href: researchHrefs.macroHref,
    },
    {
      key: "overlay",
      title: "回到联立观察",
      description: `把 ${inputSummary.inputModeLabel} 放回同一视图，复核这份结果到底由哪一层输入主导。`,
      href: researchHrefs.overlayHref,
    },
  ] as const;
  return (
    <>
      <section className="section-card rd-rail-card">
        <header className="rd-rail-head">
          <h3 className="rd-rail-title">结果背景</h3>
          <span className="tag-pill">{assetTypeLabel(report.asset_type)}</span>
        </header>
        <div className="rd-rail-body">
          <div className="rd-context-list">
            {rows.map((row) => (
              <div key={row.label} className="rd-context-row">
                <span>{row.label}</span>
                <strong>{row.value}</strong>
              </div>
            ))}
          </div>
        </div>
      </section>
      <section className="section-card rd-rail-card">
        <header className="rd-rail-head">
          <h3 className="rd-rail-title">研究输入</h3>
          <span className="tag-pill tone-info">{inputSummary.inputModeLabel}</span>
        </header>
        <div className="rd-rail-body">
          <div className="rd-context-list">
            {inputRows.map((row) => (
              <div key={row.label} className="rd-context-row">
                <span>{row.label}</span>
                <strong>{row.value}</strong>
              </div>
            ))}
          </div>
          <div className="rd-layer-grid" aria-label="研究层状态">
            {researchLayerCards.map((card) => (
              <article key={card.key} className={`rd-layer-card ${card.toneClass}`}>
                <span>{card.title}</span>
                <strong>{card.status}</strong>
                <p>{card.detail}</p>
              </article>
            ))}
          </div>
          <div className="rd-context-notes">
            <article className="rd-context-note">
              <span>指标输入摘要</span>
              <p>{inputSummary.indicatorDetails}</p>
            </article>
            <article className="rd-context-note">
              <span>宏观环境摘要</span>
              <p>{inputSummary.environmentDetails}</p>
            </article>
            <article className="rd-context-note">
              <span>宏观序列列表</span>
              <p>{macroSeriesList.length > 0 ? macroSeriesList.join(" / ") : "当前摘要没有列出具体宏观序列。"}</p>
            </article>
            <article className="rd-context-note">
              <span>样本切分</span>
              <p>验证期从 {inputSummary.validationHeadline} 到 {inputSummary.validationEndHeadline}，当前报告覆盖 {report.dataset_start} → {report.dataset_end}。</p>
            </article>
          </div>
        </div>
      </section>
      <section className="section-card rd-rail-card" aria-label="研究回看">
        <header className="rd-rail-head">
          <h3 className="rd-rail-title">研究回看</h3>
          <span className="tag-pill tone-brand">{inputSummary.inputModeLabel}</span>
        </header>
        <div className="rd-rail-body">
          <div className="rd-research-return-grid">
            {researchReviewCards.filter((card) => card.key === "price" || isModuleEnabled("macro_data")).map((card) => (
              <IntentLink key={card.key} href={card.href} className="rd-research-return-card">
                <strong>{card.title}</strong>
                <p>{card.description}</p>
              </IntentLink>
            ))}
          </div>
        </div>
      </section>
    </>
  );
}

// React.memo：父容器 report-detail-view 持有大量 state 任何 setState
// 都会让这里重渲染。ContextGrid 内部调 5 个 build/format helper + 4
// 个 .map() (rows / inputRows / researchLayerCards / researchReviewCards)。
// 1 个 prop report 来自后端响应缓存，引用稳定；prop 没变就跳过整个函数体。
export const ContextGrid = memo(ContextGridImpl);
