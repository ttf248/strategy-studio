"use client";

import { useRuntimeCapabilities } from "@/components/runtime-capabilities-context";

import { useBacktestWorkspace } from "@/components/backtests/use-backtest-workspace";

import { DEFAULT_BACKTEST_FORM_VALUES, normalizeSymbolValue, defaultSignalEventTypes } from "@/components/backtests/form-model";


import { CheckCircleOutlined, ClockCircleOutlined, CloseCircleOutlined, FileSearchOutlined, FundOutlined, HistoryOutlined, PlayCircleOutlined, ReloadOutlined } from "@ant-design/icons";
import { Alert, Button, DatePicker, Form, InputNumber, Select } from "antd";
import dayjs, { type Dayjs } from "dayjs";

import { IntentLink } from "@/components/intent-link";





import { strategyLabel } from "@/lib/strategy-template-config";
import { BACKTEST_RANGE_PRESET_OPTIONS, formatBacktestDate, type BacktestRangePresetKey } from "@/lib/backtest-range-presets";
import { InlineErrorBanner } from "@/components/platform-ui";
import { InstrumentAutocomplete } from "@/components/instrument-autocomplete";
import { BacktestRecentJobs } from "@/components/backtests/backtest-recent-jobs";
import { QueryParameters } from "@/components/query-parameters";
import { MarketBatchForm } from "@/components/backtests/market-batch-form";
import { BacktestModeTabs } from "@/components/backtests/backtest-mode-tabs";
import { BacktestSubtypeTabs } from "@/components/backtests/backtest-subtype-tabs";
import { BacktestWorkflow } from "@/components/backtests/backtest-workflow";
import { PageHero } from "@/components/page-hero";
import { formatDateTime } from "@/lib/page-summary";

