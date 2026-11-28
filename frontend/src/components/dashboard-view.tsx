"use client";

// 驾驶舱首页（/ 与 /dashboard）：4 段式瀑布流。
//   1) PageHero：浓缩品牌区，meta 改为 pills、7 个按钮分主次两层。
//   2) WorkbenchSummaryCard：3 KPI + 横向焦点任务条。
//   3) 三列详情：报告库概览 / 最新结果 / 近期任务，高度对齐到中列。
//   4) QuickStartPanel（折叠）：点"快速开始"按钮展开。
// 首页布局规则随组件实现维护，避免继续依赖已归档的旧编号文档。

import {
  ArrowRightOutlined,
  BarChartOutlined,
  CheckCircleFilled,
  ClockCircleOutlined,
  CloseCircleFilled,
  DatabaseOutlined,
  ExperimentOutlined,
  FileSearchOutlined,
  LoadingOutlined,
  PlayCircleOutlined,
  ReloadOutlined,
  StopOutlined,
} from "@ant-design/icons";
import { Button, Empty, Skeleton, Tag, message } from "antd";
import { IntentLink } from "@/components/intent-link";
import { memo, useCallback, useMemo, useState } from "react";
import { apiFetch } from "@/lib/api";
import type { ReportSummary } from "@/lib/api-types/research";
import type { WorkbenchSnapshot } from "@/lib/api-types/platform";
import { InlineErrorBanner, PageErrorState } from "@/components/platform-ui";
import { PageHero } from "@/components/page-hero";
import { WorkbenchSummaryCard } from "@/components/workbench-summary-card";
import { QuickStartPanel } from "@/components/quick-start-panel";
import { RecentSignalPreviewPanel } from "@/components/recent-signal-preview-panel";
import { formatDateTime } from "@/lib/page-summary";
import { strategyLabel } from "@/lib/strategy-template-config";
import { backtestStatusLabel, formatRelativeTime, pickFocusJob } from "@/lib/format-utils";
import {
  buildReportSparkline,
  getValidationMetrics,
  reportVerdict,
} from "@/lib/report-detail-format";
import { useApiResource } from "@/lib/api-resource";
import { useActivityRefresh } from "@/lib/use-activity-refresh";

// Verdict 到 tag 样式名的映射，复用报告页的视觉规范
const VERDICT_TONE_TAG: Record<string, string> = {
  positive: "tone-success",
  warning: "tone-warning",
  negative: "tone-danger",
  neutral: "",
};

const DASHBOARD_SNAPSHOT_PATH = "/api/workbench/snapshot?coverage_limit=1&job_limit=12&report_limit=12&template_limit=1&compact=true";
const ACTIVE_DASHBOARD_STATUSES = new Set(["queued", "running", "cancel_requested"]);

function hasActiveDashboardRuntime(snapshot: WorkbenchSnapshot | null): boolean {
  return Boolean(
    snapshot?.jobs.some((job) => ACTIVE_DASHBOARD_STATUSES.has(job.status)) ||
      snapshot?.ingestion_jobs.some((job) => ACTIVE_DASHBOARD_STATUSES.has(job.status)),
  );
}

