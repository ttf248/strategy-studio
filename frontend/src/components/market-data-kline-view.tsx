"use client";

import { useKlineWorkspace } from "@/components/market-data/use-kline-workspace";


import { EMPTY_SIGNAL_SEGMENTS } from "@/components/market-data/kline-view-model";

import { ThemedECharts as ReactECharts } from "@/components/themed-echarts";


import { FullscreenExitOutlined, FullscreenOutlined, MenuFoldOutlined, MenuUnfoldOutlined, MoreOutlined } from "@ant-design/icons";
import { Alert, Button, Skeleton, Drawer } from "antd";



import { InstrumentAutocomplete } from "@/components/instrument-autocomplete";
import { KlineTradingChart } from "@/components/market-data/kline-trading-chart";



import dynamic from "next/dynamic";
import { useState } from "react";
import { ChartToolSegment, KlinePopover } from "@/components/market-data/kline-toolbar-controls";





import { InlineErrorBanner } from "@/components/platform-ui";







const DcaResearchPanel = dynamic(() => import("@/components/market-data/dca-research-panel").then((mod) => mod.DcaResearchPanel));
const DcaWorkspaceToolbar = dynamic(() => import("@/components/market-data/dca-workspace-toolbar").then((mod) => mod.DcaWorkspaceToolbar));

