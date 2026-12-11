"use client";

/**
 * 行情同步历史侧栏版本。
 *
 * 与原 sync-recent-jobs.tsx 共用同一份元数据 + 操作回调，但视觉骨架压成单列
 * 紧凑样式：状态徽标 + 任务标题 + 一行小指标 + 删除按钮，方便在侧栏有限空间
 * 内呈现"最近 3 条 + 展开完整记录"两层交互。
 *
 * 与 FocusJobCard 联动：focusJobId 会在卡片上挂高亮，方便用户从同步历史里
 * 找到当前正在跑的同一条任务。
 *
 * 业务规则：
 * - 状态过滤 Tabs 与完整版一致：全部 / 运行中 / 已完成 / 失败。
 * - 删除、清空全部、重建覆盖摘要、打开诊断 4 类运维操作收口在 header。
 * - 展开完整记录时切换到完整版表格视图（直接复用现有 Table 渲染）。
 */

import { memo, useMemo, useState } from "react";
import {
  CaretRightOutlined,
  DeleteOutlined,
  DownOutlined,
  MedicineBoxOutlined,
  ReloadOutlined,
  RightOutlined,
  StopOutlined,
} from "@ant-design/icons";
import { Button, Popconfirm, Progress, Table } from "antd";
import type { MarketDataIngestionJob } from "@/lib/api-types/market-data";
import { StatusTag } from "@/components/platform-ui";
import {
  buildIngestionJobErrorMessage,
  buildJobLabel,
  buildRefreshJobSummary,
  groupJobsByParent,
  ingestionStatusLabel,
  isActiveIngestionJobStatus,
  isCompletedIngestionJobStatus,
  isMarketUniverseRefreshJob,
  type GroupedIngestionJob,
} from "@/components/market-data/market-data-shared";
import { formatDateTime } from "@/lib/page-summary";
import {
  formatJobProcessSkip,
  formatJobDuration,
  formatJobProgress,
  readJobCurrentSymbol,
  readJobProgressPercent,
} from "@/lib/format-utils";
import { ingestionJobTypeLabel } from "@/lib/platform-meta";

type JobFilter = "all" | "active" | "completed" | "failed";

const FILTER_OPTIONS: Array<{ key: JobFilter; label: string }> = [
  { key: "all", label: "全部" },
  { key: "active", label: "运行中" },
  { key: "completed", label: "已完成" },
  { key: "failed", label: "失败" },
];

type SyncRecentJobsSidebarProps = {
  id?: string;
  jobs: MarketDataIngestionJob[];
  activeJobCount: number;
  focusJobId: number | null;
  deletingIngestionJobs: boolean;
  onDeleteAllJobs: () => void;
  onCancelJob: (jobId: number) => void;
  onForceStopJob: (jobId: number) => void;
  onDeleteJob: (jobId: number) => void;
  onOpenDiagnostics: () => void;
  onRebuildCoverage: () => void;
};