export function DashboardView() {
  const snapshotResource = useApiResource<WorkbenchSnapshot>(
    "dashboard:workbench-snapshot",
    DASHBOARD_SNAPSHOT_PATH,
  );
  useActivityRefresh({ enabled: true, active: hasActiveDashboardRuntime(snapshotResource.data), intervalMs: 4000,
    resources: () => [{ key: "workbench", refresh: snapshotResource.refresh, refreshOnStop: false }],
  });
  const snapshot = snapshotResource.data;
  const ready = snapshotResource.ready;
  const error = snapshotResource.error;
  const refresh = snapshotResource.refresh;
  const [messageApi, contextHolder] = message.useMessage();
  const stats = snapshot?.stats ?? null;
  const jobs = useMemo(() => snapshot?.jobs ?? [], [snapshot?.jobs]);
  const reports = useMemo(() => snapshot?.reports ?? [], [snapshot?.reports]);
  const focusJob = useMemo(() => pickFocusJob(jobs), [jobs]);
  // latestReport + latestReports 共享同一份 reports 按 id 倒序排序结果；
  // 原写法两个 useMemo 都各自做一次 [...reports].sort() = 2 遍 sort + 2 个临时数组，
  // 现在 1 遍 sort + 1 个临时数组。
  const { latestReport, latestReports } = useMemo(() => {
    const sorted = [...reports].sort((a, b) => b.id - a.id);
    return { latestReport: sorted[0] ?? null, latestReports: sorted.slice(0, 5) };
  }, [reports]);

  // 报告库统计：从 reports 数组计算均值、verdict 分布
  const libraryStats = useMemo(() => {
    if (reports.length === 0) return null;
    let totalReturn = 0;
    let positiveCount = 0;
    const verdictDist = { balanced: 0, volatile: 0, weak: 0, noTrade: 0 };
    for (const report of reports) {
      const m = getValidationMetrics(report);
      totalReturn += m.netReturn;
      if (m.netReturn > 0) positiveCount++;
      const v = reportVerdict(m.netReturn, m.maxDrawdown, m.closedTrades);
      if (v.tone === "positive") verdictDist.balanced++;
      else if (v.tone === "warning") verdictDist.volatile++;
      else if (v.tone === "negative") verdictDist.weak++;
      else verdictDist.noTrade++;
    }
    return {
      totalCount: reports.length,
      avgReturn: totalReturn / reports.length,
      positiveCount,
      positiveRatio: positiveCount / reports.length,
      verdictDist,
    };
  }, [reports]);

  // 最近任务（排除 focusJob 已单独展示的状态，取最近 5 条）
  const recentJobs = useMemo(() => {
    return [...jobs].sort((a, b) => b.id - a.id).slice(0, 5);
  }, [jobs]);

  // 稳定 cancelJob / retryJob / handleRefreshDashboard 回调，让
  // WorkbenchSummaryCard (React.memo) 在父级其它 state 变化时跳过函数体。
  const cancelJob = useCallback(async (jobId: number) => {
    try {
      await apiFetch(`/api/backtests/${jobId}/cancel`, { method: "POST" });
      messageApi.success(`已提交任务 #${jobId} 的取消请求`);
      await refresh();
    } catch (failure) {
      messageApi.error(failure instanceof Error ? failure.message : "取消任务失败");
    }
  }, [messageApi, refresh]);

  const retryJob = useCallback(async (jobId: number) => {
    try {
      await apiFetch(`/api/backtests/${jobId}/retry`, { method: "POST" });
      messageApi.success(`已按原配置重新提交任务 #${jobId}`);
      await refresh();
    } catch (failure) {
      messageApi.error(failure instanceof Error ? failure.message : "重跑任务失败");
    }
  }, [messageApi, refresh]);

  const handleRefreshDashboard = useCallback(() => {
    void refresh();
  }, [refresh]);

  // 快速开始面板：首页直接提交信号回测的折叠区域。
  const [quickStartOpen, setQuickStartOpen] = useState(false);


  if (!stats && ready) {
    return (
      <div className="page-stack dashboard-workspace">
        {contextHolder}
        {error ? <InlineErrorBanner message={error} onRetry={() => void refresh()} /> : null}
        <PageHero
          ariaLabel="工作台决策板"
          kicker="策略研究"
          title="工作台驾驶舱"
          subtitle="一站式进入数据、模板、实验与运维，把所有功能入口和运行状态收束到顶层。"
          className="is-dashboard"
          compactActions
          actions={(
            <Button icon={<ReloadOutlined />} onClick={() => void refresh()} aria-label="刷新工作台快照">
              重新加载
            </Button>
          )}
        />
        <PageErrorState
          title="工作台暂时不可用"
          description={error ?? "暂时无法读取平台数据"}
          onRetry={() => void refresh()}
        />
      </div>
    );
  }

  if (!stats) {
    return (
      <div className="page-stack dashboard-workspace">
        {contextHolder}
        {error ? <InlineErrorBanner message={error} onRetry={() => void refresh()} /> : null}
        <PageHero
          ariaLabel="工作台决策板"
          kicker="策略研究"
          title="工作台驾驶舱"
          subtitle="一站式进入数据、模板、实验与运维，把所有功能入口和运行状态收束到顶层。"
          className="is-dashboard"
          compactActions
          actions={(
            <Button icon={<ReloadOutlined />} onClick={() => void refresh()} aria-label="刷新工作台快照">
              刷新快照
            </Button>
          )}
        />
        <div className="dash-summary">
          {Array.from({ length: 4 }).map((_, index) => (
            <div key={index} className="metric-card">
              <Skeleton.Input active size="small" className="skeleton-row-label" />
              <Skeleton.Input active size="small" className="skeleton-row-value" />
              <Skeleton.Input active size="small" className="skeleton-row-hint" />
            </div>
          ))}
        </div>
      </div>
    );
  }

  const activeJobCount = jobs.filter((job) => ["queued", "running", "cancel_requested"].includes(job.status)).length;
  const intervals = stats.backtest_by_interval.map((item) => item.interval).join(" / ") || "—";
  const latestReportMetrics = latestReport ? getValidationMetrics(latestReport) : null;
  const positiveReportCount = reports.filter((report) => getValidationMetrics(report).netReturn > 0).length;
  const workbenchStageLabel = activeJobCount > 0
    ? "跟进实验"
    : instrumentCountReady(stats)
      ? "配置实验"
      : "准备数据";
  const primaryActionHref = instrumentCountReady(stats) ? "/backtests" : "/market-data";
  const primaryActionLabel = instrumentCountReady(stats) ? "去配置实验" : "去准备数据";
  const primaryActionIcon = instrumentCountReady(stats) ? <PlayCircleOutlined /> : <DatabaseOutlined />;
  const runningStatusTone = activeJobCount > 0 ? "tone-warning" : "tone-success";

  return (
    <div className="page-stack dashboard-workspace">
      {contextHolder}
      {error ? <InlineErrorBanner message={error} onRetry={() => void refresh()} /> : null}

      <PageHero
        ariaLabel="工作台决策板"
        kicker="策略研究"
        title="工作台驾驶舱"
        subtitle="一站式进入数据、模板、实验与运维，把所有功能入口和运行状态收束到顶层。"
        className="is-dashboard"
        compactActions
        metaPills={(
          <>
            <span className="page-hero-pill is-accent">
              <ExperimentOutlined />
              阶段 <strong>{workbenchStageLabel}</strong>
            </span>
            <span className="page-hero-pill">
              标的 <strong>{stats.backtest_instrument_count.toLocaleString()}</strong>
            </span>
            <span className="page-hero-pill">
              周期 <strong>{intervals}</strong>
            </span>
            <span className="page-hero-pill">
              报告 <strong>{reports.length.toLocaleString()}</strong> / 正收益 <strong>{positiveReportCount}</strong>
            </span>
            <span className={`page-hero-pill ${runningStatusTone === "tone-warning" ? "is-accent" : ""}`.trim()}>
              <span className={`dot ${runningStatusTone === "tone-warning" ? "tone-warning" : "tone-success"}`} />
              {activeJobCount > 0 ? `${activeJobCount} 个实验运行中` : "空闲"}
            </span>
          </>
        )}
        actions={(
          <>
            {/* 主操作：快速开始 + 阶段跳转（顶栏已有 6 个一级入口，不再重复导航按钮） */}
            <Button type="primary" icon={<ExperimentOutlined />} onClick={() => setQuickStartOpen((open) => !open)} aria-expanded={quickStartOpen}>
              {quickStartOpen ? "收起快速开始" : "快速开始"}
            </Button>
            <IntentLink href={primaryActionHref}>
              <Button type="primary" ghost icon={primaryActionIcon}>{primaryActionLabel}</Button>
            </IntentLink>
            <Button icon={<ReloadOutlined />} onClick={() => void refresh()} aria-label="刷新工作台快照">刷新快照</Button>
          </>
        )}
      />

      {quickStartOpen ? (
        <QuickStartPanel
          stats={stats}
          onClose={() => setQuickStartOpen(false)}
          onSubmitted={() => {
            setQuickStartOpen(false);
            void refresh();
          }}
        />
      ) : null}

      <WorkbenchSummaryCard
        stats={stats}
        focusJob={focusJob}
        activeJobCount={activeJobCount}
        positiveReportCount={positiveReportCount}
        reportCount={reports.length}
        workbenchStageLabel={workbenchStageLabel}
        onRefresh={handleRefreshDashboard}
        onCancelJob={cancelJob}
        onRetryJob={retryJob}
      />

      <section className="dashboard-results-grid" aria-label="工作台详情">
        {/* 左列：报告库概览 */}
        <ReportLibraryOverviewCard libraryStats={libraryStats} />

        {/* 中列：最新结果（增强版） */}
        <LatestResultsCard
          latestReports={latestReports}
          latestReport={latestReport}
          latestReportMetrics={latestReportMetrics}
          primaryActionHref={primaryActionHref}
          primaryActionLabel={primaryActionLabel}
          primaryActionIcon={primaryActionIcon}
          onRefresh={() => void refresh()}
        />

        {/* 右列：近期任务活动 */}
        <RecentJobsCard recentJobs={recentJobs} />
      </section>

      {/* 信号预览：嵌入仪表盘时只展示前 8 条，并隐藏信号/市场/排序 3 个 filter，
          把首页空间还给"核心态势 + 三列详情"，需要全量筛选时跳到 /signals。 */}
      <RecentSignalPreviewPanel maxRows={8} viewAllHref="/signals" compactFilters />
    </div>
  );
}

