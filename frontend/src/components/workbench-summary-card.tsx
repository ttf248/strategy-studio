"use client";

import {
  ArrowRightOutlined,
  CheckCircleFilled,
  ClockCircleOutlined,
  PlayCircleOutlined,
  StopOutlined,
} from "@ant-design/icons";
import { Button } from "antd";
import { IntentLink } from "@/components/intent-link";
import { memo, type ReactNode } from "react";

import { StatusTag } from "@/components/platform-ui";
import { backtestStatusLabel, formatRelativeTime } from "@/lib/format-utils";
import { strategyLabel } from "@/lib/strategy-template-config";

type Stats = {
  backtest_instrument_count: number;
  instrument_count: number;
  backtest_by_interval: Array<{ interval: string }>;
};

type FocusJob = {
  id: number;
  status: string;
  progress_pct: number;
  submitted_at: string;
  request_payload: Record<string, unknown>;
  runtime_details: { stage_label?: string; stage_message?: string };
  reports?: Array<{ id: number }>;
};

type WorkbenchSummaryCardProps = {
  stats: Stats;
  focusJob: FocusJob | null;
  activeJobCount: number;
  positiveReportCount: number;
  reportCount: number;
  workbenchStageLabel: string;
  onRefresh?: () => void;
  onCancelJob: (jobId: number) => void;
  onRetryJob: (jobId: number) => void;
};

// 工作台核心态势卡：把 hero 已展示过的"阶段 / 标的 / 周期 / 报告"从 5 KPI 精简到 3 KPI，
// 把焦点任务从 hero 侧卡迁到本卡底部一条横向窄条，按钮职责与 hero 主操作完全分层。
// 首页布局规则随组件实现维护，避免继续依赖已归档的旧编号文档。
export function WorkbenchSummaryCardImpl({
  stats,
  focusJob,
  activeJobCount,
  positiveReportCount,
  reportCount,
  workbenchStageLabel,
  onRefresh,
  onCancelJob,
  onRetryJob,
}: WorkbenchSummaryCardProps) {
  // 当前 3 KPI 字段（阶段 / 标的 / 报告）已能覆盖驾驶舱关心的核心态势；
  // 覆盖周期已经在 PageHero 的 pills 里展示，避免重复。
  return (
    <article className="mr-summary-card is-dashboard-summary" role="region" aria-label="工作台核心态势">
      <header className="wb-summary-head">
        <div>
          <h3>核心态势</h3>
          <span>3 个关键指标 + 当前焦点任务，状态变化直接显示在这一条卡里。</span>
        </div>
        <div className="wb-summary-actions">
          <IntentLink href="/backtests">
            <Button size="small" icon={<ArrowRightOutlined />}>任务页</Button>
          </IntentLink>
          {onRefresh ? (
            <Button size="small" icon={<PlayCircleOutlined />} onClick={onRefresh}>刷新快照</Button>
          ) : null}
        </div>
      </header>

      <div className="mr-summary-grid is-dashboard-summary" aria-label="工作台 3 KPI">
        <div>
          <span>当前阶段</span>
          <strong>{workbenchStageLabel}</strong>
        </div>
        <div>
          <span>可回测标的</span>
          <strong>{stats.backtest_instrument_count.toLocaleString()}</strong>
        </div>
        <div>
          <span>报告产出 / 正收益</span>
          <strong>
            {reportCount.toLocaleString()} <em className="wb-summary-strong-sub">/ {positiveReportCount}</em>
          </strong>
        </div>
      </div>

      <FocusJobStrip
        focusJob={focusJob}
        activeJobCount={activeJobCount}
        onCancelJob={onCancelJob}
        onRetryJob={onRetryJob}
      />
    </article>
  );
}