export function SyncRecentJobsSidebarImpl({
  id,
  jobs,
  activeJobCount,
  focusJobId,
  deletingIngestionJobs,
  onDeleteAllJobs,
  onCancelJob,
  onForceStopJob,
  onDeleteJob,
  onOpenDiagnostics,
  onRebuildCoverage,
}: SyncRecentJobsSidebarProps) {
  const [filter, setFilter] = useState<JobFilter>("all");
  const [expanded, setExpanded] = useState(false);
  // 父任务展开状态：默认折叠，用户点开才看到子任务列表。
  const [expandedBatchIds, setExpandedBatchIds] = useState<Set<number>>(() => new Set());

  const sortedJobs = useMemo(() => [...jobs].sort((a, b) => b.id - a.id), [jobs]);
  const groupedJobs = useMemo(() => groupJobsByParent(sortedJobs), [sortedJobs]);

  const matchesFilter = useMemo(() => {
    return (status: string): boolean => {
      if (filter === "all") return true;
      if (filter === "active") return isActiveIngestionJobStatus(status);
      if (filter === "completed") return isCompletedIngestionJobStatus(status);
      return status === "failed" || status === "cancelled";
    };
  }, [filter]);

  const filteredGroups = useMemo(() => {
    if (filter === "all") return groupedJobs;
    return groupedJobs.filter((group) => {
      if (group.kind === "batch") {
        return matchesFilter(group.parent.status) || group.children.some((child) => matchesFilter(child.status));
      }
      return matchesFilter(group.job.status);
    });
  }, [filter, groupedJobs, matchesFilter]);

  const recentGroups = useMemo(() => filteredGroups.slice(0, 5), [filteredGroups]);

  // 把 active / completed / failed 三种状态计数合并到一次 for-of：
  // 原写法 3 个 .filter().length = 3 遍遍历 + 3 个临时数组；现在 1 遍循环 + 3 个计数器。
  const statusCounts = useMemo(() => {
    let active = 0;
    let completed = 0;
    let failed = 0;
    for (const item of sortedJobs) {
      if (isActiveIngestionJobStatus(item.status)) active += 1;
      else if (isCompletedIngestionJobStatus(item.status)) completed += 1;
      else if (item.status === "failed" || item.status === "cancelled") failed += 1;
    }
    return { all: sortedJobs.length, active, completed, failed };
  }, [sortedJobs]);

  const flatFilteredJobs = useMemo(() => {
    const collected: MarketDataIngestionJob[] = [];
    for (const group of filteredGroups) {
      if (group.kind === "batch") {
        collected.push(group.parent);
        for (const child of group.children) collected.push(child);
      } else {
        collected.push(group.job);
      }
    }
    return collected;
  }, [filteredGroups]);

  const hasAnyJob = jobs.length > 0;

  function toggleBatchExpanded(jobId: number) {
    setExpandedBatchIds((current) => {
      const next = new Set(current);
      if (next.has(jobId)) {
        next.delete(jobId);
      } else {
        next.add(jobId);
      }
      return next;
    });
  }

  function renderBatchGroup(group: Extract<GroupedIngestionJob, { kind: "batch" }>) {
    const parent = group.parent;
    const isFocus = parent.id === focusJobId;
    const isActiveJob = isActiveIngestionJobStatus(parent.status);
    const errorMessage = buildIngestionJobErrorMessage(parent);
    const isChildrenExpanded = expandedBatchIds.has(parent.id);
    const total = Number(parent.targets_total) || 0;
    // 优先用父任务 summary_json.symbols_total；同口径于 formatJobProgress 的父任务路径。
    const summary = parent.summary_json as { symbols_total?: number; symbols_processed?: number; progress_pct?: number };
    const summaryTotal = Number(summary.symbols_total ?? 0) || total;
    const summaryProcessed = Number(summary.symbols_processed ?? parent.targets_completed ?? 0);
    const percent = readJobProgressPercent(parent);
    const progressLabel = `${summaryProcessed} / ${summaryTotal || total || "?"}`;
    const currentSymbol = readJobCurrentSymbol(parent);

    return (
      <div
        key={`sidebar-batch:${parent.id}`}
        className={`mr-sidebar-job-row is-${parent.status}${isFocus ? " is-focus" : ""} is-batch-parent`}
      >
        <div className="mr-sidebar-job-row-head">
          <div className="mr-sidebar-job-row-title">
            <strong>#{parent.id}</strong>
            <span>
              {isMarketUniverseRefreshJob(parent)
                ? buildRefreshJobSummary(parent)
                : `${ingestionJobTypeLabel(parent.job_type)} · ${parent.target_symbol_set || buildJobLabel(parent)}`}
            </span>
          </div>
          <StatusTag value={parent.status} label={ingestionStatusLabel(parent.status)} />
        </div>

        {errorMessage ? <p className="mr-sidebar-job-row-error">{errorMessage}</p> : null}

        <div className="mr-sidebar-job-row-batch-progress">
          <div className="mr-sidebar-job-row-batch-summary">
            <span>已处理 {progressLabel}</span>
            <small>{percent}%</small>
          </div>
          <Progress percent={percent} size="small" status={isActiveJob ? "active" : "normal"} format={() => `${percent}%`} strokeColor="var(--brand)" />
        </div>

        <div className="mr-sidebar-job-row-meta">
          {currentSymbol ? <span>当前 {currentSymbol}</span> : null}
          <span>耗时 {formatJobDuration(parent)}</span>
          <span>子任务 {group.children.length} 个</span>
          <span>提交 {formatDateTime(parent.requested_at)}</span>
        </div>

        <div className="mr-sidebar-job-row-actions">
          <Button
            size="small"
            type="text"
            icon={isChildrenExpanded ? <DownOutlined /> : <CaretRightOutlined />}
            onClick={() => toggleBatchExpanded(parent.id)}
            aria-label={isChildrenExpanded ? `折叠子任务 #${parent.id}` : `展开 ${group.children.length} 个子任务`}
          >
            {isChildrenExpanded ? "折叠子任务" : `展开 ${group.children.length} 个子任务`}
          </Button>
          {isActiveJob ? (
            <>
              <Popconfirm
                title={`取消任务 #${parent.id}`}
                description="当前任务仍在执行，确认后会在安全检查点停止。"
                okText="取消任务"
                cancelText="返回"
                okButtonProps={{ danger: true }}
                onConfirm={() => onCancelJob(parent.id)}
              >
                <Button size="small" type="text" danger icon={<StopOutlined />}>取消</Button>
              </Popconfirm>
              <Popconfirm
                title={`强制停止任务 #${parent.id}`}
                description="会立即终止当前任务，并删除该任务及关联执行记录。"
                okText="强制停止"
                cancelText="返回"
                okButtonProps={{ danger: true }}
                onConfirm={() => onForceStopJob(parent.id)}
              >
                <Button size="small" type="text" danger icon={<DeleteOutlined />} aria-label={`强制停止任务 #${parent.id}`}>强制停止</Button>
              </Popconfirm>
            </>
          ) : (
            <Popconfirm
              title={`删除任务 #${parent.id}`}
              description="确认删除该导入任务记录吗？"
              okText="删除"
              cancelText="取消"
              okButtonProps={{ danger: true }}
              onConfirm={() => onDeleteJob(parent.id)}
            >
              <Button size="small" type="text" danger icon={<DeleteOutlined />}>删除</Button>
            </Popconfirm>
          )}
        </div>

        {isChildrenExpanded && group.children.length > 0 ? (
          <div className="mr-sidebar-job-row-children" role="list">
            {group.children.map((child) => (
              <div key={`sidebar-batch-child:${child.id}`} className="mr-sidebar-job-row-children-row" role="listitem">
                <strong>#{child.id}</strong>
                <span>
                  {child.target_symbol || buildJobLabel(child)}
                  {child.interval ? ` · ${child.interval}` : ""}
                </span>
                <StatusTag value={child.status} label={ingestionStatusLabel(child.status)} />
                {isActiveIngestionJobStatus(child.status) ? (
                  <Popconfirm
                    title={`强制停止任务 #${child.id}`}
                    description="会立即终止当前子任务，并删除该任务记录。"
                    okText="强制停止"
                    cancelText="返回"
                    okButtonProps={{ danger: true }}
                    onConfirm={() => onForceStopJob(child.id)}
                  >
                    <Button size="small" type="text" danger icon={<DeleteOutlined />} aria-label={`强制停止任务 #${child.id}`}>强制停止</Button>
                  </Popconfirm>
                ) : (
                  <Popconfirm
                    title={`删除任务 #${child.id}`}
                    description="确认删除该子任务记录吗？"
                    okText="删除"
                    cancelText="取消"
                    okButtonProps={{ danger: true }}
                    onConfirm={() => onDeleteJob(child.id)}
                  >
                    <Button size="small" type="text" danger icon={<DeleteOutlined />}>删除</Button>
                  </Popconfirm>
                )}
              </div>
            ))}
          </div>
        ) : null}
      </div>
    );
  }

  function renderStandaloneJob(group: Extract<GroupedIngestionJob, { kind: "standalone" }>) {
    const job = group.job;
    const isFocus = job.id === focusJobId;
    const isActiveJob = isActiveIngestionJobStatus(job.status);
    const errorMessage = buildIngestionJobErrorMessage(job);
    const percent = readJobProgressPercent(job);
    const currentSymbol = readJobCurrentSymbol(job);
    const skipLabel = formatJobProcessSkip(job);

    return (
      <div
        key={`sidebar-history:${job.id}`}
        className={`mr-sidebar-job-row is-${job.status}${isFocus ? " is-focus" : ""}`}
      >
        <div className="mr-sidebar-job-row-head">
          <div className="mr-sidebar-job-row-title">
            <strong>#{job.id}</strong>
            <span>
              {isMarketUniverseRefreshJob(job)
                ? buildRefreshJobSummary(job)
                : `${ingestionJobTypeLabel(job.job_type)} · ${job.target_symbol || buildJobLabel(job)}`}
            </span>
          </div>
          <StatusTag value={job.status} label={ingestionStatusLabel(job.status)} />
        </div>

        {errorMessage ? <p className="mr-sidebar-job-row-error">{errorMessage}</p> : null}

        {isActiveJob ? (
          <Progress percent={percent} size="small" status="active" format={() => `${percent}%`} strokeColor={isFocus ? "var(--brand)" : undefined} />
        ) : null}

        <div className="mr-sidebar-job-row-meta">
          <span>进度 {formatJobProgress(job)}</span>
          {skipLabel ? <span className="warning-value">{skipLabel}</span> : null}
          <span>耗时 {formatJobDuration(job)}</span>
          <span>{currentSymbol ? `当前 ${currentSymbol}` : formatDateTime(job.requested_at)}</span>
        </div>

        <div className="mr-sidebar-job-row-actions">
          {isActiveJob ? (
            <>
              <Popconfirm
                title={`取消任务 #${job.id}`}
                description="当前任务仍在执行，确认后会在安全检查点停止。"
                okText="取消任务"
                cancelText="返回"
                okButtonProps={{ danger: true }}
                onConfirm={() => onCancelJob(job.id)}
              >
                <Button size="small" type="text" danger icon={<StopOutlined />}>取消</Button>
              </Popconfirm>
              <Popconfirm
                title={`强制停止任务 #${job.id}`}
                description="会立即终止当前任务，并删除该任务及关联执行记录。"
                okText="强制停止"
                cancelText="返回"
                okButtonProps={{ danger: true }}
                onConfirm={() => onForceStopJob(job.id)}
              >
                <Button size="small" type="text" danger icon={<DeleteOutlined />} aria-label={`强制停止任务 #${job.id}`}>强制停止</Button>
              </Popconfirm>
            </>
          ) : (
            <Popconfirm
              title={`删除任务 #${job.id}`}
              description="确认删除该导入任务记录吗？"
              okText="删除"
              cancelText="取消"
              okButtonProps={{ danger: true }}
              onConfirm={() => onDeleteJob(job.id)}
            >
              <Button size="small" type="text" danger icon={<DeleteOutlined />}>删除</Button>
            </Popconfirm>
          )}
        </div>
      </div>
    );
  }

  return (
    <article id={id} className="mr-sidebar-jobs" aria-label="同步历史">
      <header className="mr-sidebar-jobs-head">
        <div>
          <strong>同步历史</strong>
          <span>
            {activeJobCount > 0 ? `${activeJobCount} 运行中` : "空闲"} · 累计 {sortedJobs.length.toLocaleString()} 条
          </span>
        </div>
        <div className="mr-sidebar-jobs-actions">
          <Button size="small" type="text" icon={<MedicineBoxOutlined />} onClick={onOpenDiagnostics} title="打开标的诊断" />
          <Button size="small" type="text" icon={<ReloadOutlined />} onClick={onRebuildCoverage} title="重建覆盖摘要" />
          {hasAnyJob ? (
            <Popconfirm
              title="一键全部删除导入任务"
              description="会删除当前页面可见的全部导入任务；排队中、执行中或取消中的任务也会被强制清理。"
              okText="全部删除"
              cancelText="取消"
              okButtonProps={{ danger: true }}
              onConfirm={onDeleteAllJobs}
            >
              <Button size="small" type="text" danger icon={<DeleteOutlined />} loading={deletingIngestionJobs} title="清空全部任务" />
            </Popconfirm>
          ) : null}
        </div>
      </header>

      <div className="mr-sidebar-jobs-filters" role="tablist" aria-label="同步任务状态过滤">
        {FILTER_OPTIONS.map((option) => {
          const isActive = option.key === filter;
          return (
            <button
              key={option.key}
              type="button"
              role="tab"
              aria-selected={isActive}
              className={`mr-sidebar-jobs-filter${isActive ? " is-active" : ""}`}
              onClick={() => setFilter(option.key)}
            >
              <span>{option.label}</span>
              <small>{statusCounts[option.key]}</small>
            </button>
          );
        })}
      </div>

      {recentGroups.length > 0 ? (
        <div className="mr-sidebar-jobs-list">
          {recentGroups.map((group) => group.kind === "batch" ? renderBatchGroup(group) : renderStandaloneJob(group))}
        </div>
      ) : (
        <div className="mr-sidebar-jobs-empty">
          <ReloadOutlined aria-hidden />
          <span>暂无同步任务，提交后会出现在这里。</span>
        </div>
      )}

      {filteredGroups.length > 5 ? (
        <button
          type="button"
          className="mr-sidebar-jobs-expand action-button-reset"
          onClick={() => setExpanded((value) => !value)}
        >
          {expanded ? <DownOutlined /> : <RightOutlined />}
          <span>{expanded ? "收起完整记录" : `展开完整记录（${flatFilteredJobs.length} 条）`}</span>
        </button>
      ) : null}

      {expanded ? (
        <div className="mr-sidebar-jobs-table">
          <Table
            size="small"
            pagination={{ pageSize: 10 }}
            rowKey="id"
            dataSource={flatFilteredJobs}
            columns={[
              { title: "ID", dataIndex: "id", key: "id", render: (value: number) => `#${value}` },
              {
                title: "任务",
                key: "label",
                render: (_, record) => (isMarketUniverseRefreshJob(record)
                  ? buildRefreshJobSummary(record)
                  : `${record.target_symbol || buildJobLabel(record)}`),
              },
              {
                title: "状态",
                key: "status",
                render: (_, record) => <StatusTag value={record.status} label={ingestionStatusLabel(record.status)} />,
              },
              {
                title: "进度",
                key: "progress",
                render: (_, record) => {
                  const skipLabel = formatJobProcessSkip(record);
                  return skipLabel ? `${formatJobProgress(record)} · ${skipLabel}` : formatJobProgress(record);
                },
              },
              { title: "提交时间", key: "submitted", render: (_, record) => formatDateTime(record.requested_at) },
              {
                title: "操作",
                key: "actions",
                render: (_, record) => {
                  const isActiveRow = isActiveIngestionJobStatus(record.status);
                  if (isActiveRow) {
                    return (
                      <Popconfirm
                        title={`强制停止任务 #${record.id}`}
                        description="会立即终止当前任务，并删除该任务及关联执行记录。"
                        okText="强制停止"
                        cancelText="返回"
                        okButtonProps={{ danger: true }}
                        onConfirm={() => onForceStopJob(record.id)}
                      >
                        <Button size="small" type="text" danger icon={<DeleteOutlined />} aria-label={`强制停止任务 #${record.id}`}>强制停止</Button>
                      </Popconfirm>
                    );
                  }
                  return (
                    <Popconfirm
                      title={`删除任务 #${record.id}`}
                      description="确认删除该导入任务记录吗？"
                      okText="删除"
                      cancelText="取消"
                      okButtonProps={{ danger: true }}
                      onConfirm={() => onDeleteJob(record.id)}
                    >
                      <Button size="small" type="text" danger icon={<DeleteOutlined />}>删除</Button>
                    </Popconfirm>
                  );
                },
              },
            ]}
          />
        </div>
      ) : null}
    </article>
  );
}

// React.memo：market-data-view 持有 30+ useState + 多个 useApiResource，
// 父级任何 setState（同步任务、复选框、KPI 摘要等）都会让这里重渲染。
// SyncRecentJobsSidebar 内部调 2 个 renderBatchGroup / renderStandaloneJob
// 闭包 + Table + 多 Button；父级把 6 个 callback 全部稳定下来后，
// 引用稳定的 props 不变就跳过整个函数体。
export const SyncRecentJobsSidebar = memo(SyncRecentJobsSidebarImpl);