function instrumentCountReady(stats: { backtest_instrument_count: number; instrument_count: number }) {
  return (stats.backtest_instrument_count ?? stats.instrument_count ?? 0) > 0;
}

// ─── 报告库概览卡 ──────────────────────────────────────────────────────

type LibraryStats = {
  totalCount: number;
  avgReturn: number;
  positiveCount: number;
  positiveRatio: number;
  verdictDist: { balanced: number; volatile: number; weak: number; noTrade: number };
};

function ReportLibraryOverviewCardImpl({ libraryStats }: { libraryStats: LibraryStats | null }) {
  if (!libraryStats) {
    return (
      <article className="wb-results-card wb-lib-card" aria-label="报告库概览">
        <div className="wb-results-head">
          <strong><BarChartOutlined /> 报告库概览</strong>
          <IntentLink href="/reports">全部 <ArrowRightOutlined /></IntentLink>
        </div>
        <Empty
          image={Empty.PRESENTED_IMAGE_SIMPLE}
          description="还没有生成报告"
          className="dash-reports-empty"
        />
      </article>
    );
  }

  const dist = libraryStats.verdictDist;
  const distTotal = dist.balanced + dist.volatile + dist.weak + dist.noTrade;

  return (
    <article className="wb-results-card wb-lib-card" aria-label="报告库概览">
      <div className="wb-results-head">
        <strong><BarChartOutlined /> 报告库概览</strong>
        <IntentLink href="/reports">全部 <ArrowRightOutlined /></IntentLink>
      </div>

      <div className="wb-lib-metrics">
        <div className="wb-lib-metric-item">
          <span className="wb-lib-metric-label">报告总数</span>
          <strong className="wb-lib-metric-value">{libraryStats.totalCount}</strong>
        </div>
        <div className="wb-lib-metric-item">
          <span className="wb-lib-metric-label">平均收益</span>
          <strong className={`wb-lib-metric-value ${libraryStats.avgReturn >= 0 ? "value-up" : "value-down"}`}>
            {libraryStats.avgReturn.toFixed(2)}%
          </strong>
        </div>
        <div className="wb-lib-metric-item">
          <span className="wb-lib-metric-label">正收益率</span>
          <strong className="wb-lib-metric-value">
            {(libraryStats.positiveRatio * 100).toFixed(0)}%
          </strong>
        </div>
      </div>

      {/* Verdict 分布条：在每一段色块里直接显示数量，最窄的桶也保留可读数字。 */}
      {distTotal > 0 ? (
        <div className="wb-lib-verdict-section">
          <div className="wb-lib-verdict-head">
            <span className="wb-lib-verdict-label">表现分布</span>
            <span className="wb-lib-verdict-total">{distTotal} 份</span>
          </div>
          <div className="wb-lib-verdict-bar" role="img" aria-label={`表现分布：稳健 ${dist.balanced}、高波动 ${dist.volatile}、偏弱 ${dist.weak}、无交易 ${dist.noTrade}`}>
            {dist.balanced > 0 ? (
              <span
                className="wb-lib-verdict-segment wb-lib-verdict-balanced"
                style={{ width: `${(dist.balanced / distTotal) * 100}%` }}
                title={`稳健正收益 ${dist.balanced}`}
              >
                <span className="wb-lib-verdict-num">{dist.balanced}</span>
              </span>
            ) : null}
            {dist.volatile > 0 ? (
              <span
                className="wb-lib-verdict-segment wb-lib-verdict-volatile"
                style={{ width: `${(dist.volatile / distTotal) * 100}%` }}
                title={`正收益高波动 ${dist.volatile}`}
              >
                <span className="wb-lib-verdict-num">{dist.volatile}</span>
              </span>
            ) : null}
            {dist.weak > 0 ? (
              <span
                className="wb-lib-verdict-segment wb-lib-verdict-weak"
                style={{ width: `${(dist.weak / distTotal) * 100}%` }}
                title={`样本下偏弱 ${dist.weak}`}
              >
                <span className="wb-lib-verdict-num">{dist.weak}</span>
              </span>
            ) : null}
            {dist.noTrade > 0 ? (
              <span
                className="wb-lib-verdict-segment wb-lib-verdict-notrade"
                style={{ width: `${(dist.noTrade / distTotal) * 100}%` }}
                title={`未触发交易 ${dist.noTrade}`}
              >
                <span className="wb-lib-verdict-num">{dist.noTrade}</span>
              </span>
            ) : null}
          </div>
          <div className="wb-lib-verdict-legend">
            <span className="wb-lib-legend-item"><span className="wb-lib-legend-dot wb-lib-verdict-balanced" /> 稳健</span>
            <span className="wb-lib-legend-item"><span className="wb-lib-legend-dot wb-lib-verdict-volatile" /> 高波动</span>
            <span className="wb-lib-legend-item"><span className="wb-lib-legend-dot wb-lib-verdict-weak" /> 偏弱</span>
            <span className="wb-lib-legend-item"><span className="wb-lib-legend-dot wb-lib-verdict-notrade" /> 无交易</span>
          </div>
        </div>
      ) : null}
    </article>
  );
}

