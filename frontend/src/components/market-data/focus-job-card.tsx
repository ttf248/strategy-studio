"use client";

/**
 * 行情数据页焦点任务高亮卡。
 *
 * 复刻 dashboard-view 中 FocusJobInline 的视觉骨架，让"我刚提交的同步跑到哪了"
 * 在市场数据页侧栏顶部一眼可读；与下方同步历史共享同一份 recentJobs 数据源，
 * 避免信息在两处重复。
 *
 * 业务规则：
 * - focusJob 不为空且状态活跃时：高亮进度条 + 取消/查看操作。
 * - 空闲时：显示"当前没有正在执行的任务，可以直接提交新同步"，避免空状态空白。
 */

import { ArrowDownOutlined, CheckCircleFilled, StopOutlined } from "@ant-design/icons";
import { Button, Popconfirm, Progress } from "antd";
import { memo, useCallback } from "react";
import type { MarketDataIngestionJob } from "@/lib/api-types/market-data";
import { StatusTag } from "@/components/platform-ui";
import { formatDateTime } from "@/lib/page-summary";
import { ingestionJobTypeLabel, marketCodeLabel } from "@/lib/platform-meta";
import {
  buildJobLabel,
  buildRefreshJobSummary,
  ingestionStatusLabel,
  isActiveIngestionJobStatus,
  isMarketUniverseRefreshJob,
  readPropagatedChipCount,
} from "@/components/market-data/market-data-shared";
import {
  formatJobProcessSkip,
  formatJobDuration,
  formatJobProgress,
  readJobProgressPercent,
  readJobCurrentSymbol,
} from "@/lib/format-utils";

type FocusJobCardProps = {
  job: MarketDataIngestionJob | null;
  // 取消活跃任务：调用 cancel 接口优雅停止
  onCancelJob: (jobId: number) => void;
  // 强制停止活跃任务：直接删除任务记录，worker 下次检查时立即终止
  onForceStopJob: (jobId: number) => void;
};

// 进度数值：与 sync-recent-jobs 共享同一组公式，避免焦点卡和历史卡数字打架。
function resolveJobProgress(job: MarketDataIngestionJob): {
  percent: number;
  text: string;
} {
  return { percent: readJobProgressPercent(job), text: formatJobProgress(job) };
}

// 焦点任务副标题：根据 job_type 决定怎么描述这条任务做什么，
// 让"挂载市场合约代码拉取"和"批量同步 NVDA 等 3 周期"读起来一目了然。
function resolveJobSubtitle(job: MarketDataIngestionJob): string {
  if (isMarketUniverseRefreshJob(job)) return buildRefreshJobSummary(job);
  const symbol = job.target_symbol?.trim();
  const interval = job.interval?.trim();
  if (symbol && interval) return `${symbol} · ${interval} · ${job.workflow_type === "pipeline" ? "多周期" : "单周期"}`;
  if (symbol) return symbol;
  if (interval) return interval;
  return buildJobLabel(job);
}

