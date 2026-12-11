"use client";

import { useRuntimeCapabilities } from "@/components/runtime-capabilities-context";

/**
 * 回测运行记录区。
 *
 * 替代原 BacktestRuntimeMonitor 的「焦点任务 + 2×2 泳道 + 底部表格」三段结构，
 * 改为：状态过滤 Tabs + 按状态分组卡片（活跃 / 失败 / 最近已完成）+ 焦点 banner +
 * 可展开完整表格；信息更紧凑、操作路径更统一。
 *
 * 业务规则：
 * - 按状态分组：活跃（queued / running / cancel_requested）、失败（failed / cancelled）、
 *   最近已完成（succeeded）。每组最多展示 2 条卡片；超出部分折叠到完整记录表格。
 * - 存在活跃任务时，section 顶部展示焦点 banner，提示当前进度最快的任务与取消入口。
 * - 过滤 Tabs 按状态聚合：全部 / 运行中 / 已完成 / 失败。分组卡片与过滤 Tabs 协同，
 *   切到"运行中"只展示活跃组；其他过滤项按状态过滤后再分组。
 * - 卡片提供查看结果、取消、重跑、删除等操作；取消/重跑按钮按状态禁用。
 * - 批量操作（一键重跑 / 一键取消 / 一键删除）置于 section body 第一行，
 *   与状态过滤 Tabs 分开，避免 header 信息拥挤。
 */

import { useMemo, useState, memo } from "react";
import {
  ArrowRightOutlined,
  DeleteOutlined,
  DownOutlined,
  PlayCircleOutlined,
  ReloadOutlined,
  RightOutlined,
  StopOutlined,
} from "@ant-design/icons";
import { Button, Empty, Popconfirm, Progress, Table } from "antd";
import { IntentLink } from "@/components/intent-link";
import type { BacktestJob } from "@/lib/api-types/research";
import { StatusTag } from "@/components/platform-ui";
import { backtestStatusLabel, formatDuration } from "@/lib/format-utils";
import { formatDateTime } from "@/lib/page-summary";

type JobFilter = "all" | "active" | "completed" | "failed";

const FILTER_OPTIONS: Array<{ key: JobFilter; label: string }> = [
  { key: "all", label: "全部" },
  { key: "active", label: "运行中" },
  { key: "completed", label: "已完成" },
  { key: "failed", label: "失败" },
];

const GROUP_LIMITS = { active: 2, failed: 2, recent: 2 } as const;

function isActiveJobStatus(status: string): boolean {
  return ["queued", "running", "cancel_requested"].includes(status);
}

function isFailedJobStatus(status: string): boolean {
  return ["failed", "cancelled"].includes(status);
}

function jobPrimaryAction(job: BacktestJob, reportsEnabled: boolean): { disabled: boolean; href: string | null; label: string } {
  const reportId = job.reports?.[0]?.id;
  if (!reportsEnabled && (reportId || job.status === "succeeded")) return { disabled: true, href: null, label: "已落库（报告中心未启用）" };
  if (reportId) return { disabled: false, href: `/reports/${reportId}`, label: "查看结果" };
  if (job.status === "succeeded") return { disabled: false, href: "/reports", label: "进入结果库" };
  if (job.status === "failed") return { disabled: true, href: null, label: "未生成结果" };
  if (job.status === "cancelled" || job.status === "cancel_requested") {
    return { disabled: true, href: null, label: "任务已取消" };
  }
  return { disabled: true, href: null, label: "等待结果生成" };
}

function backtestInputLabel(job: BacktestJob): string {
  const payload = job.request_payload ?? {};
  const mode = String(payload.backtest_mode ?? "strategy");
  if (mode === "signal") {
    return String(payload.signal_key ?? "信号回测");
  }
  return String(payload.strategy_kind ?? "—");
}

type Group = {
  key: "active" | "failed" | "recent";
  label: string;
  jobs: BacktestJob[];
  /** 全部命中数（用于"还有 N 条未展示"提示）。 */
  total: number;
};