// ─── 最新结果卡（增强版：每条报告含 Sparkline + Sharpe + 胜率 + Verdict） ─────

function LatestResultsCardImpl({
  latestReports,
  latestReport,
  latestReportMetrics,
  primaryActionHref,
  primaryActionLabel,
  primaryActionIcon,
  onRefresh,
}: {
  latestReports: ReportSummary[];
  latestReport: ReportSummary | null;
  latestReportMetrics: ReturnType<typeof getValidationMetrics> | null;
  primaryActionHref: string;
  primaryActionLabel: string;
  primaryActionIcon: React.ReactNode;
  onRefresh: () => void;
}) {
  return (
    <section className="wb-results-card" aria-label="最新结果">
      <div className="wb-results-head">
        <strong>最新结果</strong>
        <IntentLink href="/reports">全部 <ArrowRightOutlined /></IntentLink>
      </div>

      {latestReport && latestReportMetrics ? (
        <IntentLink href={`/reports/${latestReport.id}`} className="wb-report-focus">
          <div>
            <strong>#{latestReport.id} {latestReport.symbol}</strong>
            <span>{latestReport.interval} · {strategyLabel(latestReport.strategy_kind)} · {formatDateTime(latestReport.created_at)}</span>
          </div>
          <div className="wb-report-metrics">
            <span>收益 <strong className={latestReportMetrics.netReturn > 0 ? "value-up" : latestReportMetrics.netReturn < 0 ? "value-down" : ""}>{latestReportMetrics.netReturn.toFixed(2)}%</strong></span>
            <span>回撤 <strong className="value-down">{latestReportMetrics.maxDrawdown.toFixed(2)}%</strong></span>
          </div>
        </IntentLink>
      ) : (
        <div className="dashboard-empty-focus dash-focus-empty">
          <strong>还没有生成报告</strong>
          <span>提交回测后，最新结果会自动出现在这里。</span>
        </div>
      )}

      {/* 增强版报告列表：含 sparkline + Sharpe + 胜率 + Verdict */}
      {latestReports.length > 0 ? (
        <div className="wb-report-enhanced-list">
          {latestReports.map((report) => {
            const metrics = getValidationMetrics(report);
            const verdict = reportVerdict(metrics.netReturn, metrics.maxDrawdown, metrics.closedTrades);
            const sharpe = Number(report.summary_metrics?.validation?.SharpeRatio ?? 0);
            const winRate = Number(report.summary_metrics?.validation?.WinRatePct ?? 0);
            return (
              <IntentLink key={report.id} href={`/reports/${report.id}`} className="wb-report-enhanced-row">
                <div className="wb-report-sparkline-cell">
                  <svg viewBox="0 0 132 84" className="wb-report-sparkline" aria-hidden="true">
                    <polyline
                      points={buildReportSparkline(report)}
                      className={`wb-sparkline-line ${metrics.netReturn >= 0 ? "is-positive" : "is-negative"}`}
                    />
                  </svg>
                </div>
                <div className="wb-report-info-cell">
                  <strong>#{report.id} {report.symbol}</strong>
                  <span>{report.interval} · {strategyLabel(report.strategy_kind)}</span>
                </div>
                <div className="wb-report-kpi-cell">
                  <span className={metrics.netReturn >= 0 ? "value-up" : "value-down"}>{metrics.netReturn.toFixed(2)}%</span>
                  <span className="wb-report-kpi-sub">夏普 {sharpe.toFixed(2)}</span>
                </div>
                <div className="wb-report-kpi-cell">
                  <span>{winRate.toFixed(1)}%</span>
                  <span className="wb-report-kpi-sub">胜率</span>
                </div>
                <span className={`tag-pill wb-report-verdict-tag ${VERDICT_TONE_TAG[verdict.tone] ?? ""}`}>{verdict.label}</span>
              </IntentLink>
            );
          })}
        </div>
      ) : (
        <div className="dash-jobs-actions">
          <IntentLink href="/reports">
            <Button icon={<FileSearchOutlined />}>查看结果库</Button>
          </IntentLink>
          <IntentLink href={primaryActionHref}>
            <Button type="primary" icon={primaryActionIcon}>{primaryActionLabel}</Button>
          </IntentLink>
          <Button icon={<ReloadOutlined />} onClick={onRefresh}>刷新快照</Button>
        </div>
      )}
    </section>
  );
}

