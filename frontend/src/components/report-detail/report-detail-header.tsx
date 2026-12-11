"use client";

import { useRuntimeCapabilities } from "@/components/runtime-capabilities-context";

import {
  ArrowLeftOutlined,
  DeleteOutlined,
  PlayCircleOutlined,
  SwapOutlined,
} from "@ant-design/icons";
import { Button, Popconfirm } from "antd";
import { IntentLink } from "@/components/intent-link";
import { memo } from "react";
import { PageHero } from "@/components/page-hero";
import { buildBacktestLaunchHref } from "@/lib/beginner-presets";
import { buildCompareHref, reportVerdict, readTemplateName, type VerdictTone } from "@/lib/report-detail-format";
import { strategyLabel } from "@/lib/strategy-template-config";
import type { ReportDetail } from "@/lib/api-types/research";
import { formatReportScope, marketLabel } from "@/lib/platform-meta";

type ReportDetailHeaderProps = {
  report: ReportDetail;
  lowSampleMode?: boolean;
  deleting?: boolean;
  // () => void 接受 () => Promise<void> (调用方不需要 await)，
  // 让父级可以直接传 useCallback 包好的 async handler。
  onDelete?: () => void | Promise<void>;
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

export function ReportDetailHeaderImpl({ report, lowSampleMode = false, deleting = false, onDelete }: ReportDetailHeaderProps) {
  const { isModuleEnabled } = useRuntimeCapabilities();
  const templateName = readTemplateName(report);
  const market = marketLabel(report.exchange, report.symbol);
  const validation = report.summary_metrics.validation ?? {};
  const netReturn = Number(validation.NetReturnPct ?? validation.ReturnPct ?? 0);
  const maxDrawdown = Number(validation.MaxDrawdownPct ?? 0);
  const closedTrades = Number(validation.ClosedTrades ?? 0);
  const verdict = reportVerdict(netReturn, maxDrawdown, closedTrades);
  const tradeCount = Number(validation.TradeCount ?? validation.ClosedTrades ?? 0);
  const rerunHref = buildBacktestLaunchHref({
    symbol: report.symbol,
    interval: report.interval,
    strategyKind: report.strategy_kind,
  });
  const compareHref = buildCompareHref(report);
  const metaPills = [
    { label: "报告ID", value: `#${report.id}` },
    { label: "标的", value: report.symbol },
    { label: "周期", value: report.interval },
    { label: "策略", value: strategyLabel(report.strategy_kind) },
    { label: "模板", value: templateName },
    { label: "创建时间", value: report.created_at },
    { label: "回测区间", value: formatReportScope(report) },
  ] as const;
  const overviewCards = [
    { label: "结果状态", value: verdict.label, detail: closedTrades > 0 ? `${closedTrades} 笔已闭合成交` : "当前还没有形成有效成交" },
    { label: "累计收益", value: `${netReturn.toFixed(2)}%`, detail: maxDrawdown > 0 ? `最大回撤 ${maxDrawdown.toFixed(2)}%` : "等待更长样本确认" },
    { label: "交易次数", value: `${tradeCount}`, detail: tradeCount > 0 ? "可继续查看成交和事件明细" : "建议先放宽触发条件或延长窗口" },
  ] as const;
  const heroSubtitle = `回测报告 #${report.id} · ${market} · ${report.symbol}`;
  const heroMeta = `模板 ${templateName} · 回测区间 ${formatReportScope(report)} · 创建时间 ${report.created_at}`;
  const sideTitle = lowSampleMode ? "低样本复盘状态" : "报告概览";
  const sideDescription = lowSampleMode
    ? "先确认触发条件，再决定是否继续放大样本"
    : "先确认收益、回撤和成交密度，再进入下方明细";

  return (
    <PageHero
      ariaLabel="报告详情正文"
      kicker="报告详情"
      title={report.report_name || `报告 #${report.id}`}
      meta={heroMeta}
      className="page-hero--report-detail"
      mainSupplement={(
        <>
          <div className="report-detail-breadcrumbs">
            <IntentLink href="/reports">报告中心</IntentLink>
            <span>/</span>
            <span>报告详情</span>
            <span>/</span>
            <span>#{report.id}</span>
          </div>
          <div className="report-detail-status-line">
            <span className={`tag-pill ${toneToClass(verdict.tone)}`}>{verdict.label}</span>
            <span className="tag-pill tone-brand">{strategyLabel(report.strategy_kind)}</span>
            {lowSampleMode ? <span className="tag-pill">低样本诊断</span> : null}
          </div>
          <h2 className="report-detail-subtitle">{heroSubtitle}</h2>
          <div className="report-detail-meta-row">
            {metaPills.map((item) => (
              <span key={item.label} className="tag-pill">
                {item.label} {item.value}
              </span>
            ))}
          </div>
        </>
      )}
      actions={(
        <>
          <IntentLink className="report-summary-button" href="/reports">
            <ArrowLeftOutlined />
            <span>返回列表</span>
          </IntentLink>
          <IntentLink className="report-summary-button" href={compareHref}>
            <SwapOutlined />
            <span>加入对比</span>
          </IntentLink>
          {isModuleEnabled("backtests") && <IntentLink className="report-summary-button" href={rerunHref}>
            <PlayCircleOutlined />
            <span>重跑</span>
          </IntentLink>}
          {onDelete ? (
            <Popconfirm
              title={`删除报告 #${report.id}`}
              description="只删除这份报告及其曲线、成交和事件明细，不会删除回测任务。"
              okText="删除"
              cancelText="取消"
              okButtonProps={{ danger: true, loading: deleting }}
              onConfirm={onDelete}
            >
              <Button danger icon={<DeleteOutlined />} loading={deleting}>
                删除
              </Button>
            </Popconfirm>
          ) : null}
        </>
      )}
      side={(
        <section className="page-hero-side-card report-detail-side-card" aria-label="报告概览状态">
          <header className="page-hero-side-head">
            <div className="page-hero-side-copy">
              <strong>{sideTitle}</strong>
              <p>{sideDescription}</p>
            </div>
            <span className={`tag-pill ${toneToClass(verdict.tone)}`}>{verdict.label}</span>
          </header>
          <div className="report-detail-overview-grid">
            {overviewCards.map((item) => (
              <article key={item.label} className="report-detail-overview-card">
                <span>{item.label}</span>
                <strong>{item.value}</strong>
                <small>{item.detail}</small>
              </article>
            ))}
          </div>
        </section>
      )}
    />
  );
}

// React.memo：父容器 report-detail-view 持有大量 state 任何 setState
// 都会让这里重渲染 (PageHero / Link / Popconfirm / Button 全部 reconcile)。
// 4 个 props 全部稳定 (report 来自后端响应，deleting/lowSampleMode 是
// boolean，onDelete 在父级是 useCallback handleDeleteReport)；prop 没变
// 就跳过整个函数体。
export const ReportDetailHeader = memo(ReportDetailHeaderImpl);