// ─── 焦点任务横向条 ─────────────────────────────────────────────
// 把焦点任务从原 hero 侧卡迁到 summary 卡底部：标题 / 进度条 / 阶段 / 操作按钮
// 单行紧凑布局，进度条撑满中间区，操作按钮固定在右侧。
type FocusJobStripProps = {
  focusJob: FocusJob | null;
  activeJobCount: number;
  onCancelJob: (jobId: number) => void;
  onRetryJob: (jobId: number) => void;
};

function FocusJobStripImpl({ focusJob, activeJobCount, onCancelJob, onRetryJob }: FocusJobStripProps) {
  if (!focusJob) {
    return (
      <div className="wb-focus-strip is-empty">
        <CheckCircleFilled />
        <div className="wb-focus-strip-copy">
          <strong>当前没有正在执行的任务</strong>
          <span>{activeJobCount > 0 ? `${activeJobCount} 个任务处于排队或取消中` : "可以直接提交新实验"}</span>
        </div>
        <IntentLink href="/backtests">
          <Button size="small" icon={<ArrowRightOutlined />}>任务页</Button>
        </IntentLink>
      </div>
    );
  }

  const focusStage = focusJob.runtime_details.stage_label ?? focusJob.runtime_details.stage_message ?? "等待阶段更新";
  const focusProgress = Math.round(focusJob.progress_pct);
  const symbol = String(focusJob.request_payload.symbol ?? "—");
  const interval = String(focusJob.request_payload.interval ?? "—");
  const strategy = String(focusJob.request_payload.strategy_kind ?? "—");
  const focusReportId = focusJob.reports?.[0]?.id ?? null;

  return (
    <div className="wb-focus-strip">
      <div className="wb-focus-strip-meta">
        <strong>
          焦点任务 #{focusJob.id}
          <StatusTag value={focusJob.status} label={backtestStatusLabel(focusJob.status)} />
        </strong>
        <span>
          {symbol} · {interval} · {strategyLabel(strategy)} · {formatRelativeTime(focusJob.submitted_at)}
        </span>
      </div>
      <div className="wb-focus-strip-progress">
        <div className="mr-progress-block">
          <div className="mr-progress-head">
            <span>{focusStage}</span>
            <strong>{focusProgress}%</strong>
          </div>
          <div className="mr-progress-bar">
            <span style={{ width: `${focusProgress}%` }} />
          </div>
        </div>
      </div>
      <div className="wb-focus-strip-actions">
        {focusReportId ? (
          <IntentLink href={`/reports/${focusReportId}`}>
            <Button size="small" type="primary" icon={<ArrowRightOutlined />}>查看结果</Button>
          </IntentLink>
        ) : (
          <IntentLink href="/backtests">
            <Button size="small" icon={<ClockCircleOutlined />}>任务页</Button>
          </IntentLink>
        )}
        <Button
          size="small"
          icon={<StopOutlined />}
          disabled={!["queued", "running"].includes(focusJob.status)}
          onClick={() => onCancelJob(focusJob.id)}
        >
          取消
        </Button>
        <Button
          size="small"
          icon={<PlayCircleOutlined />}
          disabled={!["failed", "cancelled"].includes(focusJob.status)}
          onClick={() => onRetryJob(focusJob.id)}
        >
          重跑
        </Button>
      </div>
    </div>
  );
}

// 显式声明一个 ReactNode 占位，避免外部使用者在未启用 refresh 的场景下遗漏属性。
export type { ReactNode };

// React.memo：父容器 DashboardView 持有 snapshotResource + 各种 useState
// + 消息 API context；9 个 props 中 6 个是数字 / 字符串 / null / Job
// 对象，3 个 callback 在父级 useCallback 稳定。prop 没变就跳过整个
// 函数体，避免本卡的 3 KPI + 焦点任务条整体 reconcile。
export const WorkbenchSummaryCard = memo(WorkbenchSummaryCardImpl);
// 同上：FocusJobStrip 是 WorkbenchSummaryCard 内部子组件，4 个 props
// (focusJob / activeJobCount / onCancelJob / onRetryJob) 都是稳定引用。
const FocusJobStrip = memo(FocusJobStripImpl);