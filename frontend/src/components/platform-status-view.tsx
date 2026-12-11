"use client";

import { useRuntimeCapabilities } from "@/components/runtime-capabilities-context";

import { renderAggregatedProcessGroup } from "@/components/platform/process-groups";

import { usePlatformWorkspace } from "@/components/platform/use-platform-workspace";

import { PlatformImage } from "@/components/platform/platform-image";

import { type OverviewCard, diagnosticTone, diagnosticStatusLabel } from "@/components/platform/status-model";

import { IntentLink } from "@/components/intent-link";

import { ClearOutlined, DatabaseOutlined, DownOutlined, DownloadOutlined, InfoCircleOutlined, PlusOutlined, ReloadOutlined, SafetyCertificateOutlined } from "@ant-design/icons";
import { Button, Dropdown, Empty, Modal, Skeleton, type MenuProps } from "antd";





import { InlineErrorBanner, PageErrorState } from "@/components/platform-ui";
import { PageHero } from "@/components/page-hero";
import { LogViewer } from "@/components/platform/log-viewer";
import { PlatformModeTabs, type PlatformMode } from "@/components/platform/platform-mode-tabs";
import { formatDateTime } from "@/lib/page-summary";
import { serviceOk, formatMetricNumber, formatPercentMetric, formatLatencyMs, formatSecondsMetric } from "@/lib/format-utils";

