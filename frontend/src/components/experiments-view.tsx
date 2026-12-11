"use client";

import { useRuntimeCapabilities } from "@/components/runtime-capabilities-context";

import { useEffect, useMemo, useState } from "react";
import {
  Alert,
  Button,
  Drawer,
  Empty,
  Form,
  Input,
  Popconfirm,
  Select,
  Skeleton,
  Space,
  message,
} from "antd";
import {
  PlusOutlined,
  ReloadOutlined,
  RedoOutlined,
  StopOutlined,
} from "@ant-design/icons";
import { IntentLink } from "@/components/intent-link";
import {
  apiFetch,
  apiFetchSafe,
  type StrategyExperimentCreatePayload,
  type StrategyExperimentCreateResult,
  type StrategyExperimentRunPayload,
} from "@/lib/api";
import { useApiResource } from "@/lib/api-resource";

// 内置 11 个策略的可见选项（与后端 strategy_studio/strategy/registry.py 的
// strategy_kind 保持一致，仅暴露 UI 上允许提交的常见组合；分钟线策略归到
// "minute" 前缀，dca 单独列出）。
const STRATEGY_OPTIONS: Array<{ value: string; label: string }> = [
  { value: "dca", label: "DCA 定投" },
  { value: "grid", label: "网格" },
  { value: "ma_cross", label: "均线交叉" },
  { value: "macd_trend", label: "MACD 趋势" },
  { value: "donchian_breakout", label: "Donchian 突破" },
  { value: "volume_breakout", label: "量能突破" },
  { value: "bollinger_reversion", label: "布林均值回归" },
  { value: "daily_rebound", label: "日线反弹" },
  { value: "minute_rebound", label: "分钟线反弹" },
  { value: "minute_rebound_with_fade_filter", label: "分钟线反弹+上影过滤" },
  { value: "minute_index_grid_retrace", label: "指数回落反弹网格" },
];

const INTERVAL_OPTIONS: Array<{ value: string; label: string }> = [
  { value: "1d", label: "日线" },
  { value: "15m", label: "15 分钟" },
  { value: "1m", label: "1 分钟" },
];
// useApiResource 加载中 listResource.data 是 null；提到模块级避免每次 render
// 都新建空数组，引用稳定让下游 experiments.length / .map() 派生的 JSX 节点
// 引用也保持稳定（避免 keyed reconciliation 把整列 list 重新挂载）。
const EMPTY_EXPERIMENT_SUMMARIES: ExperimentSummary[] = [];

type ExperimentSummary = {
  id: number;
  experiment_key: string;
  experiment_name: string;
  status: string;
  description: string;
  created_at: string;
  updated_at: string;
};

type ExperimentRunSummary = {
  id: number;
  run_order: number;
  run_label: string;
  status: string;
  symbol: string;
  interval: string;
  strategy_kind: string;
  backtest_job_id: number | null;
  report_id: number | null;
  result_summary?: Record<string, unknown>;
  error_message?: string;
};

type ExperimentDetail = ExperimentSummary & {
  requested_by: string;
  tags: string[];
  config: Record<string, unknown>;
  summary: Record<string, unknown>;
  runs: ExperimentRunSummary[];
};

// 实验创建表单的运行单元字段（与后端 BacktestRequestModel 对齐）。
type RunFormValue = {
  run_label?: string;
  symbol: string;
  interval: string;
  strategy_kind: string;
  template_id?: number;
};

type CreateExperimentForm = {
  experiment_name: string;
  description?: string;
  requested_by?: string;
  tags?: string[];
  runs: RunFormValue[];
};

const STATUS_TONE: Record<string, string> = {
  running: "tone-info",
  succeeded: "tone-success",
  failed: "tone-danger",
  partial: "tone-warning",
  queued: "tone-info",
  pending: "tone-info",
  cancel_requested: "tone-warning",
  cancelled: "tone-warning",
  skipped: "tone-warning",
};

// 处于"仍在跑"或"仍可被取消 / 重跑"的状态集合，用于子任务行按钮的 disabled 判定。
const ACTIVE_RUN_STATUSES = new Set(["running", "queued", "pending"]);