export function FocusJobCardImpl({ job, onCancelJob, onForceStopJob }: FocusJobCardProps) {
  // 同步历史侧栏挂的 id：market-data-view 给 SyncRecentJobsSidebar 加了
  // id="market-data-sync-history"，焦点卡的"查看历史"按钮直接 scrollIntoView，
  // 比 /market-data?focus=... 这种无意义的 query 跳转更实用。
  // useCallback 必须在 early return 之前调用，遵循 hooks 顺序规则。
  const scrollToSyncHistory = useCallback(() => {
    if (typeof document === "undefined") return;
    const target = document.getElementById("market-data-sync-history");
    target?.scrollIntoView({ behavior: "smooth", block: "start" });
  }, []);

  if (!job) {
    return (
      <article className="mr-focus-card is-empty" aria-label="焦点任务">
        <header className="mr-focus-card-head">
          <strong>焦点任务</strong>
          <span className="tag-pill tone-success">空闲</span>
        </header>
        <div className="mr-focus-card-empty">
          <CheckCircleFilled aria-hidden />
          <div>
            <strong>当前没有正在执行的任务</strong>
            <span>可以选择一个标的或市场，直接提交新的同步。</span>
          </div>
        </div>
      </article>
    );
  }

  const isActive = isActiveIngestionJobStatus(job.status);
  const { percent, text } = resolveJobProgress(job);
  const currentSymbol = readJobCurrentSymbol(job);
  const jobType = ingestionJobTypeLabel(job.job_type);
  const skipLabel = formatJobProcessSkip(job);
  const requestedMarket = typeof job.summary_json?.requested_market === "string"
    ? job.summary_json.requested_market.trim().toUpperCase()
    : "";
  // CN 码表刷新的中文名回写数：仅在任务类型是 market_universe_refresh 且
  // worker 跑完把 summary_json.propagated 写进来之后才有值。
  // 提早在 head 区域亮出来，让焦点卡的"已拉取 N 条"信息流更直接。
  const propagated = readPropagatedChipCount(job);

  return (
    <article className={`mr-focus-card${isActive ? " is-active" : ""}`} aria-label="焦点任务">
      <header className="mr-focus-card-head">
        <div>
          <strong>焦点任务 #{job.id}</strong>
          <span>
            {requestedMarket ? `${marketCodeLabel(requestedMarket)} · ` : ""}
            {jobType}
          </span>
        </div>
        <div className="mr-focus-card-head-right">
          {propagated > 0 ? (
            <span className="tag-pill tone-info" title="回写到 instruments.name 的中文名条数">
              回写 {propagated.toLocaleString()} 条
            </span>
          ) : null}
          <StatusTag value={job.status} label={ingestionStatusLabel(job.status)} />
        </div>
      </header>

      <p className="mr-focus-card-subtitle">{resolveJobSubtitle(job)}</p>

      <div className="mr-progress-block">
        <div className="mr-progress-head">
          <span>进度 {currentSymbol ? `当前 ${currentSymbol}` : "等待阶段更新"}</span>
          <strong>{percent}%</strong>
        </div>
        <Progress
          percent={percent}
          size="small"
          status={isActive ? "active" : percent === 100 ? "success" : "normal"}
          format={() => text}
          strokeColor={isActive ? "var(--brand)" : undefined}
        />
      </div>

      <div className="mr-focus-card-meta">
        <div className="mr-focus-card-meta-row">
          <span>耗时 {formatJobDuration(job)}</span>
          {skipLabel ? <span className="warning-value">{skipLabel}</span> : null}
        </div>
        <div className="mr-focus-card-meta-row">
          <span>提交 {formatDateTime(job.requested_at)}</span>
        </div>
      </div>

      <div className="mr-focus-card-actions">
        <Button
          size="small"
          icon={<ArrowDownOutlined />}
          onClick={scrollToSyncHistory}
          aria-label={`滚动到任务 #${job.id} 的同步历史`}
        >
          查看历史
        </Button>
        {isActive ? (
          <>
            <Popconfirm
              title={`取消任务 #${job.id}`}
              description="当前任务仍在执行，确认后会在安全检查点停止。"
              okText="取消任务"
              cancelText="返回"
              okButtonProps={{ danger: true }}
              onConfirm={() => onCancelJob(job.id)}
            >
              <Button
                size="small"
                icon={<StopOutlined />}
              >
                取消
              </Button>
            </Popconfirm>
            <Popconfirm
              title={`强制停止任务 #${job.id}`}
              description="会立即终止当前任务，并删除该任务及关联执行记录。"
              okText="强制停止"
              cancelText="返回"
              okButtonProps={{ danger: true }}
              onConfirm={() => onForceStopJob(job.id)}
            >
              <Button
                size="small"
                danger
                aria-label={`强制停止任务 #${job.id}`}
              >
                强制停止
              </Button>
            </Popconfirm>
          </>
        ) : null}
      </div>
    </article>
  );
}

// React.memo：market-data-view 持有 30+ useState + 多个 useApiResource，
// 父级任何 setState（同步任务、复选框、KPI 摘要等）都会让这里重渲染。
// FocusJobCard 内部调 8 个 build/format helper + Progress/Popconfirm 多个 Button
// 重型组件；3 个 props 引用稳定时跳过整个函数体，避免无谓的 reconcile。
export const FocusJobCard = memo(FocusJobCardImpl);