// ─── 近期任务活动卡 ────────────────────────────────────────────────────

const JOB_STATUS_ICON: Record<string, { icon: React.ReactNode; tone: string }> = {
  succeeded: { icon: <CheckCircleFilled />, tone: "wb-job-icon-success" },
  failed: { icon: <CloseCircleFilled />, tone: "wb-job-icon-error" },
  running: { icon: <LoadingOutlined />, tone: "wb-job-icon-running" },
  queued: { icon: <ClockCircleOutlined />, tone: "wb-job-icon-queued" },
  cancel_requested: { icon: <StopOutlined />, tone: "wb-job-icon-cancel" },
  cancelled: { icon: <StopOutlined />, tone: "wb-job-icon-cancel" },
};

function RecentJobsCardImpl({ recentJobs }: { recentJobs: Array<{
  id: number;
  status: string;
  submitted_at: string;
  request_payload: Record<string, unknown>;
  reports?: Array<{ id: number }>;
}> }) {
  return (
    <article className="wb-results-card wb-jobs-card" aria-label="近期任务">
      <div className="wb-results-head">
        <strong><ClockCircleOutlined /> 近期任务</strong>
        <IntentLink href="/backtests">全部 <ArrowRightOutlined /></IntentLink>
      </div>

      {recentJobs.length === 0 ? (
        <div className="wb-jobs-empty">
          <CheckCircleFilled className="wb-jobs-empty-icon" />
          <span>暂无任务记录，去回测页提交第一个实验吧。</span>
        </div>
      ) : (
        <div className="wb-jobs-list">
          {recentJobs.map((job) => {
            const statusInfo = JOB_STATUS_ICON[job.status] ?? { icon: <ClockCircleOutlined />, tone: "" };
            const symbol = String(job.request_payload.symbol ?? "—");
            const interval = String(job.request_payload.interval ?? "—");
            const reportId = job.reports?.[0]?.id;
            const href = reportId ? `/reports/${reportId}` : `/backtests`;
            const relative = formatRelativeTime(job.submitted_at);
            const absolute = formatDateTime(job.submitted_at);
            return (
              <IntentLink key={job.id} href={href} className="wb-job-row">
                <span className={`wb-job-status-icon ${statusInfo.tone}`}>{statusInfo.icon}</span>
                <div className="wb-job-info">
                  <strong>#{job.id} {symbol}</strong>
                  <span>{interval} · <time dateTime={job.submitted_at} title={absolute}>{relative}</time></span>
                </div>
                <Tag className="wb-job-status-tag" variant="filled">{backtestStatusLabel(job.status)}</Tag>
              </IntentLink>
            );
          })}
        </div>
      )}
    </article>
  );
}

// 3 张 dashboard 子卡 React.memo：父容器 DashboardView 持有
// snapshotResource.loading/refresh + 各种 useState，引用稳定时
// (libraryStats / latestReports / latestReport / recentJobs) 直接
// 跳过每个子卡的整个函数体。
const ReportLibraryOverviewCard = memo(ReportLibraryOverviewCardImpl);
const LatestResultsCard = memo(LatestResultsCardImpl);
const RecentJobsCard = memo(RecentJobsCardImpl);