// 从 result_summary 中提取关键指标的辅助函数。
function extractRunMetrics(summary: Record<string, unknown> | undefined) {
  if (!summary) return null;
  const perf = (summary.performance ?? {}) as Record<string, unknown>;
  const risk = (summary.risk ?? {}) as Record<string, unknown>;
  const riskAdj = (summary.risk_adjusted ?? {}) as Record<string, unknown>;
  const trade = (summary.trade_quality ?? {}) as Record<string, unknown>;
  return {
    cumulativeReturn: Number(perf.cumulative_return_pct ?? NaN),
    maxDrawdown: Number(risk.max_drawdown_pct ?? NaN),
    sharpe: Number(riskAdj.sharpe_ratio ?? NaN),
    winRate: Number(trade.win_rate_pct ?? NaN),
    tradeCount: Number(trade.trade_count ?? NaN),
  };
}

type RunSortKey = "order" | "return" | "drawdown" | "sharpe";

const RUN_SORT_OPTIONS: Array<{ value: RunSortKey; label: string }> = [
  { value: "order", label: "默认顺序" },
  { value: "return", label: "收益高优先" },
  { value: "drawdown", label: "回撤小优先" },
  { value: "sharpe", label: "夏普高优先" },
];

export function ExperimentsView() {
  const { isModuleEnabled } = useRuntimeCapabilities();
  const listResource = useApiResource<ExperimentSummary[]>(
    "experiments:list",
    "/api/experiments?limit=50",
  );
  const experiments = listResource.data ?? EMPTY_EXPERIMENT_SUMMARIES;
  const loading = listResource.loading;
  const loadError = listResource.error;

  const [selectedId, setSelectedId] = useState<number | null>(null);
  const detailResource = useApiResource<ExperimentDetail>(
    selectedId !== null ? `experiments:detail:${selectedId}` : "experiments:detail:none",
    `/api/experiments/${selectedId}`,
    { enabled: selectedId !== null },
  );
  const detail = detailResource.data;
  const detailLoading = detailResource.loading;
  const detailError = detailResource.error;

  const [messageApi, contextHolder] = message.useMessage();

  // 新建实验 Drawer 与表单状态。
  const [createOpen, setCreateOpen] = useState(false);
  const [createSubmitting, setCreateSubmitting] = useState(false);
  const [createForm] = Form.useForm<CreateExperimentForm>();

  // 子任务行正在处理的 backtest_job_id，用于行内按钮 loading 态。
  const [pendingRunJob, setPendingRunJob] = useState<number | null>(null);

  const runsByStatus = useMemo(() => {
    if (!detail) return null;
    return detail.runs.reduce<Record<string, number>>((acc, run) => {
      acc[run.status] = (acc[run.status] ?? 0) + 1;
      return acc;
    }, {});
  }, [detail]);

  // 汇总指标：单次 for-of 完成"过滤 succeeded → 抽指标 → 4 项均值 → 找 best/worst"四件事。
  // 原写法 1 遍 filter + 1 遍 map + 1 遍 filter + 4 遍 map+filter+reduce + 2 遍 spread+sort
  // = 至少 14 遍遍历 + 多个临时数组；现在 1 遍循环累积 4 项求和、记录 best/worst 索引。
  const experimentMetrics = useMemo(() => {
    if (!detail) return null;
    const succeededRuns = detail.runs.filter((run) => run.status === "succeeded");
    if (succeededRuns.length === 0) return null;
    type RunMetric = NonNullable<ReturnType<typeof extractRunMetrics>>;
    const metrics: RunMetric[] = [];
    let sumReturn = 0, cntReturn = 0;
    let sumDrawdown = 0, cntDrawdown = 0;
    let sumSharpe = 0, cntSharpe = 0;
    let sumWinRate = 0, cntWinRate = 0;
    let bestMetric: RunMetric | null = null;
    let bestIdx = -1;
    let worstMetric: RunMetric | null = null;
    let worstIdx = -1;
    for (const run of succeededRuns) {
      const m = extractRunMetrics(run.result_summary);
      if (m === null) continue;
      const idx = metrics.length;
      metrics.push(m);
      if (Number.isFinite(m.cumulativeReturn)) { sumReturn += m.cumulativeReturn; cntReturn += 1; }
      if (Number.isFinite(m.maxDrawdown)) { sumDrawdown += m.maxDrawdown; cntDrawdown += 1; }
      if (Number.isFinite(m.sharpe)) { sumSharpe += m.sharpe; cntSharpe += 1; }
      if (Number.isFinite(m.winRate)) { sumWinRate += m.winRate; cntWinRate += 1; }
      if (bestMetric === null || m.cumulativeReturn > bestMetric.cumulativeReturn) {
        bestMetric = m;
        bestIdx = idx;
      }
      if (worstMetric === null || m.cumulativeReturn < worstMetric.cumulativeReturn) {
        worstMetric = m;
        worstIdx = idx;
      }
    }
    if (metrics.length === 0) return null;
    return {
      count: metrics.length,
      avgReturn: cntReturn > 0 ? sumReturn / cntReturn : NaN,
      avgDrawdown: cntDrawdown > 0 ? sumDrawdown / cntDrawdown : NaN,
      avgSharpe: cntSharpe > 0 ? sumSharpe / cntSharpe : NaN,
      avgWinRate: cntWinRate > 0 ? sumWinRate / cntWinRate : NaN,
      bestSymbol: succeededRuns[bestIdx]?.symbol ?? "—",
      bestReturn: bestMetric?.cumulativeReturn ?? NaN,
      worstSymbol: succeededRuns[worstIdx]?.symbol ?? "—",
      worstReturn: worstMetric?.cumulativeReturn ?? NaN,
    };
  }, [detail]);

  // 子任务排序
  const [runSortKey, setRunSortKey] = useState<RunSortKey>("order");
  const sortedRuns = useMemo(() => {
    if (!detail) return [];
    const runs = [...detail.runs];
    if (runSortKey === "order") return runs.sort((a, b) => a.run_order - b.run_order);
    return runs.sort((a, b) => {
      const aM = extractRunMetrics(a.result_summary);
      const bM = extractRunMetrics(b.result_summary);
      if (runSortKey === "return") {
        return (bM?.cumulativeReturn ?? -Infinity) - (aM?.cumulativeReturn ?? -Infinity);
      }
      if (runSortKey === "drawdown") {
        return (aM?.maxDrawdown ?? Infinity) - (bM?.maxDrawdown ?? Infinity);
      }
      // sharpe
      return (bM?.sharpe ?? -Infinity) - (aM?.sharpe ?? -Infinity);
    });
  }, [detail, runSortKey]);

  // 新建实验批次表单初值。openCreateDrawer 仅切换 open，初值写入
  // 由 useEffect 在 createOpen 变 true 时执行，保证 Form 已挂载、
  // formHooked 已置 true，规避 antd 的 useForm 警告。
  useEffect(() => {
    if (!createOpen) return;
    createForm.resetFields();
    createForm.setFieldsValue({
      experiment_name: "",
      description: "",
      requested_by: "api",
      tags: [],
      runs: [
        { run_label: "run-1", symbol: "", interval: "1d", strategy_kind: "grid" },
      ],
    });
  }, [createOpen, createForm]);

  function openCreateDrawer() {
    setCreateOpen(true);
  }

  async function handleCreateExperiment() {
    let values: CreateExperimentForm;
    try {
      values = await createForm.validateFields();
    } catch {
      return;
    }
    if (!values.runs || values.runs.length === 0) {
      messageApi.warning("至少添加一个子任务。");
      return;
    }
    const payload: StrategyExperimentCreatePayload = {
      experiment_name: values.experiment_name,
      description: values.description || "",
      requested_by: values.requested_by || "api",
      tags: values.tags || [],
      config: {},
      runs: values.runs.map<StrategyExperimentRunPayload>((run) => ({
        symbol: run.symbol.trim(),
        interval: run.interval,
        strategy_kind: run.strategy_kind,
        run_label: run.run_label || undefined,
        template_id: run.template_id,
      })),
    };
    setCreateSubmitting(true);
    const result = await apiFetchSafe<StrategyExperimentCreateResult>(
      "/api/experiments",
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      },
    );
    setCreateSubmitting(false);
    if (result.ok) {
      messageApi.success(`已创建实验批次 #${result.data.id}`);
      setCreateOpen(false);
      setSelectedId(result.data.id);
      await listResource.refresh();
    } else {
      messageApi.error(`实验创建失败：${result.error.message}`);
    }
  }

  async function handleRunAction(
    jobId: number,
    kind: "retry" | "cancel",
  ): Promise<void> {
    setPendingRunJob(jobId);
    try {
      const path =
        kind === "retry"
          ? `/api/backtests/${jobId}/retry`
          : `/api/backtests/${jobId}/cancel`;
      await apiFetch<void>(path, { method: "POST" });
      messageApi.success(kind === "retry" ? "已请求重跑该子任务" : "已请求取消该子任务");
      if (selectedId !== null) {
        await detailResource.refresh();
      }
    } catch (failure) {
      const message_ =
        failure instanceof Error ? failure.message : `${kind} 操作失败`;
      messageApi.error(message_);
    } finally {
      setPendingRunJob(null);
    }
  }

  return (
    <div className="page-stack experiments-workbench">
      {contextHolder}
      <section className="section-card experiments-header" aria-label="实验批次列表">
        <div className="experiments-header-text">
          <span className="experiments-kicker">批量回测</span>
          <h1>实验批次</h1>
          <p>查看已提交的批量回测实验，跟踪子任务成功 / 失败 / 关联报告；可在此新建一个包含多个 run 的批次。</p>
        </div>
        <Space>
          <Button icon={<ReloadOutlined />} onClick={() => void listResource.refresh()}>刷新列表</Button>
          <Button type="primary" icon={<PlusOutlined />} onClick={openCreateDrawer}>
            新建实验批次
          </Button>
        </Space>
      </section>

      {loadError ? (
        <Alert
          type="error"
          showIcon
          title="实验批次列表读取失败"
          description={loadError}
          action={
            <Button size="small" onClick={() => void listResource.refresh()}>
              重试
            </Button>
          }
        />
      ) : null}

      <section className="experiments-grid">
        <aside className="experiments-list-panel">
          {loading ? (
            <Skeleton active paragraph={{ rows: 6 }} />
          ) : experiments.length === 0 ? (
            <Empty
              image={Empty.PRESENTED_IMAGE_SIMPLE}
              description={loadError ? `暂无实验：${loadError}` : "暂无实验批次"}
            />
          ) : (
            <ul className="experiments-list">
              {experiments.map((item) => (
                <li key={item.id}>
                  <button
                    type="button"
                    className={`experiments-list-row${selectedId === item.id ? " is-active" : ""}`}
                    onClick={() => setSelectedId(item.id)}
                  >
                    <strong>{item.experiment_name}</strong>
                    <span className="tag-pill tone-info">#{item.experiment_key}</span>
                    <span>{item.description?.slice(0, 60) || "—"}</span>
                    <small>{item.created_at}</small>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </aside>

        <article className="experiments-detail-panel">
          {selectedId === null ? (
            <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="请选择一个实验批次查看详情，或点击右上「新建实验批次」开始。" />
          ) : detailLoading ? (
            <Skeleton active paragraph={{ rows: 8 }} />
          ) : detail ? (
            <>
              <header className="experiments-detail-head">
                <div>
                  <h2>{detail.experiment_name}</h2>
                  <span className={`tag-pill ${STATUS_TONE[detail.status] ?? "tone-info"}`}>
                    {detail.status}
                  </span>
                </div>
                <p>{detail.description || "（无描述）"}</p>
                <div className="experiments-export-actions">
                  <Button size="small" onClick={() => window.open(`/api/experiments/${detail.id}/export.csv`, "_blank")}>
                    导出 CSV
                  </Button>
                  <Button size="small" onClick={() => window.open(`/api/experiments/${detail.id}/export.pdf`, "_blank")}>
                    导出 PDF
                  </Button>
                </div>
              </header>
              <section className="experiments-detail-summary">
                <div>
                  <span>实验编号</span>
                  <strong>{detail.experiment_key}</strong>
                </div>
                <div>
                  <span>提交人</span>
                  <strong>{detail.requested_by}</strong>
                </div>
                <div>
                  <span>子任务</span>
                  <strong>{detail.runs.length}</strong>
                </div>
                {runsByStatus
                  ? Object.entries(runsByStatus).map(([status, count]) => (
                      <div key={status}>
                        <span>{status}</span>
                        <strong>{count}</strong>
                      </div>
                    ))
                  : null}
              </section>

              {experimentMetrics ? (
                <section className="experiments-metrics-panel">
                  <h3>汇总指标（{experimentMetrics.count} 个成功子任务）</h3>
                  <div className="experiments-metrics-grid">
                    <div className="experiments-metric-card">
                      <span>平均收益</span>
                      <strong className={experimentMetrics.avgReturn >= 0 ? "value-up" : "value-down"}>
                        {Number.isFinite(experimentMetrics.avgReturn) ? `${experimentMetrics.avgReturn.toFixed(2)}%` : "—"}
                      </strong>
                    </div>
                    <div className="experiments-metric-card">
                      <span>平均回撤</span>
                      <strong className="value-down">
                        {Number.isFinite(experimentMetrics.avgDrawdown) ? `${experimentMetrics.avgDrawdown.toFixed(2)}%` : "—"}
                      </strong>
                    </div>
                    <div className="experiments-metric-card">
                      <span>平均夏普</span>
                      <strong>
                        {Number.isFinite(experimentMetrics.avgSharpe) ? experimentMetrics.avgSharpe.toFixed(2) : "—"}
                      </strong>
                    </div>
                    <div className="experiments-metric-card">
                      <span>平均胜率</span>
                      <strong>
                        {Number.isFinite(experimentMetrics.avgWinRate) ? `${experimentMetrics.avgWinRate.toFixed(1)}%` : "—"}
                      </strong>
                    </div>
                    <div className="experiments-metric-card tone-success">
                      <span>最佳标的</span>
                      <strong>{experimentMetrics.bestSymbol}</strong>
                      <small className="value-up">{Number.isFinite(experimentMetrics.bestReturn) ? `${experimentMetrics.bestReturn.toFixed(2)}%` : "—"}</small>
                    </div>
                    <div className="experiments-metric-card tone-danger">
                      <span>最差标的</span>
                      <strong>{experimentMetrics.worstSymbol}</strong>
                      <small className="value-down">{Number.isFinite(experimentMetrics.worstReturn) ? `${experimentMetrics.worstReturn.toFixed(2)}%` : "—"}</small>
                    </div>
                  </div>
                </section>
              ) : null}

              <section className="experiments-runs">
                <div className="experiments-runs-head">
                  <h3>子任务</h3>
                  <Select<RunSortKey>
                    value={runSortKey}
                    onChange={setRunSortKey}
                    options={RUN_SORT_OPTIONS}
                    size="small"
                    style={{ minWidth: 120 }}
                  />
                </div>
                <ul className="experiments-list">
                  {sortedRuns.map((run) => {
                    const canCancel =
                      ACTIVE_RUN_STATUSES.has(run.status) && run.backtest_job_id !== null;
                    const canRetry =
                      (run.status === "failed" || run.status === "cancelled") &&
                      run.backtest_job_id !== null;
                    const isPending = pendingRunJob === run.backtest_job_id;
                    const runMetrics = extractRunMetrics(run.result_summary);
                    return (
                      <li key={run.id} className="experiments-run-row">
                        <div>
                          <strong>{run.run_label}</strong>
                          <span className="tag-pill tone-info">#{run.run_order}</span>
                        </div>
                        <div>
                          <strong>{run.symbol}</strong>
                          <span>{run.interval}</span>
                          <span>{run.strategy_kind}</span>
                        </div>
                        {runMetrics ? (
                          <div className="experiments-run-metrics">
                            <span className={runMetrics.cumulativeReturn >= 0 ? "value-up" : "value-down"}>
                              收益 {runMetrics.cumulativeReturn.toFixed(2)}%
                            </span>
                            <span className="value-down">回撤 {runMetrics.maxDrawdown.toFixed(2)}%</span>
                            <span>夏普 {runMetrics.sharpe.toFixed(2)}</span>
                            <span>胜率 {runMetrics.winRate.toFixed(1)}%</span>
                          </div>
                        ) : null}
                        <div>
                          <span className={`tag-pill ${STATUS_TONE[run.status] ?? "tone-info"}`}>
                            {run.status}
                          </span>
                          {run.report_id ? (
                            isModuleEnabled("reports") ? <IntentLink href={`/reports/${run.report_id}`}>查看报告 #{run.report_id}</IntentLink> : <span>已落库（报告中心未启用）</span>
                          ) : (
                            <span className="tag-pill">暂无报告</span>
                          )}
                          {run.error_message ? (
                            <span className="experiments-run-error" title={run.error_message}>
                              {run.error_message.slice(0, 60)}
                            </span>
                          ) : null}
                        </div>
                        <div className="experiments-run-actions">
                          <Button
                            size="small"
                            icon={<RedoOutlined />}
                            disabled={!canRetry || isPending}
                            loading={isPending}
                            onClick={() =>
                              run.backtest_job_id !== null
                                ? void handleRunAction(run.backtest_job_id, "retry")
                                : undefined
                            }
                          >
                            重跑该 run
                          </Button>
                          <Popconfirm
                            title={`取消子任务 ${run.run_label}？`}
                            description="会向运行中的回测发送协作式取消信号。"
                            okText="确认取消"
                            cancelText="保留"
                            disabled={!canCancel || isPending}
                            onConfirm={() =>
                              run.backtest_job_id !== null
                                ? void handleRunAction(run.backtest_job_id, "cancel")
                                : undefined
                            }
                          >
                            <Button
                              size="small"
                              danger
                              icon={<StopOutlined />}
                              disabled={!canCancel || isPending}
                              loading={isPending}
                            >
                              取消该 run
                            </Button>
                          </Popconfirm>
                        </div>
                      </li>
                    );
                  })}
                </ul>
              </section>
            </>
          ) : detailError ? (
            <Alert
              type="error"
              showIcon
              title="实验详情读取失败"
              description={detailError}
              action={
                <Button size="small" onClick={() => selectedId !== null && void detailResource.refresh()}>
                  重试
                </Button>
              }
            />
          ) : (
            <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="实验详情为空。" />
          )}
        </article>
      </section>

      <Drawer
        title="新建实验批次"
        size={520}
        open={createOpen}
        onClose={() => (createSubmitting ? undefined : setCreateOpen(false))}
        extra={
          <Space>
            <Button onClick={() => setCreateOpen(false)} disabled={createSubmitting}>
              取消
            </Button>
            <Button type="primary" loading={createSubmitting} onClick={() => void handleCreateExperiment()}>
              提交
            </Button>
          </Space>
        }
      >
        <Form
          form={createForm}
          layout="vertical"
          initialValues={{ requested_by: "api", tags: [], runs: [] }}
          requiredMark="optional"
        >
          <Form.Item
            label="实验名称"
            name="experiment_name"
            rules={[{ required: true, message: "请填写实验名称" }]}
          >
            <Input placeholder="例如：回归验证-A" maxLength={120} />
          </Form.Item>
          <Form.Item label="描述" name="description">
            <Input.TextArea
              rows={2}
              placeholder="可选；描述本批次的目的、范围、备注"
              maxLength={500}
            />
          </Form.Item>
          <Form.Item label="提交人" name="requested_by" tooltip="默认 api；可改为具体团队或个人标识">
            <Input placeholder="api" maxLength={64} />
          </Form.Item>
          <Form.Item label="标签" name="tags" tooltip="回车或逗号分隔；用于检索与筛选">
            <Select mode="tags" tokenSeparators={[",", " "]} placeholder="例如：回归 / baseline" />
          </Form.Item>
          <Form.Item label="子任务" required>
            <Form.List name="runs">
              {(fields, { add, remove }) => (
                <div className="experiments-create-runs">
                  {fields.map((field) => (
                    <div key={field.key} className="experiments-create-run-row">
                      <Form.Item
                        name={[field.name, "run_label"]}
                        noStyle
                      >
                        <Input placeholder="run label" style={{ width: 110 }} />
                      </Form.Item>
                      <Form.Item
                        name={[field.name, "symbol"]}
                        noStyle
                        rules={[{ required: true, message: "请填写标的" }]}
                      >
                        <Input placeholder="标的 1810.HK" style={{ width: 140 }} />
                      </Form.Item>
                      <Form.Item name={[field.name, "interval"]} noStyle>
                        <Select options={INTERVAL_OPTIONS} style={{ width: 110 }} />
                      </Form.Item>
                      <Form.Item name={[field.name, "strategy_kind"]} noStyle>
                        <Select
                          options={STRATEGY_OPTIONS}
                          showSearch
                          optionFilterProp="label"
                          style={{ width: 200 }}
                        />
                      </Form.Item>
                      <Form.Item name={[field.name, "template_id"]} noStyle>
                        <Input
                          type="number"
                          placeholder="模板 ID 可选"
                          style={{ width: 130 }}
                        />
                      </Form.Item>
                      <Button
                        type="text"
                        danger
                        disabled={fields.length <= 1}
                        onClick={() => remove(field.name)}
                      >
                        移除
                      </Button>
                    </div>
                  ))}
                  <Button
                    type="dashed"
                    block
                    icon={<PlusOutlined />}
                    onClick={() =>
                      add({
                        run_label: `run-${fields.length + 1}`,
                        symbol: "",
                        interval: "1d",
                        strategy_kind: "grid",
                      })
                    }
                  >
                    添加子任务
                  </Button>
                </div>
              )}
            </Form.List>
          </Form.Item>
        </Form>
        <Alert
          type="info"
          showIcon
          title="提交后会立刻进入实验批次队列；子任务的回测内核与单次回测共用，状态会同步到对应 /reports/{id}。"
          style={{ marginTop: 8 }}
        />
      </Drawer>
    </div>
  );
}