type BacktestRecentJobsProps = {
  jobs: BacktestJob[];
  activeSummaryCount: number;
  bulkInFlight: "retry" | "cancel" | null;
  onCancelJob: (jobId: number) => void;
  onRetryJob: (jobId: number) => void;
  onDeleteJob: (jobId: number) => void;
  onDeleteAllJobs: () => void;
  onBulkRetry: () => void;
  onBulkCancel: () => void;
  /** 父组件传入的滚动容器 id，用于"去配置实验"按钮的锚点跳转。 */
  configAnchorId?: string;
};

export function BacktestRecentJobs({
  jobs,
  activeSummaryCount,
  bulkInFlight,
  onCancelJob,
  onRetryJob,
  onDeleteJob,
  onDeleteAllJobs,
  onBulkRetry,
  onBulkCancel,
  configAnchorId = "bt-config-anchor",
}: BacktestRecentJobsProps) {
  const [filter, setFilter] = useState<JobFilter>("all");
  const [expanded, setExpanded] = useState(false);

  // 按 id 倒序排列，最新任务在前
  const sortedJobs = useMemo(() => [...jobs].sort((a, b) => b.id - a.id), [jobs]);

  const filteredJobs = useMemo(() => {
    if (filter === "all") return sortedJobs;
    if (filter === "active") return sortedJobs.filter((item) => isActiveJobStatus(item.status));
    if (filter === "completed") return sortedJobs.filter((item) => item.status === "succeeded");
    return sortedJobs.filter((item) => isFailedJobStatus(item.status));
  }, [filter, sortedJobs]);

  // 单次遍历 derived：把"按状态分组 / 焦点任务 / 过滤 Tabs 计数"3 个 useMemo
  // 合并为一次 reduce。原本需要 8+ 次 filter 调用（3 个 useMemo 各跑 1~3 次
  // 过滤），现在只剩 1 次；sortedJobs 长度变化时才重新计算。
  const { groups, focusJob, statusCounts } = useMemo(() => {
    const active: BacktestJob[] = [];
    const failed: BacktestJob[] = [];
    const succeeded: BacktestJob[] = [];
    for (const item of sortedJobs) {
      if (isActiveJobStatus(item.status)) {
        active.push(item);
      } else if (item.status === "succeeded") {
        succeeded.push(item);
      } else if (isFailedJobStatus(item.status)) {
        failed.push(item);
      }
    }
    const groupList: Group[] = [
      { key: "active", label: "运行中", jobs: active.slice(0, GROUP_LIMITS.active), total: active.length },
      { key: "failed", label: "失败 / 已取消", jobs: failed.slice(0, GROUP_LIMITS.failed), total: failed.length },
      { key: "recent", label: "最近已完成", jobs: succeeded.slice(0, GROUP_LIMITS.recent), total: succeeded.length },
    ];
    return {
      groups: groupList,
      focusJob: active[0] ?? null,
      statusCounts: {
        all: sortedJobs.length,
        active: active.length,
        completed: succeeded.length,
        failed: failed.length,
      },
    };
  }, [sortedJobs]);

  // 焦点 banner 仅在没有任何过滤时才展示；过滤态下让 Tabs 自身负责聚焦。
  const visibleFocusJob = filter === "all" ? focusJob : null;

  const visibleGroups = useMemo(() => {
    if (filter === "active") return groups.filter((group) => group.key === "active");
    if (filter === "completed") return groups.filter((group) => group.key === "recent");
    if (filter === "failed") return groups.filter((group) => group.key === "failed");
    return groups;
  }, [filter, groups]);

  const hasAnyJob = jobs.length > 0;

  return (
    <section className="section-card bt-recent-jobs" aria-label="运行记录">
      <header className="bt-panel-head bt-recent-jobs-head">
        <div>
          <h2 className="bt-panel-title">运行记录</h2>
          <p className="bt-panel-subtitle">查看提交后的回测任务进度，按状态分组浏览并支持取消、重跑与删除。</p>
        </div>
        <div className="bt-recent-jobs-header-actions">
          <span className={`tag-pill${activeSummaryCount > 0 ? " tone-info" : ""}`}>
            {activeSummaryCount > 0 ? `${activeSummaryCount} 进行中` : "待开始"}
          </span>
        </div>
      </header>

      <div className="bt-panel-body">
        {visibleFocusJob ? <FocusBannerMemo job={visibleFocusJob} onCancelJob={onCancelJob} /> : null}

        <div className="bt-recent-jobs-toolbar">
          <div className="bt-job-filters" role="tablist" aria-label="任务状态过滤">
            {FILTER_OPTIONS.map((option) => {
              const isActive = option.key === filter;
              return (
                <button
                  key={option.key}
                  type="button"
                  role="tab"
                  aria-selected={isActive}
                  className={`bt-job-filter${isActive ? " is-active" : ""}`}
                  onClick={() => setFilter(option.key)}
                >
                  <span>{option.label}</span>
                  <small>{statusCounts[option.key]}</small>
                </button>
              );
            })}
          </div>
          {hasAnyJob ? (
            <div className="bt-recent-jobs-bulkbar" role="group" aria-label="批量操作">
              <Button
                size="small"
                icon={<ReloadOutlined />}
                loading={bulkInFlight === "retry"}
                onClick={onBulkRetry}
              >
                一键重跑
              </Button>
              <Button
                size="small"
                icon={<StopOutlined />}
                loading={bulkInFlight === "cancel"}
                onClick={onBulkCancel}
              >
                一键取消
              </Button>
              <Popconfirm
                title="一键全部删除任务"
                description="会删除全部回测任务；排队中、取消中或卡死任务也会被强制清理，关联报告会一并删除。"
                okText="全部删除"
                cancelText="取消"
                okButtonProps={{ danger: true }}
                onConfirm={onDeleteAllJobs}
              >
                <Button size="small" danger icon={<DeleteOutlined />}>一键删除</Button>
              </Popconfirm>
            </div>
          ) : null}
        </div>

        {hasAnyJob ? (
          <div className="bt-job-groups">
            {visibleGroups.map((group) => (
              <section key={group.key} className={`bt-job-group is-${group.key}`} aria-label={group.label}>
                <header className="bt-job-group-head">
                  <span className="bt-mini-kicker">{group.label}</span>
                  <span className="bt-job-group-count">{group.total}</span>
                </header>
                {group.jobs.length > 0 ? (
                  <div className="bt-job-cards">
                    {group.jobs.map((job) => (
                      <JobCardMemo
                        key={job.id}
                        job={job}
                        onCancelJob={onCancelJob}
                        onRetryJob={onRetryJob}
                        onDeleteJob={onDeleteJob}
                      />
                    ))}
                  </div>
                ) : (
                  <p className="bt-job-group-empty">{emptyGroupMessage(group.key)}</p>
                )}
              </section>
            ))}
          </div>
        ) : (
          <div className="bt-recent-jobs-empty">
            <Empty
              image={Empty.PRESENTED_IMAGE_SIMPLE}
              description={(
                <div className="bt-recent-jobs-empty-copy">
                  <strong>还没有回测任务</strong>
                  <span>提交后会在这里跟踪进度；可按状态过滤和分组浏览。</span>
                </div>
              )}
            />
            <a href={`#${configAnchorId}`} className="bt-recent-jobs-empty-cta">
              <Button type="primary" size="small" icon={<PlayCircleOutlined />}>去配置实验</Button>
            </a>
          </div>
        )}

        {hasAnyJob && filteredJobs.length > GROUP_LIMITS.active + GROUP_LIMITS.failed + GROUP_LIMITS.recent ? (
          <button
            type="button"
            className="bt-expand-table action-button-reset"
            onClick={() => setExpanded((value) => !value)}
          >
            {expanded ? <DownOutlined /> : <RightOutlined />}
            <span>{expanded ? "收起完整记录" : `展开完整记录（${filteredJobs.length} 条）`}</span>
          </button>
        ) : null}

        {expanded ? (
          <div className="bt-jobs-table-wrap" role="region" aria-label="完整运行记录表格" tabIndex={0}>
            <Table
              size="small"
              pagination={{ pageSize: 10 }}
              rowKey="id"
              dataSource={filteredJobs}
              columns={[
                { title: "任务 ID", dataIndex: "id", key: "id", render: (value: number) => `#${value}` },
                { title: "标的", key: "symbol", render: (_, record) => String(record.request_payload.symbol ?? "—") },
                { title: "周期", key: "interval", render: (_, record) => String(record.request_payload.interval ?? "—") },
                { title: "策略/信号", key: "input", render: (_, record) => backtestInputLabel(record) },
                {
                  title: "状态",
                  key: "status",
                  render: (_, record) => <StatusTag value={record.status} label={backtestStatusLabel(record.status)} />,
                },
                {
                  title: "进度",
                  key: "progress",
                  render: (_, record) => `${Math.round(record.progress_pct)}%`,
                },
                { title: "提交时间", key: "submitted", render: (_, record) => formatDateTime(record.submitted_at) },
                {
                  title: "操作",
                  key: "actions",
                  render: (_, record) => {
                    const isActive = isActiveJobStatus(record.status);
                    return (
                      <div className="bt-jobs-table-actions">
                        <Button
                          size="small"
                          icon={<StopOutlined />}
                          disabled={!["queued", "running"].includes(record.status)}
                          onClick={() => onCancelJob(record.id)}
                        >
                          取消
                        </Button>
                        <Button
                          size="small"
                          icon={<PlayCircleOutlined />}
                          disabled={!["failed", "cancelled"].includes(record.status)}
                          onClick={() => onRetryJob(record.id)}
                        >
                          重跑
                        </Button>
                        <Popconfirm
                          title={`${isActive ? "强制删除" : "删除"}任务 #${record.id}`}
                          description={isActive ? "该任务仍处于活跃状态，会强制清理。" : "会删除该任务及关联报告。"}
                          okText={isActive ? "强制删除" : "删除"}
                          cancelText="取消"
                          okButtonProps={{ danger: true }}
                          onConfirm={() => onDeleteJob(record.id)}
                        >
                          <Button size="small" danger icon={<DeleteOutlined />} aria-label={`删除任务 #${record.id}`}>删除</Button>
                        </Popconfirm>
                      </div>
                    );
                  },
                },
              ]}
            />
          </div>
        ) : null}
      </div>
    </section>
  );
}

