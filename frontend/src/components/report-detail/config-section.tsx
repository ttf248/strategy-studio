import { useRuntimeCapabilities } from "@/components/runtime-capabilities-context";
import { IntentLink } from "@/components/intent-link";
import { Empty } from "antd";
import { memo } from "react";
import {
  buildCompareHrefWithPeers,
  buildParameterHighlights,
  buildPeerComparisonInsight,
  buildReportResearchHrefs,
  buildResearchInputSummary,
  formatMacroSeriesLabel,
  formatMoney,
  formatScalar,
  getExplainabilityMetrics,
  getPerformanceMetrics,
  readNumberParameter,
  readTemplateId,
  rerunFocusGuide,
  strategyBeginnerSummary,
  type ParameterHighlight,
} from "@/lib/report-detail-format";
import { formatReportScope, marketLabel } from "@/lib/platform-meta";
import { strategyLabel } from "@/lib/strategy-template-config";
import type { ReportDetail, ReportSummary } from "@/lib/api-types/research";

type ConfigSectionProps = {
  report: ReportDetail;
  templateSnapshot: Record<string, unknown> | undefined;
  peerReports: ReportSummary[];
  netReturn: number;
  maxDrawdown: number;
  closedTrades: number;
};

export function ConfigSectionImpl({
  report,
  templateSnapshot,
  peerReports,
  netReturn,
  maxDrawdown,
  closedTrades,
}: ConfigSectionProps) {
  const { isModuleEnabled } = useRuntimeCapabilities();
  const highlights: ParameterHighlight[] = buildParameterHighlights(
    report,
    templateSnapshot,
    netReturn,
    maxDrawdown,
    closedTrades,
  );
  const explainability = getExplainabilityMetrics(report);
  const inputSummary = buildResearchInputSummary(report);
  const researchHrefs = buildReportResearchHrefs(report);
  const peerInsight = buildPeerComparisonInsight(report, peerReports);
  const performance = getPerformanceMetrics(report);
  const templateId = readTemplateId(report);
  const templateDescription =
    typeof templateSnapshot?.description === "string" && templateSnapshot.description.trim().length > 0
      ? templateSnapshot.description.trim()
      : strategyBeginnerSummary(report.strategy_kind, report.interval);
  const templateVersion = typeof templateSnapshot?.version === "string" ? templateSnapshot.version : null;
  const templateUpdatedAt = typeof templateSnapshot?.updated_at === "string" ? templateSnapshot.updated_at : null;
  const market = marketLabel(report.exchange, report.symbol);
  const isSignalReport = report.backtest_mode === "signal";
  const inputLabel = isSignalReport ? (report.signal_display_name || report.signal_key || "信号事件回测") : strategyLabel(report.strategy_kind);
  const signalRuleSummary = isSignalReport
    ? `入场 ${report.entry_event_types.join(" / ") || "未记录"}；出场 ${report.exit_event_types.join(" / ") || "未记录"}`
    : "按策略模板与参数空间生成买卖决策";
  const macroSeriesList = explainability.macroSeriesUsed.map(formatMacroSeriesLabel).filter(Boolean);
  const currencyScope = performance.originalCurrency && performance.convertedCurrency
    ? performance.originalCurrency === performance.convertedCurrency
      ? performance.originalCurrency
      : `${performance.originalCurrency} → ${performance.convertedCurrency}`
    : performance.originalCurrency || performance.convertedCurrency || "未记录";
  const totalCapital = readNumberParameter(report.parameters, "total_capital");
  const maxPositionRatio = readNumberParameter(report.parameters, "max_position_ratio");
  const commissionBps = readNumberParameter(report.parameters, "commission_bps");
  const slippageBps = readNumberParameter(report.parameters, "slippage_bps");
  const takeProfitPct = readNumberParameter(report.parameters, "take_profit_pct", "TakeProfitPct");
  const stopLossPct = readNumberParameter(report.parameters, "stop_loss_pct", "force_exit_loss_pct");
  const investmentAmount = readNumberParameter(report.parameters, "investment_amount");
  const compareHref = peerInsight
    ? buildCompareHrefWithPeers(report, peerInsight.recommendedCompareIds)
    : `/reports?keyword=${encodeURIComponent(report.symbol)}&interval=${report.interval}`;
  const snapshotRows = [
    { label: "标的与市场", value: `${report.symbol} · ${report.name || "—"} · ${market}` },
    { label: isSignalReport ? "信号口径" : "策略口径", value: `${inputLabel} · ${report.interval}` },
    { label: "回测区间", value: formatReportScope(report) },
    { label: "验证起点", value: inputSummary.validationHeadline },
    { label: "验证终点", value: inputSummary.validationEndHeadline },
    { label: "收益口径", value: currencyScope },
    { label: "创建时间", value: report.created_at },
  ];
  const executionRows = [
    { label: "初始资金", value: totalCapital === null ? "未记录" : `${formatMoney(totalCapital)} USD` },
    { label: "最大仓位", value: maxPositionRatio === null ? "未记录" : `${(maxPositionRatio * 100).toFixed(0)}%` },
    {
      label: "成交成本",
      value:
        commissionBps === null && slippageBps === null
          ? "未记录"
          : `佣金 ${commissionBps === null ? "—" : `万分之 ${commissionBps}`} / 滑点 ${slippageBps === null ? "—" : `万分之 ${slippageBps}`}`,
    },
    { label: "止盈", value: takeProfitPct === null ? "未记录" : formatScalar("take_profit_pct", takeProfitPct) },
    { label: "止损", value: stopLossPct === null ? "未记录" : formatScalar("stop_loss_pct", stopLossPct) },
    { label: "单次投入", value: investmentAmount === null ? "未记录" : `${formatMoney(investmentAmount)} USD` },
  ];
  const templateRows = [
    { label: isSignalReport ? "信号名称" : "模板名称", value: isSignalReport ? inputLabel : String(templateSnapshot?.template_name ?? "未记录模板") },
    { label: "模板编号", value: templateId === undefined ? "未记录" : `#${templateId}` },
    { label: "模板版本", value: templateVersion ?? "未记录" },
    { label: "更新时间", value: templateUpdatedAt ?? "未记录" },
    { label: "重跑重点", value: isSignalReport ? signalRuleSummary : rerunFocusGuide(report.strategy_kind) },
  ];
  const inputRows = [
    { label: "研究模式", value: isSignalReport ? "已落库信号事件驱动" : inputSummary.inputModeLabel },
    { label: "信号事件", value: signalRuleSummary },
    { label: "指标输入", value: inputSummary.indicatorDetails },
    { label: "宏观环境", value: inputSummary.environmentHeadline },
    { label: "宏观序列", value: macroSeriesList.length > 0 ? macroSeriesList.join(" / ") : "未记录宏观序列" },
  ];
  const researchLayerCards = [
    {
      key: "price",
      toneClass: "is-price",
      title: "价格样本",
      status: `${report.symbol} · ${report.interval}`,
      detail: `样本覆盖 ${report.dataset_start} → ${report.dataset_end}，先确认价格条连续性和阶段波动。`,
    },
    {
      key: "indicator",
      toneClass: "is-indicator",
      title: "指标派生",
      status: explainability.indicatorSpecs.length > 0 ? `${explainability.indicatorSpecs.length} 组已记录` : "未记录具体指标",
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
  const reviewCards = [
    {
      key: "price",
      title: "回到价格结构",
      description: `${report.symbol} · ${report.interval}，继续核对信号触发点和价格结构。`,
      href: researchHrefs.priceHref,
    },
    {
      key: "macro",
      title: "回到宏观环境",
      description: macroSeriesList.length > 0
        ? `直接查看 ${macroSeriesList.join(" / ")} 的时间序列。`
        : "当前报告未记录具体宏观序列，改为打开默认宏观看板继续排查。",
      href: researchHrefs.macroHref,
    },
    {
      key: "overlay",
      title: "回到联立观察",
      description: `把 ${inputSummary.inputModeLabel} 放回同一视图，复核结果到底由哪一层输入主导。`,
      href: researchHrefs.overlayHref,
    },
  ] as const;
  const selectedPeerGuides = peerInsight?.guides.slice(0, 3) ?? [];

  return (
    <section className="section-card">
      <header className="rd-section-head">
        <h3 className="rd-section-title">配置快照</h3>
        <span className="rd-section-meta">主区卡片化复盘</span>
      </header>
      <div className="rd-section-body">
        <div className="rd-config-grid">
          <article id="report-peers" className="rd-dashboard-card">
            <div className="rd-mini-head">
              <h4 className="rd-mini-title">配置快照</h4>
              <span>{market}</span>
            </div>
            <div className="rd-context-list">
              {snapshotRows.map((row) => (
                <div key={row.label} className="rd-context-row">
                  <span>{row.label}</span>
                  <strong>{row.value}</strong>
                </div>
              ))}
            </div>
          </article>

          <article className="rd-dashboard-card">
            <div className="rd-mini-head">
              <h4 className="rd-mini-title">持仓与执行</h4>
              <span>{closedTrades} 笔闭合交易</span>
            </div>
            <div className="rd-context-list">
              {executionRows.map((row) => (
                <div key={row.label} className="rd-context-row">
                  <span>{row.label}</span>
                  <strong>{row.value}</strong>
                </div>
              ))}
            </div>
            <div className="rd-card-note-list">
              {highlights.slice(1, 3).map((item) => (
                <article key={item.title} className="rd-context-note">
                  <span>{item.title}</span>
                  <p>{item.description}</p>
                </article>
              ))}
            </div>
          </article>

          <article className="rd-dashboard-card">
            <div className="rd-mini-head">
              <h4 className="rd-mini-title">模板快照</h4>
              <span>{templateId === undefined ? "模板摘要" : `模板 #${templateId}`}</span>
            </div>
            <div className="rd-context-list">
              {templateRows.map((row) => (
                <div key={row.label} className="rd-context-row">
                  <span>{row.label}</span>
                  <strong>{row.value}</strong>
                </div>
              ))}
            </div>
            <article className="rd-context-note">
              <span>模板说明</span>
              <p>{templateDescription}</p>
            </article>
          </article>

          <article className="rd-dashboard-card">
            <div className="rd-mini-head">
              <h4 className="rd-mini-title">同标的对比</h4>
              <span>{peerInsight ? `${selectedPeerGuides.length} 项定位` : "待补样本"}</span>
            </div>
            {peerInsight ? (
              <>
                <p className="rd-card-intro">{peerInsight.headline}</p>
                <div className="rd-peer-facts">
                  {selectedPeerGuides.map((item) => (
                    <article key={item.title} className="rd-peer-fact">
                      <span>{item.title}</span>
                      <strong>{item.value}</strong>
                      <p>{item.description}</p>
                    </article>
                  ))}
                </div>
                <IntentLink className="report-summary-button" href={compareHref}>
                  带上最该比的结果继续判断
                </IntentLink>
              </>
            ) : (
              <div className="rd-rail-empty">
                <Empty
                  image={Empty.PRESENTED_IMAGE_SIMPLE}
                  description={<span style={{ color: "var(--ink-3)" }}>当前还没有足够的同标的同周期样本。</span>}
                />
                <IntentLink className="report-summary-button" href={compareHref}>
                  去结果库补对照样本
                </IntentLink>
              </div>
            )}
          </article>

          <section className="rd-dashboard-card rd-dashboard-card-wide" aria-label="研究输入">
            <div className="rd-mini-head">
              <h4 className="rd-mini-title">研究输入</h4>
              <span>{inputSummary.inputModeLabel}</span>
            </div>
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
            </div>
          </section>

          <section className="rd-dashboard-card rd-dashboard-card-wide" aria-label="研究回看">
            <div className="rd-mini-head">
              <h4 className="rd-mini-title">研究回看</h4>
              <span>{macroSeriesList.length > 0 ? `${macroSeriesList.length} 条宏观序列` : "价格/指标复看"}</span>
            </div>
            <div className="rd-research-return-grid">
              {reviewCards.filter((card) => card.key === "price" || isModuleEnabled("macro_data")).map((card) => (
                <IntentLink key={card.key} href={card.href} className="rd-research-return-card">
                  <strong>{card.title}</strong>
                  <p>{card.description}</p>
                </IntentLink>
              ))}
            </div>
            <div className="rd-card-note-list">
              <article className="rd-context-note">
                <span>模板定位</span>
                <p>{highlights[0]?.description ?? templateDescription}</p>
              </article>
              <article className="rd-context-note">
                <span>重跑提示</span>
                <p>{highlights[3]?.description ?? rerunFocusGuide(report.strategy_kind)}</p>
              </article>
            </div>
          </section>
        </div>
      </div>
    </section>
  );
}

// React.memo：父容器 report-detail-view 持有大量 state (tab 切换、
// modal 打开/关闭、note saving、download 状态、收藏状态、activeWindowLabel 等)
// 任何 setState 都会让这里重渲染。ConfigSection 内部跑 7 个 build/format
// helper + 7 个 .map() (snapshotRows / executionRows / templateRows /
// inputRows / researchLayerCards / reviewCards / selectedPeerGuides)。
// 6 个 props 全部是稳定引用 (report / templateSnapshot / peerReports
// 都来自后端响应缓存，netReturn / maxDrawdown / closedTrades 派生自
// report)；prop 没变就能跳过整个函数体。
export const ConfigSection = memo(ConfigSectionImpl);