export function MarketDataKlineView() {
  const [noticeDismissed, setNoticeDismissed] = useState(false);
  const {
    dcaEnabled,
    capabilityNotice,
    isChartFullscreen,
    contentError,
    refreshAll,
    summary,
    activeSymbol,
    focusStamp,
    symbolInput,
    setSymbolInput,
    commitSymbol,
    knownInstruments,
    viewMode,
    intervalToolbarOptions,
    selectedInterval,
    commitIntervalChange,
    compactSettings,
    settingsOpen,
    setSettingsOpen,
    advancedSettings,
    contextActions,
    setToolbarTarget,
    setTimeRangeTarget,
    dcaWorkspace,
    dataPanelVisible,
    panelTitle,
    closeResearchPanel,
    setDataOverlayOpen,
    setDataExpanded,
    setIsDataPanelCollapsed,
    lastPanel,
    showResearchPanel,
    showDataPanel,
    setIsChartFullscreen,
    klineContextResource,
    compactPanel,
    chartPlaceholder,
    macroChartOption,
    displayedBars,
    toolbarTarget,
    timeRangeTarget,
    statusTarget,
    displayedIndicators,
    priceChartMode,
    indicatorPreset,
    resolvedSignalPreset,
    activeSignalKeys,
    displayedSignals,
    signalSegmentsResource,
    focusEventDate,
    setVisibleKlineRange,
    dataExpanded,
    panelNavigation,
    dataOverlayOpen,
    sidebarContent,
  } = useKlineWorkspace();

  return (
    <div className={`page-stack kline-page-shell${isChartFullscreen ? " is-workspace-fullscreen" : ""}`}>
      {capabilityNotice && !noticeDismissed && <Alert type="info" showIcon closable title={capabilityNotice} onClose={() => setNoticeDismissed(true)} />}
      {contentError ? <InlineErrorBanner message={contentError} onRetry={() => void refreshAll()} /> : null}
      <div className="kline-workbench kline-terminal">
        <section className="section-card kline-command-card" aria-label="行情研究上下文">
          <div className="kline-context-row" role="toolbar" aria-label="行情设置">
            <div className="kline-instrument-control" title={`${summary?.instrument_name ?? activeSymbol} · ${focusStamp}`}>
              <InstrumentAutocomplete value={symbolInput} onChange={setSymbolInput} onSelect={(result) => commitSymbol(result.symbol)} onSubmit={(raw) => commitSymbol(raw)}
                knownInstruments={knownInstruments} lookupLocal placeholder="搜索合约代码 / 名称" />
              {summary?.instrument_name && <span className="kline-instrument-name">{summary.instrument_name}</span>}
            </div>
            {viewMode !== "macro" && <ChartToolSegment label="周期" options={intervalToolbarOptions} value={selectedInterval} onChange={commitIntervalChange} />}
            {compactSettings ? <KlinePopover trigger="click" open={settingsOpen} onOpenChange={setSettingsOpen} placement="bottomRight" content={advancedSettings}>
              <Button size="small" aria-label="更多设置" icon={<MoreOutlined />} /></KlinePopover> : advancedSettings}
            {!compactSettings && contextActions}
          </div>
          <div className="kline-tools-row">
            <div className="kline-tools-scroll">
              <div ref={setToolbarTarget} className="kline-chart-tools-slot" />
              <span ref={setTimeRangeTarget} />
              {dcaEnabled && viewMode !== "macro" && <DcaWorkspaceToolbar workspace={dcaWorkspace} onOpenRolling={() => showResearchPanel("rolling")} />}
            </div>
            <div className="kline-view-actions" role="toolbar" aria-label="图表视图工具栏">
              <Button size="small" className="kline-panel-toggle" icon={dataPanelVisible || dcaWorkspace.panelOpen ? <MenuFoldOutlined /> : <MenuUnfoldOutlined />}
                aria-label={dataPanelVisible || dcaWorkspace.panelOpen ? (dcaWorkspace.panelOpen ? "收起定投面板" : "收起数据面板") : panelTitle === "研究数据" ? "展开数据面板" : "展开定投面板"}
                title={`${dataPanelVisible || dcaWorkspace.panelOpen ? "收起" : "展开"}${panelTitle}`} aria-expanded={dataPanelVisible || dcaWorkspace.panelOpen}
                aria-controls={dcaWorkspace.panelOpen || (!dataPanelVisible && panelTitle !== "研究数据") ? "dca-research-panel" : "kline-data-panel"}
                onClick={() => {
                  if (dcaWorkspace.panelOpen) closeResearchPanel();
                  else if (dataPanelVisible) { setDataOverlayOpen(false); setDataExpanded(false); setIsDataPanelCollapsed(true); }
                  else if (dcaEnabled && lastPanel !== "data" && viewMode !== "macro") showResearchPanel(lastPanel);
                  else showDataPanel();
                }}>{dataPanelVisible || dcaWorkspace.panelOpen ? "收起面板" : "展开面板"}</Button>
              <Button size="small" icon={isChartFullscreen ? <FullscreenExitOutlined /> : <FullscreenOutlined />} aria-label={isChartFullscreen ? "退出全屏" : "全屏看图"}
                title={isChartFullscreen ? "退出全屏（Esc）" : "全屏看图"} aria-pressed={isChartFullscreen}
                onClick={() => { dcaWorkspace.closePanel(); setDataOverlayOpen(false); setDataExpanded(false); setIsChartFullscreen((value) => !value); }}><span className="kline-fullscreen-label">{isChartFullscreen ? "退出全屏" : "全屏"}</span></Button>
            </div>
          </div>
        </section>

        {klineContextResource.loading && !summary && viewMode !== "macro" && activeSymbol ? (
          <section className="section-card kline-bottom-drawer">
            <header className="kline-drawer-head">
              <div>
                <h3>信号闭环</h3>
                <p>正在读取当前研究信号的闭环区间与收益摘要。</p>
              </div>
            </header>
            <div className="kline-state-skeleton">
              <Skeleton active paragraph={{ rows: 5 }} />
            </div>
          </section>
        ) : null}

          <div className={`kline-terminal-grid${dcaWorkspace.panelOpen && !isChartFullscreen && !compactPanel ? " has-dca-panel" : ""}${!dataPanelVisible && !dcaWorkspace.panelOpen || isChartFullscreen || compactPanel ? " is-data-panel-collapsed" : ""}`}>
            <main className="kline-terminal-main">
              {chartPlaceholder ?? (
              <div
                className={`chart-frame kline-chart-frame kline-chart-frame-terminal${dcaWorkspace.chartStrategy && dcaWorkspace.chartEnabled ? " has-dca" : ""}`}
                data-testid={viewMode === "macro" ? "kline-primary-chart" : undefined}
              >
                {viewMode === "macro" && macroChartOption ? (
                  <ReactECharts className="kline-macro-chart" option={macroChartOption} notMerge lazyUpdate />
                ) : viewMode !== "macro" && displayedBars.length > 0 ? (
                  <KlineTradingChart
                    key={activeSymbol}
                    toolbarTarget={toolbarTarget}
                    timeRangeTarget={timeRangeTarget}
                    statusTarget={statusTarget}
                    bars={displayedBars}
                    indicatorSeries={displayedIndicators}
                    interval={selectedInterval}
                    chartMode={priceChartMode}
                    indicatorPreset={indicatorPreset}
                    signalPreset={resolvedSignalPreset}
                    activeSignalKeys={activeSignalKeys}
                    signalSeries={displayedSignals}
                    signalSegments={signalSegmentsResource.data?.items ?? EMPTY_SIGNAL_SEGMENTS}
                    signalSegmentsLoading={signalSegmentsResource.loading}
                    signalSegmentsError={signalSegmentsResource.error}
                    initialFocusBarTime={focusEventDate}
                    onVisibleRangeChange={setVisibleKlineRange}
                    dcaWorkspace={dcaEnabled ? dcaWorkspace : undefined}
                  />
                ) : (
                  <div className="rd-deferred-loading">
                    <span>{viewMode === "macro" ? "暂无宏观数据" : "暂无价格可视化数据"}</span>
                  </div>
                )}
              </div>
              )}

            </main>

            {compactPanel || isChartFullscreen || dataExpanded ? <Drawer title={panelNavigation} aria-label="研究数据" aria-labelledby="" rootClassName={`kline-data-drawer${dataExpanded ? " is-reading" : ""}`} closable={{ placement: "end" }} open={(dataOverlayOpen || dataExpanded) && !dcaWorkspace.panelOpen} focusable={{ focusTriggerAfterClose: !dcaWorkspace.panelOpen }}
              {...(dataExpanded ? { motion: { motionAppear: false, motionEnter: false, motionLeave: false }, maskMotion: { motionAppear: false, motionEnter: false, motionLeave: false } } : {})}
              onClose={() => { setDataOverlayOpen(false); setDataExpanded(false); }} styles={{ wrapper: { width: dataExpanded ? "min(1200px, calc(100vw - 32px))" : "min(var(--kline-sidebar-width), 100vw)" }, header: { padding: "3px 6px" }, body: { padding: 10, overflow: "hidden" } }}>
              <div id="kline-data-panel" className="kline-market-sidebar" aria-label="信号数据面板"><div id="kline-panel-content-data" role="tabpanel" aria-label="研究数据" className="kline-data-panel-body">{sidebarContent}</div></div>
            </Drawer> : <aside id="kline-data-panel" className="kline-market-sidebar" aria-label="信号数据面板" hidden={!dataPanelVisible}>
              <header className="kline-data-panel-header">{panelNavigation}</header>
              <div id="kline-panel-content-data" role="tabpanel" aria-label="研究数据" className="kline-data-panel-body">{sidebarContent}</div>
            </aside>}
            {dcaEnabled && <DcaResearchPanel key={activeSymbol} workspace={{ ...dcaWorkspace, closePanel: closeResearchPanel, locateTrade: (row) => {
              if (selectedInterval !== "1d") commitIntervalChange("1d");
              if (compactPanel || dcaWorkspace.state.expanded || isChartFullscreen) {
                setDataOverlayOpen(false);
                setIsDataPanelCollapsed(true);
              }
              dcaWorkspace.locateTrade(row);
            } }} fullscreen={isChartFullscreen} navigation={panelNavigation} />}
          </div>

      </div>
    </div>
  );
}
