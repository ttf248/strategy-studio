"use client";

import {
  ArrowRightOutlined,
  DotChartOutlined,
  ExperimentOutlined,
  FundOutlined,
  LineChartOutlined,
  ReloadOutlined,
} from "@ant-design/icons";
import { Button, Skeleton } from "antd";
import dynamic from "next/dynamic";
import { useRef, useState, type ReactNode } from "react";
import { IntentLink } from "@/components/intent-link";
import { PageHero } from "@/components/page-hero";
import { InlineErrorBanner } from "@/components/platform-ui";
import { useRuntimeCapabilities } from "@/components/runtime-capabilities-context";
import type { WorkbenchSnapshot } from "@/lib/api-types/platform";
import { useApiResource } from "@/lib/api-resource";
import { backtestStatusLabel } from "@/lib/format-utils";
import { formatDateTime } from "@/lib/page-summary";
import { taskStatusLabel } from "@/lib/platform-meta";
import { useActivityRefresh } from "@/lib/use-activity-refresh";

const QuickStartPanel = dynamic(
  () => import("@/components/quick-start-panel").then((module) => module.QuickStartPanel),
  { loading: () => <Skeleton active paragraph={{ rows: 3 }} /> },
);
const RecentSignalPreviewPanel = dynamic(
  () => import("@/components/recent-signal-preview-panel").then((module) => module.RecentSignalPreviewPanel),
  { loading: () => <Skeleton active paragraph={{ rows: 3 }} /> },
);
const SNAPSHOT_PATH = "/api/workbench/snapshot?coverage_limit=1&job_limit=12&report_limit=12&template_limit=1&compact=true";
const ACTIVE_STATUSES = new Set(["queued", "running", "cancel_requested"]);

function ResearchCard({ title, icon, description, children }: {
  title: string;
  icon: ReactNode;
  description: string;
  children: ReactNode;
}) {
  return (
    <article className="dashboard-entry">
      <span className="dashboard-entry-icon" aria-hidden="true">{icon}</span>
      <h2>{title}</h2>
      <p>{description}</p>
      <div className="dashboard-entry-actions">{children}</div>
    </article>
  );
}

function ResearchLink({ href, children }: { href: string; children: ReactNode }) {
  return (
    <IntentLink href={href} className="dashboard-link">
      {children} <ArrowRightOutlined aria-hidden="true" />
    </IntentLink>
  );
}