function emptyGroupMessage(key: Group["key"]): string {
  if (key === "active") return "暂无运行中任务";
  if (key === "failed") return "暂无失败或已取消任务";
  return "暂无已完成任务";
}

type JobCardProps = {
  job: BacktestJob;
  onCancelJob: (jobId: number) => void;
  onRetryJob: (jobId: number) => void;
  onDeleteJob: (jobId: number) => void;
};

function JobCard({ job, onCancelJob, onRetryJob, onDeleteJob }: JobCardProps) {
  const progress = Math.round(job.progress_pct);
  const { isModuleEnabled } = useRuntimeCapabilities();
  const action = jobPrimaryAction(job, isModuleEnabled("reports"));
  const isActive = isActiveJobStatus(job.status);
  return (
    <article className={`bt-job-card is-${job.status}`}>
      <div className="bt-job-card-head">
        <div className="bt-job-card-title">
          <strong>任务 #{job.id}</strong>
          <span>
            {String(job.request_payload.symbol ?? "—")} · {String(job.request_payload.interval ?? "—")} · {backtestInputLabel(job)}
          </span>
        </div>
        <StatusTag value={job.status} label={backtestStatusLabel(job.status)} />
      </div>

      {job.error_message ? (
        <p className="bt-job-card-error">{job.error_message}</p>
      ) : null}

      <div className="bt-job-card-meta">
        <span>进度 {progress}%</span>
        <span>耗时 {formatDuration(job.runtime_details.elapsed_seconds)}</span>
        <span>提交 {formatDateTime(job.submitted_at)}</span>
      </div>

      {isActive ? (
        <div className="bt-job-card-progress">
          <Progress percent={progress} size="small" showInfo={false} />
        </div>
      ) : null}

      <div className="bt-job-card-actions">
        {action.href ? (
          <IntentLink href={action.href}>
            <Button size="small" type="primary" icon={<ArrowRightOutlined />}>{action.label}</Button>
          </IntentLink>
        ) : job.status === "succeeded" && !isModuleEnabled("reports") ? (
          <span>{action.label}</span>
        ) : (
          <Button size="small" disabled icon={<PlayCircleOutlined />}>{action.label}</Button>
        )}
        <Button
          size="small"
          icon={<StopOutlined />}
          disabled={!["queued", "running"].includes(job.status)}
          onClick={() => onCancelJob(job.id)}
        >
          取消
        </Button>
        <Button
          size="small"
          icon={<PlayCircleOutlined />}
          disabled={!["failed", "cancelled"].includes(job.status)}
          onClick={() => onRetryJob(job.id)}
        >
          重跑
        </Button>
        <Popconfirm
          title={`${isActive ? "强制删除" : "删除"}任务 #${job.id}`}
          description={
            isActive
              ? "该任务仍处于排队 / 取消中等活跃状态，会直接从数据库清理。"
              : "会删除该任务；若已生成报告，报告会一并删除。"
          }
          okText={isActive ? "强制删除" : "删除"}
          cancelText="取消"
          okButtonProps={{ danger: true }}
          onConfirm={() => onDeleteJob(job.id)}
        >
          <Button size="small" danger icon={<DeleteOutlined />} aria-label={`删除任务 #${job.id}`}>删除</Button>
        </Popconfirm>
      </div>
    </article>
  );
}