export function PlatformStatusView({ initialMode }: { initialMode?: PlatformMode } = {}) {
  const { capabilities, isModuleEnabled } = useRuntimeCapabilities();
  const backtestsEnabled = isModuleEnabled("backtests");
  const workerQueues = capabilities.workers.work_pool_queues;
  const {
    loading,
    status,
    contextHolder,
    loadError,
    refreshPlatform,
    platformMode,
    setPlatformMode,
    partialError,
    healthCheckInFlight,
    runHealthCheck,
    exportCurrentLogs,
    setQuickStartOpen,
    downloadIntegrityReport,
    runDatabaseCheck,
    showPlatformMetadata,
    handleCleanupAgedJobs,
    databaseCheckInFlight,
    metadataInFlight,
    integrityReportInFlight,
    cleanupInFlight,
    quickStartOpen,
    cleanupResultOpen,
    setCleanupResultOpen,
    cleanupResult,
    databaseCheckOpen,
    setDatabaseCheckOpen,
    databaseCheckPayload,
    healthCheckOpen,
    setHealthCheckOpen,
    healthCheckPayload,
    metadataOpen,
    setMetadataOpen,
    metadataPayload,
    processesResource,
    aggregatedProcessGroups,
    filteredLogEntries,
    logWindowLimit,
    logReturnedCount,
    logSourceCount,
    logSourceSummary,
    logLevel,
    logKeyword,
    autoScrollLogs,
    logModalOpen,
    logViewportRef,
    setLogLevel,
    setLogKeyword,
    setAutoScrollLogs,
    setLogModalOpen,
  } = usePlatformWorkspace({ initialMode });


  if (loading && !status) {
    return (
      <div className="page-stack platform-workbench">
        {contextHolder}
        {loadError ? <InlineErrorBanner message={loadError} onRetry={() => void refreshPlatform()} /> : null}
        <PageHero
          ariaLabel="维护状态总览"
          kicker="实时监控"
          title="运行维护"
          subtitle="集中看队列、服务、调度与日志，把系统异常先收敛到顶层摘要。"
          meta="平台状态加载中"
          className="page-hero--platform"
          actions={(
            <Button
              type="primary"
              icon={<ReloadOutlined />}
              loading
              aria-label="刷新任务状态"
              onClick={() => void refreshPlatform()}
            >
              刷新状态
            </Button>
          )}
        />
        <PlatformModeTabs value={platformMode} onChange={setPlatformMode} />
        <div className="section-card pf-state-skeleton">
          <Skeleton active paragraph={{ rows: 14 }} />
        </div>
      </div>
    );
  }

  if (!status) {
    return (
      <div className="page-stack platform-workbench">
        {contextHolder}
        <PageHero
          ariaLabel="维护状态总览"
          kicker="实时监控"
          title="运行维护"
          subtitle="集中看队列、服务、调度与日志，把系统异常先收敛到顶层摘要。"
          meta="平台状态暂不可用"
          className="page-hero--platform"
          actions={(
            <Button
              type="primary"
              icon={<ReloadOutlined />}
              aria-label="刷新任务状态"
              onClick={() => void refreshPlatform()}
            >
              重新加载
            </Button>
          )}
        />
        <PlatformModeTabs value={platformMode} onChange={setPlatformMode} />
        <PageErrorState title="系统状态页暂时不可用" description={loadError ?? "暂时无法读取平台状态"} onRetry={() => void refreshPlatform()} />
      </div>
    );
  }

  const queuedJobs = Number(status.queue.queued ?? 0);
  const runningJobs = Number(status.queue.running ?? 0);
  const cancelRequestedJobs = Number(status.queue.cancel_requested ?? 0);
  const failedJobs = Number(status.queue.failed ?? 0);
  const activeTaskCount = queuedJobs + runningJobs + cancelRequestedJobs;
  const heartbeats = status.heartbeats;
  const queueRuntime = status.queue_runtime;
  const completedToday = typeof queueRuntime?.completed_today === "number"
    ? queueRuntime.completed_today
    : 0;
  const frontendRuntime = status.frontend.runtime;
  const databaseRuntime = status.database.runtime;
  // 后端 database.size 提供的数据库大小（pg_database_size）
  const databaseSize: { size_bytes: number; size_mb: number | null; size_human: string } = (status.database as { size?: typeof databaseSize }).size ?? {
    size_bytes: 0,
    size_mb: null,
    size_human: "—",
  };
  const databaseSizeLabel = databaseSize.size_human;
  const dbPool = (status.database.pool ?? {}) as { pool_size?: number; max_overflow?: number };
  const dbPoolMax =
    typeof dbPool.pool_size === "number" && typeof dbPool.max_overflow === "number"
      ? dbPool.pool_size + dbPool.max_overflow
      : null;
  // 优先用 PostgreSQL 当前活跃连接数 + max_connections 给出真实"连接数 X/Y"，
  // 仅在后端没拿到这两个字段时回退到 SQLAlchemy 连接池配置 pool_size + max_overflow。
  const dbActiveConnections = typeof status.database.active_connections === "number" ? status.database.active_connections : null;
  const dbServerMax = typeof status.database.server_max_connections === "number" ? status.database.server_max_connections : null;
  const dbPoolValue = (() => {
    if (dbActiveConnections !== null && dbServerMax !== null) {
      return `${dbActiveConnections} / ${dbServerMax}`;
    }
    if (dbActiveConnections !== null && dbPoolMax !== null) {
      return `${dbActiveConnections} / ${dbPoolMax} (池)`;
    }
    if (typeof dbPool.pool_size === "number" && dbPoolMax !== null) {
      return `${dbPool.pool_size} / ${dbPoolMax}`;
    }
    return "待配置";
  })();
  // 后端 platform_metrics.fetch_runtime_metrics() 聚合的 60s 滑动窗口数据，
  // 用来填运维页"API 服务"卡的 RPS / 错误率 / P95 延时；窗口内无请求时退化为 0。
  const apiRuntime = status.api.runtime;
  const apiRps = apiRuntime ? apiRuntime.rps.toFixed(1) : "—";
  const apiP95 = apiRuntime && typeof apiRuntime.p95_duration_ms === "number"
    ? `${apiRuntime.p95_duration_ms.toFixed(0)} ms`
    : "—";
  const apiErrorRateValue = apiRuntime ? apiRuntime.error_rate_pct : 0;
  const apiErrorRate = `${apiErrorRateValue.toFixed(2)}%`;
  const apiErrorClass = apiErrorRateValue > 0 ? "negative-value" : "positive-value";

  const actionMenuItems: MenuProps["items"] = [
    { key: "quickstart", label: "新手引导", icon: <InfoCircleOutlined /> },
    { key: "integrity-report", label: "数据完整报告", icon: <InfoCircleOutlined /> },
    { type: "divider" },
    { key: "database-check", label: "运行数据库诊断", icon: <DatabaseOutlined /> },
    { key: "metadata", label: "查看数据源", icon: <InfoCircleOutlined /> },
    { type: "divider" },
    { key: "cleanup", label: "清理过期任务", icon: <ClearOutlined /> },
  ];

  const overviewCards: OverviewCard[] = [
    // 首屏固定为 4 张系统概览卡片：数据刷新 / API 服务 / 数据库 / 前端状态。
    // 这些卡是维护页首屏的关键健康信号，其余面板收敛到各一级模式内展示。
    {
      key: "queue",
      title: "数据刷新",
      icon: <PlatformImage src="/platform/card-queue.svg" />,
      statusLabel: "健康",
      statusTone: "tone-success",
      metrics: [
        { label: "等待中", value: queuedJobs.toLocaleString() },
        { label: "运行中", value: runningJobs.toLocaleString() },
        { label: "失败", value: failedJobs.toLocaleString(), valueClassName: failedJobs > 0 ? "negative-value" : "positive-value" },
        { label: "已完成", value: completedToday.toLocaleString(), valueClassName: "positive-value" },
      ],
      footer: `吞吐率 ${formatMetricNumber(queueRuntime?.throughput_per_minute, " jobs/min", 0)} · 延迟 ${formatSecondsMetric(queueRuntime?.latency_seconds ?? queueRuntime?.avg_wait_seconds)}`,
    },
    {
      key: "api",
      title: "API 服务",
      icon: <PlatformImage src="/platform/card-api.svg" />,
      statusLabel: serviceOk(status.api.status) ? "健康" : "异常",
      statusTone: serviceOk(status.api.status) ? "tone-success" : "tone-danger",
      metrics: [
        { label: "P95 延迟", value: formatLatencyMs(apiRuntime?.p95_duration_ms), valueClassName: "positive-value" },
        { label: "错误率", value: apiErrorRate, valueClassName: apiErrorClass },
        { label: "RPS", value: apiRps },
      ],
      footer: apiRuntime
        ? `可用性 ${formatPercentMetric(apiRuntime.availability_pct ?? (serviceOk(status.api.status) ? 100 : 0), 2)} · P95 ${apiP95}`
        : `可用性 ${serviceOk(status.api.status) ? "在线" : "离线"}`,
    },
    {
      key: "database",
      title: "数据库",
      icon: <PlatformImage src="/platform/card-database.svg" />,
      statusLabel: serviceOk(status.database.status) ? "健康" : "异常",
      statusTone: serviceOk(status.database.status) ? "tone-success" : "tone-danger",
      metrics: [
        { label: "连接数", value: dbPoolValue },
        { label: "慢查询", value: String(databaseRuntime?.slow_queries ?? "—"), valueClassName: (databaseRuntime?.slow_queries ?? 0) > 0 ? "warning-value" : "positive-value" },
        { label: "复制延迟", value: formatSecondsMetric(databaseRuntime?.replication_lag_seconds) },
      ],
      footer: `可用性 ${formatPercentMetric(databaseRuntime?.availability_pct ?? (serviceOk(status.database.status) ? 100 : 0), 2)} · 数据大小 ${databaseSizeLabel}`,
    },
    {
      key: "frontend",
      title: "前端状态",
      icon: <PlatformImage src="/platform/card-frontend.svg" />,
      statusLabel: serviceOk(status.frontend.status) ? "健康" : "异常",
      statusTone: serviceOk(status.frontend.status) ? "tone-success" : "tone-danger",
      metrics: [
        { label: "响应时间", value: formatLatencyMs(frontendRuntime?.response_time_ms), valueClassName: "positive-value" },
        { label: "错误率", value: formatPercentMetric(frontendRuntime?.error_rate_pct), valueClassName: (frontendRuntime?.error_rate_pct ?? 0) > 0 ? "negative-value" : "positive-value" },
        { label: "可用性", value: formatPercentMetric(frontendRuntime?.availability_pct ?? (serviceOk(status.frontend.status) ? 100 : 0), 2), valueClassName: "positive-value" },
      ],
      footer: `CDN 命中率 ${formatPercentMetric(frontendRuntime?.cdn_hit_rate_pct, 1)}`,
    },
  ];

  // 全局状态条：5 个 Tab 共享同一份"运维状态"摘要，渲染在 PageHero 与
  // PlatformModeTabs 之间，永远可见。原本只挂在 overview 模式
  // PageHero.side 的 serviceSummarySide 会让 hero 高度随 tab 跳变；
  // 抽出到独立位置后，5 个 tab 的 PageHero 都是稳定的 1-col 布局，
  // 跳变只来自各 tab 中间内容（这是 tab 的本质属性，按方案接受）。
  //
  // 内容来源：原 serviceSummarySide 的 3 health pills + 4 metrics，
  // 动作按钮（导出日志 + 更多运维操作 Dropdown）下移到 PageHero.actions，
  // 让 PageHero 拿到完整操作集。
  //
  // 视觉布局：横向 status bar（运维状态 + 3 health pills + 4 metrics），
  // 把原本 inline 写在 section 上的 flexDirection/flexWrap/alignItems/gap
  // 抽到 .is-row modifier（定义在 page-platform.css），后续若其他页面
  // 想复用同一套"把 .page-hero-side-card 从 column 翻成 row"布局，
  // 直接挂 .is-row 即可，不必再复制一遍内联样式。
  const globalStatusStrip = (
    <section
      className="page-hero-side-card is-row"
      aria-label="运维状态总览"
    >
      <div className="page-hero-side-head is-fixed">
        <div className="page-hero-side-copy">
          <span>服务摘要</span>
          <strong>{activeTaskCount > 0 ? "运行中" : "稳定"}</strong>
          <p>后端各服务按需启动，常驻 WorkPool 由 platform serve 维护</p>
        </div>
      </div>
      <div className="pf-hero-pills is-fixed">
        <span className={`tag-pill ${serviceOk(status.api.status) ? "tone-success" : "tone-danger"}`}>
          API {serviceOk(status.api.status) ? "健康" : "异常"}
        </span>
        <span className={`tag-pill ${serviceOk(status.database.status) ? "tone-success" : "tone-danger"}`}>
          数据库 {serviceOk(status.database.status) ? "已连接" : "异常"}
        </span>
        <span className={`tag-pill ${serviceOk(status.frontend.status) ? "tone-success" : "tone-danger"}`}>
          前端 {serviceOk(status.frontend.status) ? "在线" : "不可达"}
        </span>
      </div>
      <div
        className="page-hero-side-metrics is-row-metrics"
      >
        <div>
          <span>活跃任务</span>
          <strong>{activeTaskCount}</strong>
        </div>
        <div>
          <span>在线 Worker</span>
          <strong>{heartbeats.filter((h) => h.service_name === "worker" && (h.age_seconds ?? 0) <= 60).length}</strong>
        </div>
      </div>
    </section>
  );

  return (
    <div className="page-stack platform-workbench">
      {contextHolder}
      {partialError ? <InlineErrorBanner message={partialError} onRetry={() => void refreshPlatform()} /> : null}

      <PageHero
        ariaLabel="维护状态总览"
        kicker="实时监控"
        title="运行维护"
        subtitle="集中看队列、服务、调度与日志，把系统异常先收敛到顶层摘要。"
        meta={backtestsEnabled ? `活跃回测任务 ${activeTaskCount} 个` : capabilities.profile_label}
        className="page-hero--platform"
        actions={(
          <>
            <Button
              type="primary"
              icon={<ReloadOutlined />}
              loading={loading}
              aria-label="刷新任务状态"
              onClick={() => void refreshPlatform()}
            >
              刷新状态
            </Button>
            {backtestsEnabled && <IntentLink href="/backtests">
              <Button icon={<PlusOutlined />}>新建任务</Button>
            </IntentLink>}
            <Button
              icon={<SafetyCertificateOutlined />}
              loading={healthCheckInFlight}
              onClick={() => void runHealthCheck()}
            >
              系统自检
            </Button>
            <Button
              icon={<DownloadOutlined />}
              onClick={() => void exportCurrentLogs()}
            >
              导出日志
            </Button>
            <Dropdown
              menu={{
                items: actionMenuItems,
                onClick: ({ key }) => {
                  if (key === "quickstart") setQuickStartOpen(true);
                  if (key === "integrity-report") void downloadIntegrityReport();
                  if (key === "database-check") void runDatabaseCheck();
                  if (key === "metadata") void showPlatformMetadata();
                  if (key === "cleanup") void handleCleanupAgedJobs();
                },
              }}
              trigger={["click"]}
            >
              <Button
                icon={<DownOutlined />}
                loading={databaseCheckInFlight || metadataInFlight || integrityReportInFlight || cleanupInFlight}
                aria-label="更多运维操作"
              />

      <section className="section-card module-status-card" aria-label="已装载模块">
        <h2>已装载模块</h2>
        <div>{capabilities.enabled_modules.map((id) => (
          <span key={id} className="tag-pill tone-info">{capabilities.modules[id]?.name ?? id}</span>
        ))}</div>
        <div>
          {([
            ["行情同步", workerQueues.includes("market_data")],
            ["策略回测", workerQueues.includes("backtest")],
            ["股票池定投", capabilities.workers.dca_pool_worker],
          ] as const).map(([label, enabled]) => (
            <span key={label} className={`tag-pill ${enabled ? "tone-success" : "tone-neutral"}`}>
              {label} · {enabled ? "已启用" : "未装载（按需关闭）"}
            </span>
          ))}
        </div>
      </section>
            </Dropdown>
          </>
        )}
      />

      {globalStatusStrip}

      <PlatformModeTabs value={platformMode} onChange={setPlatformMode} />

      <Modal
        title="新手引导 · 运维页速览"
        open={quickStartOpen}
        onCancel={() => setQuickStartOpen(false)}
        footer={[
          <Button key="close" type="primary" onClick={() => setQuickStartOpen(false)}>
            开始巡检
          </Button>,
        ]}
        width={640}
      >
        <div className="pf-quickstart">
          <p>
            <strong>运行维护</strong> 页面汇总队列、服务、数据库、调度与日志五类健康度。
            顶部 Tabs 把内容收敛到「概览 / 服务进程 / 运行日志 / 诊断工具」四个模式，
            先在概览看关键信号，再按需下钻到对应模式。
          </p>
          <ol className="pf-quickstart-list">
            <li>
              <strong>概览</strong>
              ：首屏 4 张系统概览卡片，依次看数据刷新、API 服务、数据库、前端状态。
            </li>
            <li>
              <strong>调度计划</strong>
              ：查看全部同步计划、执行状态与最近运行，可手动触发单条或全部计划。
            </li>
            <li>
              <strong>服务进程</strong>
              ：全宽展示所有服务进程与 CPU / 内存 / 运行时长。
            </li>
            <li>
              <strong>运行日志</strong>
              ：实时查看 INFO / WARN / ERROR 日志，运维定位最近一次失败的第一现场。
            </li>
            <li>
              <strong>诊断工具</strong>
              ：数据库诊断、系统自检、数据清理、同步重启、数据源元数据、完整性报告。
            </li>
          </ol>
          <p className="pf-quickstart-tip">
            遇到异常时，先看概览顶部 pill 是否有「异常 / 不可达」标记，再逐张卡片定位，再下钻到日志或诊断工具。
          </p>
        </div>
      </Modal>

      <Modal
        title="清理过期任务"
        open={cleanupResultOpen}
        onCancel={() => setCleanupResultOpen(false)}
        footer={[
          <Button key="close" onClick={() => setCleanupResultOpen(false)}>
            关闭
          </Button>,
        ]}
        width={680}
      >
        {cleanupResult ? (
          <div className="pf-cleanup-modal">
            <div className="pf-diagnostic-summary">
              <div>
                <span>保留窗口</span>
                <strong>{cleanupResult.older_than_days} 天</strong>
              </div>
              <div>
                <span>任务记录</span>
                <strong>{cleanupResult.summary?.deleted_jobs ?? cleanupResult.deleted_backtest_jobs + cleanupResult.deleted_ingestion_jobs}</strong>
              </div>
              <div>
                <span>导出记录</span>
                <strong>{cleanupResult.deleted_export_records}</strong>
              </div>
              <div>
                <span>落盘文件</span>
                <strong>{cleanupResult.summary?.deleted_files ?? cleanupResult.deleted_files.length}</strong>
              </div>
            </div>
            <div className="pf-cleanup-detail">
              <div>
                <span>截止时间</span>
                <strong>{formatDateTime(cleanupResult.cutoff_at)}</strong>
              </div>
              <div>
                <span>回测终态</span>
                <strong>{cleanupResult.scope?.terminal_backtest_statuses.join(" / ") || "—"}</strong>
              </div>
              <div>
                <span>导入终态</span>
                <strong>{cleanupResult.scope?.terminal_ingestion_statuses.join(" / ") || "—"}</strong>
              </div>
              <div>
                <span>导出文件</span>
                <strong>{cleanupResult.scope?.includes_report_exports ? "已纳入" : "未纳入"}</strong>
              </div>
            </div>
          </div>
        ) : (
          <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无清理结果" />
        )}
      </Modal>

      <Modal
        title="数据库诊断"
        open={databaseCheckOpen}
        onCancel={() => setDatabaseCheckOpen(false)}
        footer={[
          <Button key="close" onClick={() => setDatabaseCheckOpen(false)}>
            关闭
          </Button>,
        ]}
        width={720}
      >
        {databaseCheckPayload ? (
          <div className="pf-diagnostic-modal">
            <div className="pf-diagnostic-summary">
              <div>
                <span>状态</span>
                <strong className={databaseCheckPayload.status === "ok" ? "positive-value" : "negative-value"}>
                  {databaseCheckPayload.status === "ok" ? "可用" : "异常"}
                </strong>
              </div>
              <div>
                <span>检查项</span>
                <strong>
                  {databaseCheckPayload.summary?.ok ?? 0}/{databaseCheckPayload.summary?.total ?? databaseCheckPayload.checks?.length ?? 0}
                </strong>
              </div>
              <div>
                <span>连接数</span>
                <strong>{databaseCheckPayload.active_connections ?? "—"} / {databaseCheckPayload.server_max_connections ?? "—"}</strong>
              </div>
              <div>
                <span>表数量</span>
                <strong>{databaseCheckPayload.table_count ?? "—"}</strong>
              </div>
            </div>

            <div className="pf-diagnostic-checks">
              {(databaseCheckPayload.checks ?? []).map((check) => (
                <div key={check.key} className="pf-diagnostic-check">
                  <span className={`pf-process-dot-status ${diagnosticTone(check.status)}`}>
                    <i aria-hidden="true" />
                    {diagnosticStatusLabel(check.status)}
                  </span>
                  <strong>{check.label}</strong>
                  <small>{check.detail}</small>
                </div>
              ))}
            </div>

            <div className="pf-diagnostic-facts">
              <div>
                <span>目标库</span>
                <strong>{databaseCheckPayload.current_database || databaseCheckPayload.configured_database || "—"}</strong>
              </div>
              <div>
                <span>迁移版本</span>
                <strong>{databaseCheckPayload.alembic_revision ?? "—"}</strong>
              </div>
              <div>
                <span>代码头版本</span>
                <strong>{databaseCheckPayload.alembic_head ?? "—"}</strong>
              </div>
              <div>
                <span>连接串</span>
                <strong>{databaseCheckPayload.url ?? "—"}</strong>
              </div>
            </div>

            {databaseCheckPayload.error ? (
              <div className="pf-diagnostic-error">
                <strong>{databaseCheckPayload.failure_stage ?? "diagnostic_error"}</strong>
                <span>{databaseCheckPayload.error}</span>
              </div>
            ) : null}
          </div>
        ) : (
          <span className="tag-pill">暂无诊断结果</span>
        )}
      </Modal>

      <Modal
        title="系统自检"
        open={healthCheckOpen}
        onCancel={() => setHealthCheckOpen(false)}
        footer={[
          <Button key="refresh" icon={<ReloadOutlined />} loading={healthCheckInFlight} onClick={() => void runHealthCheck()}>
            重新检查
          </Button>,
          <Button key="close" type="primary" onClick={() => setHealthCheckOpen(false)}>
            关闭
          </Button>,
        ]}
        width={720}
      >
        {healthCheckPayload ? (
          <div className="pf-diagnostic-modal">
            <div className="pf-diagnostic-summary">
              <div>
                <span>总体状态</span>
                <strong className={healthCheckPayload.status === "ok" ? "positive-value" : healthCheckPayload.status === "warning" ? "warning-value" : "negative-value"}>
                  {healthCheckPayload.status === "ok" ? "健康" : healthCheckPayload.status === "warning" ? "告警" : "异常"}
                </strong>
              </div>
              <div>
                <span>检查项</span>
                <strong>{healthCheckPayload.summary.ok} / {healthCheckPayload.summary.total}</strong>
              </div>
              <div>
                <span>告警</span>
                <strong className={healthCheckPayload.summary.warning > 0 ? "warning-value" : "positive-value"}>{healthCheckPayload.summary.warning}</strong>
              </div>
              <div>
                <span>异常</span>
                <strong className={healthCheckPayload.summary.error > 0 ? "negative-value" : "positive-value"}>{healthCheckPayload.summary.error}</strong>
              </div>
            </div>

            <div className="pf-diagnostic-checks">
              {healthCheckPayload.checks.map((check) => (
                <div key={check.key} className="pf-diagnostic-check">
                  <span className={`pf-process-dot-status ${diagnosticTone(check.status)}`}>
                    <i aria-hidden="true" />
                    {diagnosticStatusLabel(check.status)}
                  </span>
                  <strong>{check.label}</strong>
                  <small>{check.detail}</small>
                </div>
              ))}
            </div>

            <div className="pf-diagnostic-facts">
              <div>
                <span>检查时间</span>
                <strong>{formatDateTime(healthCheckPayload.checked_at)}</strong>
              </div>
            </div>
          </div>
        ) : (
          <span className="tag-pill">暂无自检结果</span>
        )}
      </Modal>

      <Modal
        title="平台数据源"
        open={metadataOpen}
        onCancel={() => setMetadataOpen(false)}
        footer={[
          <Button key="close" onClick={() => setMetadataOpen(false)}>
            关闭
          </Button>,
        ]}
        width={760}
      >
        {metadataPayload ? (
          <div className="pf-metadata-modal">
            <section>
              <h4>行情数据源</h4>
              <div className="pf-metadata-grid">
                {(metadataPayload.market_data?.sources ?? []).map((source) => (
                  <article key={source.key} className="pf-metadata-item">
                    <strong>{source.label}</strong>
                    <span>{source.description ?? "行情同步数据源"}</span>
                    <small>周期：{source.intervals?.join(" / ") || "—"}</small>
                  </article>
                ))}
              </div>
            </section>

            <section>
              <h4>宏观数据源</h4>
              <div className="pf-metadata-grid">
                {(metadataPayload.macro_data?.sources ?? []).map((source) => (
                  <article key={source.key} className="pf-metadata-item">
                    <strong>{source.label}</strong>
                    <span>{source.series?.map((item) => item.code).join(" / ") || "—"}</span>
                    <small>{source.series?.length ?? 0} 条序列</small>
                  </article>
                ))}
              </div>
            </section>

            <section>
              <h4>服务角色</h4>
              <div className="pf-metadata-list">
                {(metadataPayload.services ?? []).map((service) => (
                  <div key={service.key} className="pf-metadata-row">
                    <strong>{service.label}</strong>
                    <span>{service.role}</span>
                    <small>{service.description}</small>
                  </div>
                ))}
              </div>
            </section>
          </div>
        ) : (
          <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无平台元信息" />
        )}
      </Modal>

      {platformMode === "overview" ? (
        <section className="pf-overview-grid" aria-label="系统概览卡片">
          {overviewCards.map((card) => (
            <article key={card.key} className="pf-overview-card">
              <div className="pf-overview-head">
                <div className="pf-overview-title-wrap">
                  <span className="pf-overview-icon">{card.icon}</span>
                  <strong>{card.title}</strong>
                </div>
                <span className={`tag-pill ${card.statusTone}`}>{card.statusLabel}</span>
              </div>
              <div className={`pf-overview-metrics${card.metrics.length === 2 ? " is-two-cols" : ""}`}>
                {card.metrics.map((metric) => (
                  <div key={`${card.key}:${metric.label}`} className="pf-overview-metric">
                    <span>{metric.label}</span>
                    <strong className={metric.valueClassName}>{metric.value}</strong>
                  </div>
                ))}
              </div>
              <div className="pf-overview-footer">
                {typeof card.footer === "string" ? (
                  <>
                    <span>{card.footer}</span>
                    <i className="pf-overview-footer-dot" aria-hidden="true" />
                  </>
                ) : (
                  card.footer
                )}
              </div>
            </article>
          ))}
        </section>
      ) : null}

      {platformMode === "processes" ? (
        <section className="pf-process-panel" aria-label="服务进程">
          <header className="pf-section-head">
            <div>
              <span className="pf-section-kicker">Processes</span>
              <h2>服务进程</h2>
              <p>按服务角色聚合本机进程，CPU 取峰值，内存按实例合计。</p>
            </div>
            <Button loading={processesResource.validating} onClick={() => void processesResource.refresh()}>
              刷新进程
            </Button>
          </header>
          <div className="pf-process-list" aria-label="全部服务进程列表">
            {aggregatedProcessGroups.length > 0 ? (
              aggregatedProcessGroups.map((group) => renderAggregatedProcessGroup(group))
            ) : (
              <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无服务进程数据" />
            )}
          </div>
        </section>
      ) : null}

      {platformMode === "logs" ? (
        <LogViewer
          filteredLogEntries={filteredLogEntries}
          logWindowLimit={logWindowLimit}
          logReturnedCount={logReturnedCount}
          logSourceCount={logSourceCount}
          logSourceSummary={logSourceSummary}
          logLevel={logLevel}
          logKeyword={logKeyword}
          autoScrollLogs={autoScrollLogs}
          logModalOpen={logModalOpen}
          logViewportRef={logViewportRef}
          onLogLevelChange={setLogLevel}
          onLogKeywordChange={setLogKeyword}
          onAutoScrollToggle={() => setAutoScrollLogs((value) => !value)}
          onLogModalOpenChange={setLogModalOpen}
          onExportLogs={() => void exportCurrentLogs()}
        />
      ) : null}

      {platformMode === "diagnostics" ? (
        <section className="pf-diagnostic-grid" aria-label="诊断工具">
          <article className="pf-diagnostic-card">
            <header className="pf-diagnostic-card-head">
              <DatabaseOutlined />
              <div>
                <strong>数据库诊断</strong>
                <span>连接池占用、慢查询、复制延迟、迁移版本</span>
              </div>
            </header>
            {databaseCheckPayload ? (
              <div className="pf-diagnostic-card-summary">
                <div>
                  <span>总体状态</span>
                  <strong className={databaseCheckPayload.status === "ok" ? "positive-value" : "negative-value"}>
                    {databaseCheckPayload.status === "ok" ? "健康" : "异常"}
                  </strong>
                </div>
                <div>
                  <span>迁移版本</span>
                  <strong>{databaseCheckPayload.migration_state ?? "—"}</strong>
                </div>
                <div>
                  <span>连接数</span>
                  <strong>{databaseCheckPayload.active_connections ?? 0} / {databaseCheckPayload.server_max_connections ?? "—"}</strong>
                </div>
              </div>
            ) : (
              <span className="tag-pill">尚未运行诊断</span>
            )}
            <div className="pf-diagnostic-card-actions">
              <Button loading={databaseCheckInFlight} onClick={() => void runDatabaseCheck()}>
                {databaseCheckPayload ? "重新诊断" : "运行诊断"}
              </Button>
              <Button disabled={!databaseCheckPayload} onClick={() => setDatabaseCheckOpen(true)}>
                查看详情
              </Button>
            </div>
          </article>

          <article className="pf-diagnostic-card">
            <header className="pf-diagnostic-card-head">
              <SafetyCertificateOutlined />
              <div>
                <strong>系统自检</strong>
                <span>一键检查 API / 前端 / 数据库 / 队列 / Worker 健康度</span>
              </div>
            </header>
            {healthCheckPayload ? (
              <div className="pf-diagnostic-card-summary">
                <div>
                  <span>总体状态</span>
                  <strong className={healthCheckPayload.status === "ok" ? "positive-value" : healthCheckPayload.status === "warning" ? "warning-value" : "negative-value"}>
                    {healthCheckPayload.status === "ok" ? "健康" : healthCheckPayload.status === "warning" ? "告警" : "异常"}
                  </strong>
                </div>
                <div>
                  <span>检查项</span>
                  <strong>{healthCheckPayload.summary.ok} / {healthCheckPayload.summary.total}</strong>
                </div>
                <div>
                  <span>告警</span>
                  <strong className={healthCheckPayload.summary.warning > 0 ? "warning-value" : "positive-value"}>{healthCheckPayload.summary.warning}</strong>
                </div>
                <div>
                  <span>异常</span>
                  <strong className={healthCheckPayload.summary.error > 0 ? "negative-value" : "positive-value"}>{healthCheckPayload.summary.error}</strong>
                </div>
              </div>
            ) : (
              <span className="tag-pill">尚未运行自检</span>
            )}
            <div className="pf-diagnostic-card-actions">
              <Button loading={healthCheckInFlight} onClick={() => void runHealthCheck()}>
                {healthCheckPayload ? "重新自检" : "运行自检"}
              </Button>
              <Button disabled={!healthCheckPayload} onClick={() => setHealthCheckOpen(true)}>
                查看详情
              </Button>
            </div>
          </article>

          <article className="pf-diagnostic-card">
            <header className="pf-diagnostic-card-head">
              <ClearOutlined />
              <div>
                <strong>清理过期任务</strong>
                <span>清理 90 天前的终态回测 / 导入任务与导出记录</span>
              </div>
            </header>
            {cleanupResult ? (
              <div className="pf-diagnostic-card-summary">
                <div>
                  <span>保留窗口</span>
                  <strong>{cleanupResult.older_than_days} 天</strong>
                </div>
                <div>
                  <span>任务记录</span>
                  <strong>{cleanupResult.summary?.deleted_jobs ?? cleanupResult.deleted_backtest_jobs + cleanupResult.deleted_ingestion_jobs}</strong>
                </div>
                <div>
                  <span>导出记录</span>
                  <strong>{cleanupResult.deleted_export_records}</strong>
                </div>
                <div>
                  <span>落盘文件</span>
                  <strong>{cleanupResult.summary?.deleted_files ?? cleanupResult.deleted_files.length}</strong>
                </div>
              </div>
            ) : (
              <span className="tag-pill">尚未执行清理</span>
            )}
            <div className="pf-diagnostic-card-actions">
              <Button loading={cleanupInFlight} onClick={() => void handleCleanupAgedJobs()}>
                立即清理
              </Button>
              <Button disabled={!cleanupResult} onClick={() => setCleanupResultOpen(true)}>
                查看详情
              </Button>
            </div>
          </article>

          <article className="pf-diagnostic-card">
            <header className="pf-diagnostic-card-head">
              <InfoCircleOutlined />
              <div>
                <strong>数据源元数据</strong>
                <span>查看行情 / 宏观数据源、同步计划与服务角色</span>
              </div>
            </header>
            {metadataPayload ? (
              <div className="pf-diagnostic-card-summary">
                <div>
                  <span>行情数据源</span>
                  <strong>{metadataPayload.market_data?.sources?.length ?? 0}</strong>
                </div>
                <div>
                  <span>宏观数据源</span>
                  <strong>{metadataPayload.macro_data?.sources?.length ?? 0}</strong>
                </div>
                <div>
                  <span>服务角色</span>
                  <strong>{metadataPayload.services?.length ?? 0}</strong>
                </div>
              </div>
            ) : (
              <span className="tag-pill">尚未加载元数据</span>
            )}
            <div className="pf-diagnostic-card-actions">
              <Button loading={metadataInFlight} onClick={() => void showPlatformMetadata()}>
                {metadataPayload ? "刷新元数据" : "查看数据源"}
              </Button>
              <Button disabled={!metadataPayload} onClick={() => setMetadataOpen(true)}>
                查看详情
              </Button>
            </div>
          </article>

          <article className="pf-diagnostic-card">
            <header className="pf-diagnostic-card-head">
              <DownloadOutlined />
              <div>
                <strong>数据完整报告</strong>
                <span>导出包含状态、进程、队列与日志的聚合报告</span>
              </div>
            </header>
            <span className="tag-pill">基于当前平台状态生成 JSON 报告</span>
            <div className="pf-diagnostic-card-actions">
              <Button loading={integrityReportInFlight} onClick={() => void downloadIntegrityReport()}>
                生成报告
              </Button>
            </div>
          </article>
        </section>
      ) : null}
    </div>
  );
}
