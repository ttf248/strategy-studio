"use client";

import { type InsightTabKey, useSignalWorkspace } from "@/components/signals/use-signal-workspace";

import { Tabs } from "antd";



import { InlineErrorBanner } from "@/components/platform-ui";


import { SignalKpiTable } from "./signals/kpi-table";
import { SignalSegmentTable } from "./signals/segment-table";


import { SignalToolbar } from "./signals/toolbar";


// useApiResource 还在加载时 market_options 为 undefined；提到模块级让
// 父组件 → SignalToolbar 的 marketOptions prop 引用稳定，避免子组件每渲染
// 都重生成空数组。
const EMPTY_MARKET_OPTIONS: { key: string; label: string }[] = [];
function RecentSignalSegmentPanel() {
  const {
    contextHolder,
    modalHolder,
    gridClassName,
    itemsWithBenchmark,
    resource,
    useDateWindow,
    useYearWindow,
    startDate,
    endDate,
    startYear,
    endYear,
    days,
    handleSegmentRefresh,
    page,
    pageSize,
    sort,
    handleSegmentPageChange,
    handleSegmentSortChange,
    insightContainerRef,
    activeInsightTab,
    insightTabItems,
    setActiveInsightTab,
    sidebarMode,
    cycleSidebarMode,
    optionsResource,
    selectedSignalKey,
    selectedScope,
    closedFilter,
    direction,
    eventTypeFilter,
    minHoldingDays,
    minReturn,
    minWinRate,
    minSignalCount,
    signalOptions,
    scopeOptions,
    eventTypeOptions,
    presetOptions,
    activePresetId,
    selectedPresetName,
    savingPreset,
    deletingPresetId,
    setDays,
    setStartYear,
    setEndYear,
    setStartDate,
    setEndDate,
    handleClearDateRange,
    setSelectedSignalKey,
    setSelectedScope,
    setClosedFilter,
    setDirection,
    setEventTypeFilter,
    setMinHoldingDays,
    setMinReturn,
    setMinWinRate,
    setMinSignalCount,
    handleToolbarSortChange,
    handleSelectPreset,
    handleSavePresetClick,
    handleDeletePreset,
    capitalLimits,
    handleCapitalLimitChange,
    summary,
    windowDescriptor,
    summaryResource,
    groupedSummaryEntries,
  } = useSignalWorkspace();


  return (
    <div className="signal-page-stack signal-workbench">
      {contextHolder}
      {modalHolder}
      <div className={gridClassName}>
        <div className="signal-workbench-primary">
          <div className="signal-workbench-main">
            <SignalSegmentTable
              items={itemsWithBenchmark}
              symbolSummaries={resource.data?.page_symbol_summaries}
              loading={resource.loading}
              error={resource.error}
              useDateWindow={useDateWindow}
              useYearWindow={useYearWindow}
              startDate={startDate}
              endDate={endDate}
              startYear={startYear}
              endYear={endYear}
              days={days}
              onRefresh={handleSegmentRefresh}
              page={resource.data?.page ?? page}
              pageSize={resource.data?.page_size ?? pageSize ?? 16}
              total={resource.data?.total ?? resource.data?.count ?? 0}
              sort={sort}
              onPageChange={handleSegmentPageChange}
              onSortChange={handleSegmentSortChange}
            />
          </div>
          <div className="signal-workbench-secondary" ref={insightContainerRef}>
            <Tabs
              className="signal-insight-tabs"
              activeKey={activeInsightTab ?? ""}
              items={insightTabItems}
              onChange={(key) => setActiveInsightTab(key as InsightTabKey)}
            />
            {activeInsightTab === null ? (
              <section className="signal-card signal-insight-placeholder">
                <header className="signal-card-header">
                  <strong>次级洞察</strong>
                  <small>选择页签后按当前筛选条件加载收益曲线或交易记录。</small>
                </header>
                <div className="signal-equity-chart-empty">当前未加载次级数据。</div>
              </section>
            ) : null}
          </div>
        </div>
        {sidebarMode === "hidden" ? (
          // 隐藏态：父容器内渲染一只『显示侧栏』按钮维持三态循环可达性，
          // 不依赖 SignalToolbar 自身（侧栏整体已不在 DOM 中）。
          <button
            type="button"
            className="signal-toolbar-toggle signal-toolbar-toggle-floating"
            onClick={cycleSidebarMode}
            aria-label="显示筛选侧栏"
            aria-expanded={false}
          >
            <span className="signal-toolbar-toggle-caret" aria-hidden>▸</span>
            <span>显示筛选</span>
          </button>
        ) : (
          <aside className="signal-workbench-sidebar">
            {optionsResource.error ? (
              <InlineErrorBanner
                message={`筛选目录读取失败：${optionsResource.error}`}
                retryLabel="重新读取筛选目录"
                onRetry={() => void optionsResource.refresh()}
              />
            ) : null}
            <SignalToolbar
              sidebarMode={sidebarMode}
              onCycleSidebarMode={cycleSidebarMode}
              days={days}
              startYear={startYear}
              endYear={endYear}
              startDate={startDate}
              endDate={endDate}
              useDateWindow={useDateWindow}
              useYearWindow={useYearWindow}
              selectedSignalKey={selectedSignalKey}
              selectedScope={selectedScope}
              closedFilter={closedFilter}
              direction={direction}
              eventTypeFilter={eventTypeFilter}
              minHoldingDays={minHoldingDays}
              minReturn={minReturn}
              minWinRate={minWinRate}
              minSignalCount={minSignalCount}
              sort={sort}
              signalOptions={signalOptions}
              scopeOptions={scopeOptions}
              eventTypeOptions={eventTypeOptions}
              presetOptions={presetOptions}
              activePresetId={activePresetId}
              selectedPresetName={selectedPresetName}
              savingPreset={savingPreset}
              deletingPresetId={deletingPresetId}
              onDaysChange={setDays}
              onStartYearChange={setStartYear}
              onEndYearChange={setEndYear}
              onStartDateChange={setStartDate}
              onEndDateChange={setEndDate}
              onClearDateRange={handleClearDateRange}
              onSignalKeyChange={setSelectedSignalKey}
              onScopeChange={setSelectedScope}
              onClosedFilterChange={setClosedFilter}
              onDirectionChange={setDirection}
              onEventTypeChange={setEventTypeFilter}
              onMinHoldingDaysChange={setMinHoldingDays}
              onMinReturnChange={setMinReturn}
              onMinWinRateChange={setMinWinRate}
              onMinSignalCountChange={setMinSignalCount}
              onSortChange={handleToolbarSortChange}
              onSelectPreset={handleSelectPreset}
              onSavePreset={handleSavePresetClick}
              onDeletePreset={handleDeletePreset}
              capitalLimits={capitalLimits}
              marketOptions={optionsResource.data?.market_options ?? resource.data?.market_options ?? EMPTY_MARKET_OPTIONS}
              onCapitalLimitChange={handleCapitalLimitChange}
            />
            <SignalKpiTable
              summary={summary}
              windowDescriptor={windowDescriptor}
              totalCount={summaryResource.data?.count ?? resource.data?.count ?? 0}
              signalEntries={groupedSummaryEntries.signalEntries}
              marketEntries={groupedSummaryEntries.marketEntries}
              capitalExcludedCount={summaryResource.data?.capital_excluded_count}
              capitalExcludedByCurrency={summaryResource.data?.capital_excluded_by_currency}
            />
          </aside>
        )}
      </div>
    </div>
  );
}

export function SignalsPreviewView() {
  return (
    <div className="page-stack">
      <RecentSignalSegmentPanel />
    </div>
  );
}
