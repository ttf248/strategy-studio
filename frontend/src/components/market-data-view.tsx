"use client";

import { useRuntimeCapabilities } from "@/components/runtime-capabilities-context";

import { useMarketWorkspace } from "@/components/market-data/use-market-workspace";

import { RuntimeConfigItemList } from "@/components/market-data/runtime-config-items";

import { formatRuntimeIntervals, buildKlineHref, healthPercent } from "@/components/market-data/sync-model";

import { ExperimentOutlined, InfoCircleOutlined, ReloadOutlined, SearchOutlined } from "@ant-design/icons";
import { Button, Skeleton, Tooltip } from "antd";
import { IntentLink } from "@/components/intent-link";






import { QueryParameters } from "@/components/query-parameters";
import { InlineErrorBanner, PageErrorState } from "@/components/platform-ui";
import { DiagnosticsDrawer } from "@/components/market-data/diagnostics-drawer";
import { MarketTickerBoard } from "@/components/market-data/market-ticker-board";
import { BatchSyncPanel } from "@/components/market-data/batch-sync-panel";
import { MacroSyncPanel } from "@/components/market-data/macro-sync-panel";
import { SyncModeTabs } from "@/components/market-data/sync-mode-tabs";
import { FocusJobCard } from "@/components/market-data/focus-job-card";
import { MarketBreakdownStrip } from "@/components/market-data/market-breakdown-strip";
import { SyncRecentJobsSidebar } from "@/components/market-data/sync-recent-jobs-sidebar";
import { SymbolPoolManagerDrawer } from "@/components/market-data/symbol-pool-manager-drawer";
import { SymbolPoolMembersPreview } from "@/components/market-data/symbol-pool-members-preview";
import { SymbolPoolSyncPanel } from "@/components/market-data/symbol-pool-sync-panel";
import { InstrumentAutocomplete } from "@/components/instrument-autocomplete";

import { formatDateTime } from "@/lib/page-summary";