// JobCard 在父级 BacktestRecentJobs 的 filter / expanded state 变化时会
// 整体 reconcile，但 props (job + 父级 useCallback 稳定的 3 个 handler)
// 实际未变。包一层 React.memo 跳过子树的 reconcile，避免 Progress /
// Popconfirm / 多个 Button 重新构造。
const JobCardMemo = memo(JobCard);

type FocusBannerProps = {
  job: BacktestJob;
  onCancelJob: (jobId: number) => void;
};

function FocusBanner({ job, onCancelJob }: FocusBannerProps) {
  const { isModuleEnabled } = useRuntimeCapabilities();
  const progress = Math.round(job.progress_pct);
  const reportId = job.reports?.[0]?.id;
  return (
    <div className="bt-focus-banner" role="status" aria-label="焦点任务">
      <div className="bt-focus-banner-main">
        <div className="bt-focus-banner-head">
          <span className="bt-mini-kicker">焦点任务</span>
          <strong>焦点 #{job.id}</strong>
          <StatusTag value={job.status} label={backtestStatusLabel(job.status)} />
        </div>
        <div className="bt-focus-banner-meta">
          <span>{String(job.request_payload.symbol ?? "—")} · {String(job.request_payload.interval ?? "—")} · {backtestInputLabel(job)}</span>
          <span>耗时 {formatDuration(job.runtime_details.elapsed_seconds)}</span>
        </div>
        <div className="bt-focus-banner-progress">
          <Progress percent={progress} size="small" strokeColor="var(--brand)" />
        </div>
      </div>
      <div className="bt-focus-banner-actions">
        {reportId && isModuleEnabled("reports") ? (
          <IntentLink href={`/reports/${reportId}`}>
            <Button type="primary" size="small" icon={<ArrowRightOutlined />}>查看结果</Button>
          </IntentLink>
        ) : null}
        <Button
          size="small"
          icon={<StopOutlined />}
          disabled={!["queued", "running"].includes(job.status)}
          onClick={() => onCancelJob(job.id)}
        >
          取消任务
        </Button>
      </div>
    </div>
  );
}

// FocusBanner 与 JobCard 同样的模式：filter 切换时不应让 progress /
// 链接按钮重新构造。
const FocusBannerMemo = memo(FocusBanner);