export function BacktestsView() {
  const { isModuleEnabled } = useRuntimeCapabilities();
  const {
    enableSecondaryData,
    setQueryString,
    contextHolder,
    loadWarning,
    jobsResource,
    summaryResource,
    templatesResource,
    strategyCapabilitiesResource,
    signalCatalogResource,
    statsResource,
    coveragesResource,
    backtestMode,
    activeSummaryCount,
    completedJobCount,
    failedSummaryCount,
    stats,
    runnableInstrumentCount,
    backtestIntervals,
    latestTerminalText,
    refreshBacktestData,
    setBacktestMode,
    workflowSteps,
    setBatchFormState,
    signalDefinitions,
    form,
    onFinish,
    selectedBacktestMode,
    templates,
    messageApi,
    singleSubtype,
    setSingleSubtype,
    queryPreset,
    symbolStepDone,
    selectedSymbolNormalized,
    effectiveInterval,
    fieldTips,
    knownInstruments,
    selectableSymbolSet,
    selectedStrategyCapability,
    isIntervalLocked,
    intervalOptionsForForm,
    selectedCoverage,
    templateStepDone,
    selectedSignalDefinition,
    selectedSignalKey,
    selectedStrategy,
    effectiveTemplate,
    strategyOptionsForForm,
    filteredTemplates,
    filteredTemplateOptions,
    applyTemplate,
    signalDefinitionOptions,
    applyRangePreset,
    watchedRangePreset,
    setShowAdvanced,
    showAdvanced,
    batchPreview,
    previewTotalDurationLabel,
    selectedInputLabel,
    selectedSymbol,
    submitting,
    jobs,
    bulkInFlight,
    cancelJob,
    retryJob,
    deleteJob,
    deleteAllJobs,
    bulkRetryJobs,
    bulkCancelJobs,
  } = useBacktestWorkspace();


  return (
    <div
      className="page-stack backtests-workbench"
      onPointerDownCapture={enableSecondaryData}
      onKeyDownCapture={enableSecondaryData}
    >
      <QueryParameters onChange={setQueryString} />
      {contextHolder}
      {loadWarning ? (
        <InlineErrorBanner
          message={loadWarning}
          onRetry={() => {
            void jobsResource.refresh();
            void summaryResource.refresh();
            void templatesResource.refresh();
            void strategyCapabilitiesResource.refresh();
            void signalCatalogResource.refresh();
            void statsResource.refresh();
            void coveragesResource.refresh();
          }}
        />
      ) : null}

      <PageHero
        ariaLabel="回测实验正文"
        kicker="回测实验"
        title={backtestMode === "batch" ? "批量回测" : "单标的回测"}
        subtitle={backtestMode === "batch"
          ? "选择市场或标的池、策略或信号与时间窗口，批量提交并跟踪实验。"
          : "选择合约与模板、提交参数，跟踪运行与报告产出。"}
        metaPills={(
          <>
            {/* pill 分组：左侧 3 个任务状态 / 中间 2 个数据底盘 / 右侧 1 个最近终态。
                page-hero-pills-divider 在它们之间插入 1px 细线，扫读时能秒分三组。 */}
            <span className={`page-hero-pill${activeSummaryCount > 0 ? " is-accent" : ""}`}>
              {activeSummaryCount > 0 ? (
                <span className="dot tone-warning" aria-hidden />
              ) : (
                <PlayCircleOutlined aria-hidden />
              )}
              活跃 <strong>{activeSummaryCount}</strong>
            </span>
            <span className="page-hero-pill">
              <CheckCircleOutlined aria-hidden />
              已完成 <strong>{completedJobCount}</strong>
            </span>
            <span className={`page-hero-pill${failedSummaryCount > 0 ? " is-accent" : ""}`}>
              {failedSummaryCount > 0 ? (
                <span className="dot tone-danger" aria-hidden />
              ) : (
                <CloseCircleOutlined aria-hidden />
              )}
              失败 <strong>{failedSummaryCount}</strong>
            </span>
            <span className="page-hero-pills-divider" aria-hidden />
            <span className="page-hero-pill">
              <FundOutlined aria-hidden />
              {/* stats 未就绪时显示 "—" 占位，避免误把 "0 个" 当成"无可跑标的" */}
              可跑标的 <strong>{stats ? `${runnableInstrumentCount.toLocaleString()} 个` : "—"}</strong>
            </span>
            <span className="page-hero-pill">
              <ClockCircleOutlined aria-hidden />
              覆盖周期 <strong>{stats ? backtestIntervals : "等待行情"}</strong>
            </span>
            <span className="page-hero-pills-divider" aria-hidden />
            <span className="page-hero-pill">
              <HistoryOutlined aria-hidden />
              最近终态 <strong>{latestTerminalText}</strong>
            </span>
          </>
        )}
        actions={(
          <>
            {isModuleEnabled("reports") && <IntentLink href="/reports">
              <Button icon={<FileSearchOutlined />}>结果库</Button>
            </IntentLink>}
            <Button icon={<ReloadOutlined />} onClick={() => void refreshBacktestData()}>刷新任务</Button>
          </>
        )}
      />

<BacktestModeTabs value={backtestMode} onChange={setBacktestMode} />

      <BacktestWorkflow
        steps={workflowSteps}
        columns={workflowSteps.length >= 4 ? 4 : 3}
      />

      {backtestMode === "batch" ? (
        <section id="bt-config-anchor" className="section-card bt-config-stage is-dense">
          <header className="bt-panel-head">
            <div>
              <h2 className="bt-panel-title">配置实验 · 批量</h2>
            </div>
          </header>
          <div className="bt-panel-body">
            <MarketBatchForm
              onStateChange={setBatchFormState}
              signalDefinitions={signalDefinitions}
            />
          </div>
        </section>
      ) : null}

      {backtestMode === "single" ? <Form
        form={form}
        className="bt-studio-grid"
        layout="vertical"
        onFinish={onFinish}
        initialValues={DEFAULT_BACKTEST_FORM_VALUES}
        onValuesChange={(changedValues) => {
          if (selectedBacktestMode === "signal" && ("signal_key" in changedValues)) {
            const signal = signalDefinitions.find((item) => item.key === changedValues.signal_key);
            if (signal) {
              form.setFieldsValue({ interval: signal.supported_intervals[0] ?? "1d", template_id: undefined });
            }
          }
          if (selectedBacktestMode === "strategy" && ("strategy_kind" in changedValues || "interval" in changedValues)) {
            const currentId = form.getFieldValue("template_id");
            const currentTemplate = templates.find((item) => item.id === currentId);
            if (
              currentTemplate &&
              (currentTemplate.strategy_kind !== form.getFieldValue("strategy_kind") ||
                currentTemplate.interval !== form.getFieldValue("interval"))
            ) {
              form.setFieldValue("template_id", undefined);
              messageApi.info("已切换策略或周期，原模板与新组合不匹配，请重新选择或应用推荐模板。");
            }
          }
        }}
      >
        {/* 单标的回测：单栏紧凑配置表单。
            顶部 BacktestWorkflow 已经显示"选合约/选策略/执行配置/跟踪"四个节点，
            这里去掉重复的 wb-kicker，仅保留标题与策略/信号子 Tab。 */}
        <section id="bt-config-anchor" className="section-card bt-config-stage is-dense">
          <header className="bt-panel-head bt-config-head">
            <div>
              <h2 className="bt-panel-title">配置实验</h2>
              <p className="bt-panel-subtitle">按流程指示依次选合约、选策略与模板、配置执行参数，然后提交回测。</p>
            </div>
            <BacktestSubtypeTabs value={singleSubtype} onChange={setSingleSubtype} />
          </header>
          <div className="bt-panel-body">
            {queryPreset ? (
              <Alert
                type="info"
                showIcon
                title="检测到由其他页面带入的参数"
                description={[queryPreset.symbol, queryPreset.interval, queryPreset.strategy_kind ? strategyLabel(queryPreset.strategy_kind) : null]
                  .filter(Boolean)
                  .join(" / ")}
              />
            ) : null}

            <section className="bt-block">
              <div className="bt-block-head">
                <span className="bt-mini-kicker">01</span>
                <strong>选择合约与周期</strong>
                <span className="bt-block-hint">
                  {symbolStepDone
                    ? `已选：${selectedSymbolNormalized} · ${effectiveInterval}`
                    : "先挑一个当前周期已落库的合约"}
                </span>
              </div>
              <div className="bt-block-grid is-two">
                <Form.Item
                  name="symbol"
                  label="回测合约"
                  tooltip={fieldTips.symbol}
                  extra={knownInstruments.length > 0 ? `当前 ${effectiveInterval} 周期下共有 ${knownInstruments.length} 个可直接回测的库内合约。` : `当前 ${effectiveInterval} 周期暂无可直接回测的库内合约，可先搜索合约并前往行情页补齐数据。`}
                  rules={[
                    { required: true, message: knownInstruments.length > 0 ? "请选择可回测合约" : "当前组合下暂无可回测合约" },
                    {
                      validator: async (_, value) => {
                        const normalized = normalizeSymbolValue(value);
                        if (!normalized) return;
                        if (selectableSymbolSet.has(normalized)) return;
                        throw new Error("该合约当前周期暂无可回测行情，请先同步行情数据。");
                      },
                    },
                  ]}
                >
                  <InstrumentAutocomplete
                    knownInstruments={knownInstruments}
                    placeholder={knownInstruments.length > 0 ? `搜索 ${effectiveInterval} 可回测合约，例如 ${knownInstruments[0]?.symbol ?? "1810.HK"}` : `搜索合约代码，例如 1810.HK / SPY`}
                    enableChartLink
                    size="middle"
                    allowRemoteLookup
                    allowCreateFallback
                    idleText={`先选择回测合约；当前 ${effectiveInterval} 周期可直接回测 ${knownInstruments.length} 个。`}
                    emptyText="没有匹配的库内合约，可继续使用 Yahoo 联想或先去行情页同步。"
                    onSubmit={(raw) => {
                      const symbol = normalizeSymbolValue(raw);
                      if (!symbol) return;
                      messageApi.warning("该合约尚无当前周期行情，请先到行情数据页同步后再回测。");
                    }}
                  />
                </Form.Item>
                <Form.Item
                  name="interval"
                  label="数据周期"
                  tooltip={fieldTips.interval}
                  extra={selectedBacktestMode === "signal" ? "按 signal catalog 支持周期过滤。" : selectedStrategyCapability ? (isIntervalLocked ? "该策略只支持这一种周期。" : "已按策略能力过滤可选周期。") : "等待策略能力加载。"}
                >
                  <Select options={intervalOptionsForForm} size="middle" disabled={isIntervalLocked} />
                </Form.Item>
              </div>
              {selectedCoverage ? (
                <div className="bt-inline-summary">
                  <span className="tag-pill tone-brand">{selectedCoverage.symbol}</span>
                  <span>{selectedCoverage.bar_count.toLocaleString()} 根价格条</span>
                  <span>{formatDateTime(selectedCoverage.start_time)} 至 {formatDateTime(selectedCoverage.end_time)}</span>
                </div>
              ) : null}
            </section>

            <section className="bt-block">
              <div className="bt-block-head">
                <span className="bt-mini-kicker">02</span>
                <strong>实验口径</strong>
                <span className="bt-block-hint">
                  {templateStepDone
                    ? selectedBacktestMode === "signal"
                      ? `已选：${selectedSignalDefinition?.display_name ?? selectedSignalKey}`
                      : `已选：${strategyLabel(selectedStrategy)} · ${effectiveTemplate?.template_name ?? ""}`
                    : "按策略族选模板，信号模式直接挑 catalog"}
                </span>
              </div>
              {selectedBacktestMode === "strategy" ? (
                <>
                  <div className="bt-block-grid is-two">
                    <Form.Item name="strategy_kind" label="策略类型" tooltip={fieldTips.strategy_kind}>
                      <Select options={strategyOptionsForForm} showSearch optionFilterProp="label" size="middle" />
                    </Form.Item>
                    <Form.Item name="template_id" label="参数模板" tooltip={fieldTips.template_id}>
                      <Select
                        allowClear
                        placeholder={filteredTemplates.length > 0 ? "选择或保留推荐模板" : "当前策略 / 周期暂无匹配模板"}
                        size="middle"
                        options={filteredTemplateOptions}
                        onChange={(value) => {
                          const template = filteredTemplates.find((item) => item.id === value) ?? null;
                          applyTemplate(template);
                        }}
                      />
                    </Form.Item>
                  </div>
                  {filteredTemplates.length > 0 ? (
                    <div className="bt-template-chips">
                      {filteredTemplates.slice(0, 6).map((template) => (
                        <button
                          key={template.id}
                          type="button"
                          className={`bt-template-chip action-button-reset${effectiveTemplate?.id === template.id ? " is-active" : ""}`}
                          onClick={() => applyTemplate(template)}
                        >
                          <strong>{template.template_name}</strong>
                          <span>{template.is_default ? "默认" : template.execution_profile}</span>
                        </button>
                      ))}
                    </div>
                  ) : null}
                </>
              ) : (
                <Form.Item
                  name="signal_key"
                  label="信号来源"
                  tooltip={fieldTips.signal_key}
                  extra={selectedSignalDefinition ? `${selectedSignalDefinition.description} 入场 ${defaultSignalEventTypes(selectedSignalDefinition, "entry").join(" / ") || "未识别"}，出场 ${defaultSignalEventTypes(selectedSignalDefinition, "exit").join(" / ") || "未识别"}。` : "信号 catalog 读取中。"}
                >
                  <Select
                    options={signalDefinitionOptions}
                    showSearch
                    optionFilterProp="label"
                    size="middle"
                  />
                </Form.Item>
              )}
              <div className="bt-block-grid is-three">
                <Form.Item name="range_preset" label="时间窗口" tooltip={fieldTips.range_preset}>
                  <Select
                    size="middle"
                    options={BACKTEST_RANGE_PRESET_OPTIONS}
                    onChange={(value) => applyRangePreset(value as BacktestRangePresetKey)}
                  />
                </Form.Item>
                <Form.Item
                  name="validation_start"
                  label="验证起点"
                  tooltip={fieldTips.validation_start}
                  rules={[
                    {
                      validator: async (_rule, value) => {
                        const end = form.getFieldValue("validation_end") as Dayjs | string | null | undefined;
                        if (!value || !end) return;
                        const startTs = formatBacktestDate(value);
                        const endTs = formatBacktestDate(end);
                        if (!startTs || !endTs) return;
                        if (dayjs(startTs).isAfter(dayjs(endTs))) {
                          throw new Error("验证起点不能晚于验证终点。");
                        }
                      },
                    },
                  ]}
                >
                  <DatePicker
                    format="YYYY-MM-DD"
                    placeholder={selectedBacktestMode === "signal" ? "可选；不填则从最早信号事件开始" : "不填：从该周期最早 K 线开始"}
                    size="middle"
                    style={{ width: "100%" }}
                    disabled={watchedRangePreset !== "custom"}
                    allowClear
                  />
                </Form.Item>
                <Form.Item
                  name="validation_end"
                  label="验证终点"
                  tooltip={fieldTips.validation_end}
                  extra={selectedCoverage ? `当前 ${effectiveInterval} 周期最新 K 线 ${formatDateTime(selectedCoverage.end_time)}` : "不填：到该周期最新 K 线；分钟线仅作上限。"}
                  rules={[
                    {
                      validator: async (_rule, value) => {
                        if (!value) return;
                        const endTs = formatBacktestDate(value);
                        if (endTs && dayjs(endTs).isAfter(dayjs(), "day")) {
                          throw new Error("验证终点不能晚于今天。");
                        }
                      },
                    },
                  ]}
                >
                  <DatePicker
                    format="YYYY-MM-DD"
                    placeholder="不填：到该周期最新 K 线"
                    size="middle"
                    style={{ width: "100%" }}
                    disabled={watchedRangePreset !== "custom"}
                    allowClear
                  />
                </Form.Item>
              </div>
            </section>

            <section className="bt-block">
              <div className="bt-block-head">
                <span className="bt-mini-kicker">03</span>
                <strong>执行配置</strong>
                <span className="bt-block-hint">手续费 / 滑点 / 仓位 / 止损等执行口径，按需展开进阶项</span>
                <button type="button" className="bt-ghost-toggle" onClick={() => setShowAdvanced((value) => !value)}>
                  {showAdvanced ? "收起进阶项" : "展开进阶项"}
                </button>
              </div>
              <div className="bt-block-grid is-four">
                <Form.Item name="execution_profile" label="执行配置" tooltip={fieldTips.execution_profile}>
                  <Select size="middle" options={[
                    { value: "realistic", label: "realistic · 贴近实盘" },
                    { value: "ideal", label: "ideal · 理想撮合" },
                  ]} />
                </Form.Item>
                <Form.Item name="jobs" label="并行任务数" tooltip={fieldTips.jobs}>
                  <InputNumber min={1} max={8} size="middle" style={{ width: "100%" }} />
                </Form.Item>
                <Form.Item name="commission_bps" label="手续费 (bps)" tooltip={fieldTips.commission_bps}>
                  <InputNumber min={0} step={0.5} size="middle" style={{ width: "100%" }} />
                </Form.Item>
                <Form.Item name="slippage_bps" label="滑点 (bps)" tooltip={fieldTips.slippage_bps}>
                  <InputNumber min={0} step={0.5} size="middle" style={{ width: "100%" }} />
                </Form.Item>
                <Form.Item name="max_position_ratio" label="单笔最大仓位" tooltip={fieldTips.max_position_ratio}>
                  <InputNumber min={0} max={1} step={0.05} size="middle" style={{ width: "100%" }} />
                </Form.Item>
                <Form.Item name="stop_loss_pct" label="止损比例" tooltip={fieldTips.stop_loss_pct}>
                  <InputNumber min={0} max={1} step={0.01} size="middle" style={{ width: "100%" }} />
                </Form.Item>
              </div>
              {showAdvanced ? (
                <div className="bt-block-grid is-three">
                  <Form.Item name="cooldown_bars" label="冷却 K 线" tooltip={fieldTips.cooldown_bars}>
                    <InputNumber min={0} step={1} size="middle" style={{ width: "100%" }} />
                  </Form.Item>
                  <Form.Item name="lookback_days" label="回看天数" tooltip={fieldTips.lookback_days}>
                    <InputNumber min={0} size="middle" style={{ width: "100%" }} />
                  </Form.Item>
                  <Form.Item name="validation_ratio" label="验证比例" tooltip={fieldTips.validation_ratio}>
                    <InputNumber min={0} max={1} step={0.05} size="middle" style={{ width: "100%" }} />
                  </Form.Item>
                  <Form.Item name="benchmark" label="基准口径" tooltip={fieldTips.benchmark}>
                    <Select size="middle" options={[{ value: "buy_hold", label: "buy_hold · 买入持有" }]} />
                  </Form.Item>
                  <Form.Item name="left_side_policy" label="左侧策略" tooltip={fieldTips.left_side_policy}>
                    <Select size="middle" options={[
                      { value: "hold", label: "hold · 持有" },
                      { value: "force_exit", label: "force_exit · 强制退出" },
                      { value: "both", label: "both · 两者都评估" },
                    ]} />
                  </Form.Item>
                  <Form.Item name="force_exit_loss_pct" label="强退亏损阈值" tooltip={fieldTips.force_exit_loss_pct}>
                    <InputNumber min={0} max={1} step={0.01} size="middle" style={{ width: "100%" }} />
                  </Form.Item>
                </div>
              ) : null}
            </section>

            {knownInstruments.length === 0 ? (
              <Alert
                type="warning"
                showIcon
                title={`当前策略在 ${effectiveInterval} 周期下暂无可直接回测的合约`}
                description={(
                  <span>
                    请先到 <IntentLink href="/market-data">行情数据</IntentLink> 补齐对应周期后，再回来提交回测。
                  </span>
                )}
              />
            ) : null}

            {batchPreview.rows.length > 0 ? (
              <section className="bt-batch-board" aria-label="批次组合预览">
                <div className="bt-batch-board-head">
                  <span className="bt-mini-kicker">批次配置</span>
                  <span className="tag-pill tone-info">
                    {batchPreview.rows.length} 个代表组合 · 总耗时 {previewTotalDurationLabel}
                  </span>
                </div>
                <p className="bt-batch-hint">
                  按参数空间的开头 / 三分点 / 末尾抽样，让你直观看到本轮寻优会探索哪些参数组合。提交后后端仍按完整参数空间运行。
                </p>
                <div className="table-clean-wrapper" role="region" aria-label="批次组合预览表格" tabIndex={0}>
                  <table className="table-clean bt-batch-table">
                    <thead>
                      <tr>
                        <th className="bt-batch-col-id">ID</th>
                        <th>关键参数</th>
                        {batchPreview.parameters.map((parameter) => (
                          <th key={parameter.key} className="bt-batch-col-param">{parameter.label}</th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {batchPreview.rows.map((row) => (
                        <tr key={row.id}>
                          <td><strong>{row.id}</strong></td>
                          <td><span className="bt-batch-row-desc">{row.description}</span></td>
                          {row.values.map((value) => (
                            <td key={value.key}><span className="bt-batch-param-chip">{value.value}</span></td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </section>
            ) : null}
          </div>
        </section>

        <div className="bt-submit-band bt-submit-band-sticky">
          <div className="bt-config-summary">
            <span>即将提交：</span>
            <span className="tag-pill tone-accent">{selectedInputLabel}</span>
            <span className="tag-pill tone-info">{effectiveInterval}</span>
            <span className="tag-pill tone-brand">{selectedSymbol || "未填"}</span>
            <span className="tag-pill">
              {selectedBacktestMode === "signal" ? "信号事件驱动" : `模板：${effectiveTemplate?.template_name ?? "未选择"}`}
            </span>
            {batchPreview.rows.length > 0 ? (
              <span className="tag-pill tone-soft">~ {batchPreview.rows.length} 组 · {previewTotalDurationLabel}</span>
            ) : null}
          </div>
          <Button
            type="primary"
            size="large"
            htmlType="submit"
            loading={submitting}
            icon={<PlayCircleOutlined />}
            disabled={knownInstruments.length === 0}
          >
            开始回测
          </Button>
        </div>

        <BacktestRecentJobs
          jobs={jobs}
          activeSummaryCount={activeSummaryCount}
          bulkInFlight={bulkInFlight}
          onCancelJob={cancelJob}
          onRetryJob={retryJob}
          onDeleteJob={deleteJob}
          onDeleteAllJobs={deleteAllJobs}
          onBulkRetry={bulkRetryJobs}
          onBulkCancel={bulkCancelJobs}
        />
      </Form> : null}
    </div>
  );
}