export function MarketDataView() {
  const { capabilities, isModuleEnabled } = useRuntimeCapabilities();
  const macroEnabled = isModuleEnabled("macro_data");
  const backtestsEnabled = isModuleEnabled("backtests");
  const syncEnabled = capabilities.workers.work_pool_queues.includes("market_data");
  const {
    loading,
    stats,
    initialParameters,
    contextHolder,
    loadError,
    statsResource,
    priceSummary,
    latestCompletedAt,
    rebuildingCoverage,
    rebuildCoverage,
    macroSummary,
    effectiveSelectedMarket,
    setSelectedMarket,
    setSyncMode,
    setMarketTickerPage,
    syncMode: selectedSyncMode,
    availableSymbolPools,
    effectiveSelectedPoolKey,
    selectedPoolDetail,
    selectedPoolResource,
    submitting,
    setSelectedPoolKey,
    runSync,
    setPoolManagerOpen,
    syncSymbol,
    setSyncSymbol,
    setSyncInstrumentName,
    knownInstruments,
    singleSyncHint,
    runtimeConfig,
    runtimeIntervals,
    runtimeIndicators,
    runtimeSignals,
    runtimeSource,
    runtimeSourceLabel,
    marketSelectOptions,
    marketUniverseFreshness,
    refreshingMarketUniverse,
    refreshMarketUniverse,
    macroSubmitting,
    runMacroSync,
    previewSymbol,
    previewName,
    providerLabel,
    previewInterval,
    selectedPoolMissingCount,
    focusCoverage,
    selectedPoolCoveredCount,
    coverageStart,
    coverageEnd,
    focusBarCount,
    focusQualityPercent,
    openPreviewDiagnostics,
    focusJob,
    cancelIngestionJob,
    forceStopIngestionJob,
    coverages,
    marketTickers,
    marketTickersTotalCount,
    marketTickerPage,
    marketTickersResource,
    setSyncInterval,
    recentJobs,
    activeJobCount,
    deletingIngestionJobs,
    deleteAllIngestionJobs,
    deleteIngestionJob,
    diagnosticOpen,
    diagnosticSymbol,
    diagnosticLoading,
    diagnosticResult,
    setDiagnosticOpen,
    setDiagnosticSymbol,
    loadDiagnostic,
    messageApi,
    deletingMarketData,
    deleteSymbolData,
    poolManagerOpen,
    syncOptionsResource,
    fetchAllMarketUniverseFreshness,
    setMarketUniverseFreshness,
  } = useMarketWorkspace();
  const syncMode = !macroEnabled && selectedSyncMode === "macro" ? "pool" : selectedSyncMode;


  if (loading && !stats) {
    return (
      <div className="page-stack market-research-page">
        <QueryParameters onChange={initialParameters.initialize} />
        {contextHolder}
        <section className="mr-summary-strip" aria-label="行情数据汇总">
          <header className="mr-summary-strip-head">
            <div>
              <h3>数据汇总</h3>
              <span>正在读取行情工作台摘要与质量指标。</span>
            </div>
          </header>
          <div className="section-card mr-state-skeleton">
            <Skeleton active paragraph={{ rows: 10 }} />
          </div>
        </section>
      </div>
    );
  }

  if (!stats) {
    return (
      <div className="page-stack market-research-page">
        <QueryParameters onChange={initialParameters.initialize} />
        {contextHolder}
        {loadError ? <InlineErrorBanner message={loadError} onRetry={() => void statsResource.refresh()} /> : null}
        <section className="mr-summary-strip" aria-label="行情数据汇总">
          <header className="mr-summary-strip-head">
            <div>
              <h3>数据汇总</h3>
              <span>行情摘要暂时不可用，可重试后继续查看样本、同步与质量状态。</span>
            </div>
          </header>
        </section>
        <PageErrorState title="行情研究页暂时不可用" description={loadError ?? "暂时无法读取行情工作台数据"} onRetry={() => void statsResource.refresh()} />
      </div>
    );
  }

  return (
    <div className="page-stack market-research-page">
      <QueryParameters onChange={initialParameters.initialize} />
      {contextHolder}
      {loadError ? <InlineErrorBanner message={loadError} onRetry={() => void statsResource.refresh()} /> : null}

      {/* 顶部数据汇总窄条：5 KPI 单行 + 整体健康度 + 刷新汇总 / 宏观入口。 */}
      <section className="mr-summary-strip" aria-label="行情数据汇总">
        <header className="mr-summary-strip-head">
          <div>
            <h3>数据汇总</h3>
            <span>
              覆盖 {priceSummary.market_breakdown.length} 市场 · 已有K线 {priceSummary.total_symbols.toLocaleString()} 合约 · 最近完成于 {latestCompletedAt}
            </span>
          </div>
          <div className="mr-summary-strip-head-actions">
            <Button
              icon={<ReloadOutlined />}
              size="middle"
              loading={rebuildingCoverage}
              onClick={() => void rebuildCoverage()}
            >
              刷新汇总
            </Button>
          </div>
        </header>

        <div className="mr-summary-strip-kpis" aria-label="行情核心指标">
          <div>
            <span>总合约</span>
            <strong>{priceSummary.total_symbols.toLocaleString()}</strong>
          </div>
          <div>
            <span>无日K合约</span>
            <strong>{priceSummary.without_kline_symbol_count.toLocaleString()}</strong>
          </div>
          <div>
            <span>日 K 条数</span>
            <strong>{priceSummary.daily_bar_count.toLocaleString()}</strong>
          </div>
          {macroEnabled && <div>
            <span>宏观序列</span>
            <strong>{(macroSummary?.series_count ?? 0).toLocaleString()}</strong>
          </div>}
          <div>
            <span>数据健康度</span>
            <strong>{`${priceSummary.health_label} · ${healthPercent(priceSummary)}`}</strong>
          </div>
        </div>

        <div className="mr-summary-strip-foot">
          <div className="mr-progress-block">
            <div className="mr-progress-head">
              <span>{macroEnabled ? "整体健康度（价格 + 宏观）" : "价格数据健康度"}</span>
              <strong>{healthPercent(priceSummary)}</strong>
            </div>
            <div className="mr-progress-bar">
              <span style={{ width: healthPercent(priceSummary) }} />
            </div>
          </div>
          {macroEnabled && <div className="mr-summary-strip-foot-actions">
            <IntentLink href="/market-data/kline?view=macro" className="mr-summary-strip-foot-link">
              查看宏观明细 →
            </IntentLink>
          </div>}
        </div>
      </section>

      {/* 分市场 6 列单行：v4 起从侧栏上提，紧贴顶部汇总条下方。 */}
      <MarketBreakdownStrip
        markets={priceSummary.market_breakdown}
        selectedMarket={effectiveSelectedMarket}
        onSelectMarket={(market) => {
          setSelectedMarket(market);
          setSyncMode("market");
          setMarketTickerPage(1);
        }}
      />

      {/* 主体指挥台 v4：两段式重排。 */}
      {/* 第一段：模式切换 + 同步操作三栏（同步配置 / 当前样本 / 焦点任务）。 */}
      <section className="mr-command" aria-label="研究指挥台">
        <SyncModeTabs showMacro={macroEnabled} value={syncMode} onChange={setSyncMode} />

        <div className="mr-action-row" aria-label="同步操作工作台">
          <section className="section-card md-config-stage is-dense mr-action-stage" aria-label="数据准备工作台">
            <header className="mr-side-card-head">
              <div>
                <h3>数据准备工作台</h3>
                <span>
                  {syncMode === "pool"
                    ? "按合约池同步：以维护好的研究范围批量补齐行情，是日常数据准备的默认入口。"
                    : syncMode === "single"
                    ? "单标的价格同步：按当前运行配置补齐 K 线，并重算已启用的指标与信号。"
                    : syncMode === "market"
                      ? "按市场批量同步：基于已拉取码表，对选中市场合约逐个按运行时配置补齐 K 线。"
                      : "宏观全量同步：汇率或国债收益率序列一键补齐，由后台 Worker 执行。"}
                </span>
              </div>
            </header>
            <div className="bt-panel-body">
              {syncMode === "pool" ? (
                <SymbolPoolSyncPanel
                  pools={availableSymbolPools}
                  selectedPoolKey={effectiveSelectedPoolKey}
                  detail={selectedPoolDetail ?? null}
                  loading={selectedPoolResource.loading || selectedPoolResource.validating}
                  error={selectedPoolResource.error}
                  submitting={submitting || !syncEnabled}
                  onPoolChange={setSelectedPoolKey}
                  onSubmit={() => void runSync("pool")}
                  onManage={() => setPoolManagerOpen(true)}
                  onRetry={() => void selectedPoolResource.refresh()}
                />
              ) : syncMode === "single" ? (
                <div className="md-single-form">
                  <div className="bt-block-grid is-two">
                    <div>
                      <label className="bt-field-label">标的代码</label>
                      <InstrumentAutocomplete
                        value={syncSymbol}
                        onChange={(next) => {
                          setSyncSymbol(next);
                          setSyncInstrumentName("");
                        }}
                        onSelect={(result) => {
                          setSyncSymbol(result.symbol);
                          setSyncInstrumentName(result.name);
                        }}
                        knownInstruments={knownInstruments}
                        enableChartLink
                        placeholder="输入代码 / 名称，例如 1810.HK、SPY"
                        onSubmit={() => void runSync("single")}
                        size="middle"
                      />
                    </div>
                    <div>
                      <label className="bt-field-label">同步范围</label>
                      <div className="mr-sync-chip-row" aria-label="价格同步范围">
                        <span className="tag-pill tone-brand">env 配置</span>
                        <span className="mr-inline-note">{singleSyncHint}</span>
                      </div>
                    </div>
                  </div>

                  <div className="bt-submit-band">
                    <div className="bt-config-summary mr-runtime-config-summary" aria-label="当前运行配置">
                      <span>执行配置</span>
                      {runtimeConfig ? (
                        <>
                          <Tooltip title={`下载周期：${formatRuntimeIntervals(runtimeIntervals)}`}>
                            <span className="tag-pill tone-brand" tabIndex={0}>{formatRuntimeIntervals(runtimeIntervals)}</span>
                          </Tooltip>
                          <Tooltip
                            title={<div className="mr-runtime-config-tip"><strong>自动重算指标</strong><RuntimeConfigItemList items={runtimeIndicators} /><small>配置项：market_data_runtime.derivative.indicator_keys</small></div>}
                            classNames={{ root: "mr-runtime-config-tip-popup" }}
                          >
                            <span className="tag-pill tone-info" tabIndex={0}>指标 {runtimeIndicators.length} 项</span>
                          </Tooltip>
                          <Tooltip
                            title={<div className="mr-runtime-config-tip"><strong>自动计算信号</strong><RuntimeConfigItemList items={runtimeSignals} /><small>配置项：market_data_runtime.derivative.signal_keys</small></div>}
                            classNames={{ root: "mr-runtime-config-tip-popup" }}
                          >
                            <span className="tag-pill tone-success" tabIndex={0}>信号 {runtimeSignals.length} 个</span>
                          </Tooltip>
                          <Tooltip
                            title={<div className="mr-runtime-config-tip"><strong>配置来源</strong><span>{runtimeSource?.label}</span><small>配置节点：{runtimeSource?.node}</small></div>}
                            classNames={{ root: "mr-runtime-config-tip-popup" }}
                          >
                            <span className="tag-pill mr-runtime-source" tabIndex={0}>
                              <InfoCircleOutlined aria-hidden />
                              {runtimeSourceLabel}
                            </span>
                          </Tooltip>
                        </>
                      ) : (
                        <span className="tag-pill">正在读取配置</span>
                      )}
                    </div>
                    <Button
                      type="primary"
                      size="middle"
                      loading={submitting && syncMode === "single"}
                      disabled={!syncSymbol.trim()}
                      onClick={() => void runSync("single")}
                    >
                      同步价格并按配置重算
                    </Button>
                  </div>
                </div>
              ) : syncMode === "market" ? (
                <BatchSyncPanel
                  effectiveSelectedMarket={effectiveSelectedMarket}
                  marketSelectOptions={marketSelectOptions}
                  marketUniverseFreshness={marketUniverseFreshness}
                  submitting={submitting || !syncEnabled}
                  refreshingMarketUniverse={refreshingMarketUniverse}
                  onMarketChange={(market) => {
                    setSelectedMarket(market);
                    setMarketTickerPage(1);
                  }}
                  onRefreshMarketUniverse={(market) => void refreshMarketUniverse(market)}
                  onBatchSync={() => void runSync("market")}
                />
              ) : (
                <MacroSyncPanel
                  macroSubmitting={macroSubmitting}
                  macroSummary={macroSummary}
                  onMacroSync={(category) => void runMacroSync(category)}
                />
              )}
            </div>
          </section>

          <article className="mr-right-card mr-sample-card" aria-label={syncMode === "pool" ? "当前合约池覆盖" : "当前样本"}>
            <div className="mr-side-card-head">
              <div>
                <h3>{syncMode === "pool" ? "当前合约池覆盖" : `当前样本（${previewSymbol}）`}</h3>
                <span>
                  {syncMode === "pool"
                    ? `${selectedPoolDetail?.name ?? (effectiveSelectedPoolKey || "等待选择")} · ${selectedPoolDetail?.market_code || "多市场"}`
                    : `${previewName} · ${providerLabel} · ${previewInterval}`}
                </span>
              </div>
              <span className={`tag-pill ${syncMode === "pool" ? (selectedPoolMissingCount === 0 ? "tone-success" : "tone-warning") : (focusCoverage ? "tone-success" : "tone-warning")}`}>
                {syncMode === "pool"
                  ? (selectedPoolMissingCount === 0 ? "日 K 已覆盖" : `${selectedPoolMissingCount} 个待同步`)
                  : (focusCoverage ? "可回测" : "待补齐")}
              </span>
            </div>

            <div className="bt-block-grid is-four" aria-label="当前样本质量指标">
              {syncMode === "pool" ? (
                <>
                  <div className="mr-mini-cell is-compact"><span>池成员</span><strong>{(selectedPoolDetail?.symbol_count ?? 0).toLocaleString()}</strong></div>
                  <div className="mr-mini-cell is-compact"><span>已有日 K</span><strong>{selectedPoolCoveredCount.toLocaleString()}</strong></div>
                  <div className="mr-mini-cell is-compact"><span>待同步</span><strong>{selectedPoolMissingCount.toLocaleString()}</strong></div>
                  <div className="mr-mini-cell is-compact"><span>来源日期</span><strong>{selectedPoolDetail?.source_date || "—"}</strong></div>
                </>
              ) : (
                <>
                  <div className="mr-mini-cell is-compact"><span>覆盖区间</span><strong>{`${coverageStart} ~ ${coverageEnd}`}</strong></div>
                  <div className="mr-mini-cell is-compact"><span>K 线数量</span><strong>{focusBarCount.toLocaleString()}</strong></div>
                  <div className="mr-mini-cell is-compact"><span>最近同步</span><strong>{focusCoverage ? formatDateTime(focusCoverage.last_ingested_at) : "—"}</strong></div>
                  <div className="mr-mini-cell is-compact"><span>健康度</span><strong>{focusQualityPercent}</strong></div>
                </>
              )}
            </div>

            <div className="mr-quality-actions">
              {syncMode === "pool" ? (
                <>
                  <Button size="small" onClick={() => setPoolManagerOpen(true)}>管理合约池</Button>
                </>
              ) : (
                <>
                  <Button size="small" icon={<SearchOutlined />} onClick={openPreviewDiagnostics}>诊断当前样本</Button>
                  <IntentLink href={buildKlineHref({ symbol: previewSymbol, interval: previewInterval })}><Button size="small">进入 K 线页</Button></IntentLink>
                  {backtestsEnabled && (focusCoverage ? (
                    <IntentLink href={`/backtests?symbol=${encodeURIComponent(focusCoverage.symbol)}&interval=${encodeURIComponent(previewInterval)}`}>
                      <Button size="small" icon={<ExperimentOutlined />}>配置实验</Button>
                    </IntentLink>
                  ) : (
                    <Button size="small" icon={<ExperimentOutlined />} disabled title="先完成同步后才可配置实验">配置实验</Button>
                  ))}
                </>
              )}
            </div>
          </article>

          <FocusJobCard
            job={focusJob}
            onCancelJob={cancelIngestionJob}
            onForceStopJob={forceStopIngestionJob}
          />
        </div>

        {/* 第二段：数据浏览双栏（Ticker 榜 / 同步历史）。 */}
        <div className="mr-browse-row" aria-label="数据浏览工作台">
          {syncMode === "pool" ? (
            <SymbolPoolMembersPreview
              detail={selectedPoolDetail ?? null}
              coverages={coverages}
              loading={selectedPoolResource.loading || selectedPoolResource.validating}
              onManage={() => setPoolManagerOpen(true)}
            />
          ) : (
            <MarketTickerBoard
              selectedMarket={effectiveSelectedMarket}
              tickers={marketTickers}
              totalCount={marketTickersTotalCount}
              page={marketTickerPage}
              pageSize={10}
              loading={marketTickersResource.loading || marketTickersResource.validating}
              error={marketTickersResource.error}
              selectedSymbol={syncSymbol}
              onPageChange={setMarketTickerPage}
              onSelectTicker={(ticker) => {
                setSyncMode("single");
                setSyncSymbol(ticker.symbol);
                setSyncInstrumentName(ticker.name);
                setSyncInterval(ticker.interval || "1d");
              }}
              onRefresh={() => void marketTickersResource.refresh()}
            />
          )}

          <SyncRecentJobsSidebar
            id="market-data-sync-history"
            jobs={recentJobs}
            activeJobCount={activeJobCount}
            focusJobId={focusJob?.id ?? null}
            deletingIngestionJobs={deletingIngestionJobs}
            onDeleteAllJobs={deleteAllIngestionJobs}
            onCancelJob={cancelIngestionJob}
            onForceStopJob={forceStopIngestionJob}
            onDeleteJob={deleteIngestionJob}
            onOpenDiagnostics={openPreviewDiagnostics}
            onRebuildCoverage={rebuildCoverage}
          />
        </div>
      </section>

      <DiagnosticsDrawer
        open={diagnosticOpen}
        symbol={diagnosticSymbol}
        loading={diagnosticLoading}
        result={diagnosticResult}
        knownInstruments={knownInstruments}
        onClose={() => setDiagnosticOpen(false)}
        onSymbolChange={setDiagnosticSymbol}
        onLoad={() => void loadDiagnostic()}
        onEmptySubmit={() => messageApi.warning("请先选择或输入标的代码")}
        deleting={deletingMarketData}
        onDelete={(symbol) => void deleteSymbolData(symbol)}
      />

      <SymbolPoolManagerDrawer
        open={poolManagerOpen}
        initialPoolKey={effectiveSelectedPoolKey}
        onClose={() => setPoolManagerOpen(false)}
        onChanged={(poolKey) => {
          if (poolKey) setSelectedPoolKey(poolKey);
          void syncOptionsResource.refresh().then(() => fetchAllMarketUniverseFreshness()).then(map => {
            if (map) setMarketUniverseFreshness(map);
          });
          void selectedPoolResource.refresh();
        }}
      />

    </div>
  );
}