export function DashboardView() {
  const { isModuleEnabled } = useRuntimeCapabilities();
  const marketEnabled = isModuleEnabled("market_data");
  const signalsEnabled = isModuleEnabled("signals");
  const dcaEnabled = isModuleEnabled("dca");
  const backtestsEnabled = isModuleEnabled("backtests");
  const reportsEnabled = isModuleEnabled("reports");
  const quickBacktestEnabled = signalsEnabled && backtestsEnabled;
  const activityEnabled = marketEnabled || backtestsEnabled || reportsEnabled;

  const [quickBacktestOpen, setQuickBacktestOpen] = useState(false);
  const [recentSignalsOpen, setRecentSignalsOpen] = useState(false);
  const quickBacktestTrigger = useRef<HTMLButtonElement>(null);
  const { data: snapshot, loading, validating, error, refresh } = useApiResource<WorkbenchSnapshot>(
    "dashboard:workbench-snapshot",
    SNAPSHOT_PATH,
    { enabled: activityEnabled },
  );
  const backtests = backtestsEnabled ? snapshot?.jobs.filter((job) => ACTIVE_STATUSES.has(job.status)) ?? [] : [];
  const syncJobs = marketEnabled ? snapshot?.ingestion_jobs.filter((job) => ACTIVE_STATUSES.has(job.status)) ?? [] : [];
  const hasActiveTasks = backtests.length > 0 || syncJobs.length > 0;
  useActivityRefresh({
    enabled: activityEnabled,
    active: hasActiveTasks,
    intervalMs: 4000,
    resources: () => [{ key: "workbench", refresh, refreshOnStop: false }],
  });

  const activeTasks = [
    ...backtests.map((job) => ({
      key: `backtest-${job.id}`,
      name: `回测 #${job.id}`,
      href: "/backtests",
      status: backtestStatusLabel(job.status),
      time: job.submitted_at,
    })),
    ...syncJobs.map((job) => ({
      key: `sync-${job.id}`,
      name: `行情同步 #${job.id}`,
      href: "/market-data",
      status: taskStatusLabel(job.status),
      time: job.requested_at,
    })),
  ].sort((left, right) => Date.parse(right.time) - Date.parse(left.time)).slice(0, 3);
  const latestReport = reportsEnabled
    ? snapshot?.reports.reduce<WorkbenchSnapshot["reports"][number] | undefined>(
      (latest, report) => !latest || report.id > latest.id ? report : latest,
      undefined,
    )
    : undefined;
  const lastMarketSync = snapshot?.header_summary.data.latest_completed_at;

  function closeQuickBacktest() {
    setQuickBacktestOpen(false);
    quickBacktestTrigger.current?.focus();
  }

  return (
    <div className="page-stack dashboard-workspace">
      <PageHero
        ariaLabel="策略研究工作台"
        title="策略研究工作台"
        subtitle="选择研究入口，查看任务进度与最新结果。"
      />

      <section className="dashboard-entry-grid" aria-label="研究入口">
        {marketEnabled && (
          <ResearchCard title="行情研究" icon={<LineChartOutlined />} description="浏览 K 线和技术指标，管理行情数据与同步任务。">
            <ResearchLink href="/market-data/kline">K 线研究</ResearchLink>
            <ResearchLink href="/market-data">行情数据管理</ResearchLink>
          </ResearchCard>
        )}
        {signalsEnabled && (
          <ResearchCard title="信号研究" icon={<DotChartOutlined />} description="筛选历史信号段，查看胜率、区间收益与交易记录。">
            <ResearchLink href="/signals">信号筛选</ResearchLink>
          </ResearchCard>
        )}
        {dcaEnabled && (
          <ResearchCard title="定投研究" icon={<FundOutlined />} description="对比股票池定投方案，查看滚动回测、组合定投与持仓复盘。">
            <ResearchLink href="/dca-pools">股票池定投</ResearchLink>
          </ResearchCard>
        )}
        {(backtestsEnabled || reportsEnabled) && (
          <ResearchCard title="回测与复盘" icon={<ExperimentOutlined />} description={
            backtestsEnabled && reportsEnabled ? "配置策略与信号回测，在报告中心复盘结果。" :
              backtestsEnabled ? "配置策略回测并跟踪运行进度。" : "查看历史回测报告和成交明细。"
          }>
            {backtestsEnabled && <ResearchLink href="/backtests">回测实验</ResearchLink>}
            {reportsEnabled && <ResearchLink href="/reports">报告中心</ResearchLink>}
            {quickBacktestEnabled && (
              <Button
                ref={quickBacktestTrigger}
                type="link"
                className="dashboard-quick-backtest"
                aria-expanded={quickBacktestOpen}
                aria-controls="dashboard-quick-backtest"
                onClick={() => setQuickBacktestOpen((open) => !open)}
              >
                快速发起信号回测
              </Button>
            )}
          </ResearchCard>
        )}
        {!activityEnabled && !signalsEnabled && !dcaEnabled && <p>当前启动配置未启用研究模块。</p>}
      </section>

      {quickBacktestEnabled && (
        <div id="dashboard-quick-backtest" hidden={!quickBacktestOpen}>
          {quickBacktestOpen && <QuickStartPanel
            intervalCoverage={snapshot?.stats.backtest_by_interval}
            onClose={closeQuickBacktest}
            onSubmitted={() => {
              closeQuickBacktest();
              void refresh();
            }}
          />}
        </div>
      )}

      {activityEnabled && <section className="dashboard-activity" aria-labelledby="dashboard-activity-title">
        <header className="dashboard-section-header">
          <h2 id="dashboard-activity-title">研究动态</h2>
          <Button icon={<ReloadOutlined />} size="small" onClick={() => void refresh()}
            loading={validating} aria-label="刷新工作台快照">
            刷新
          </Button>
        </header>
        {error && <InlineErrorBanner message={error} />}
        {loading && <div role="status" className="dashboard-activity-loading">正在读取研究动态…</div>}
        {snapshot && (
          <div className="dashboard-activity-grid">
            {(marketEnabled || backtestsEnabled) && (
              <div>
                <h3>活跃任务</h3>
                {hasActiveTasks ? (
                  <ul className="dashboard-task-list">
                    {activeTasks.map((task) => (
                      <li key={task.key}>
                        <IntentLink href={task.href} className="dashboard-link">{task.name}</IntentLink>
                        <span>{task.status}</span>
                      </li>
                    ))}
                  </ul>
                ) : <p>当前没有活跃任务</p>}
              </div>
            )}
            {reportsEnabled && (
              <section aria-labelledby="dashboard-recent-report-title">
                <h3 id="dashboard-recent-report-title">最近报告</h3>
                {latestReport ? (
                  <>
                    <ResearchLink href={`/reports/${latestReport.id}`}>{latestReport.report_name || latestReport.symbol}</ResearchLink>
                    <p>{formatDateTime(latestReport.created_at)}</p>
                  </>
                ) : <p>暂无回测报告</p>}
              </section>
            )}
            {marketEnabled && (
              <div>
                <h3>行情数据</h3>
                <p>{lastMarketSync ? `最近同步结束于 ${formatDateTime(lastMarketSync)}` : "暂无已结束的同步任务"}</p>
              </div>
            )}
          </div>
        )}
      </section>}

      {signalsEnabled && (
        <section className="dashboard-recent-signals" aria-labelledby="dashboard-recent-signals-title">
          <header className="dashboard-section-header">
            <h2 id="dashboard-recent-signals-title">近期信号</h2>
            <Button size="small" aria-controls="dashboard-recent-signals-preview" aria-expanded={recentSignalsOpen}
              onClick={() => setRecentSignalsOpen((open) => !open)}>
              {recentSignalsOpen ? "收起近期信号" : "展开近期信号"}
            </Button>
          </header>
          <div id="dashboard-recent-signals-preview" hidden={!recentSignalsOpen}>
            {recentSignalsOpen && <RecentSignalPreviewPanel maxRows={8} viewAllHref="/signals" compactFilters deferLoading={false} />}
          </div>
        </section>
      )}
    </div>
  );
}
