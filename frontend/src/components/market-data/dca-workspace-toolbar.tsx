"use client";
import { Button } from "antd";
import type { StrategyKey } from "@/lib/dca-scenarios";
import { DCA_STRATEGIES, strategyLabel } from "./dca-format";
import type { DcaWorkspace } from "@/hooks/use-dca-workspace";
import { KlineScenarioControls } from "./kline-scenario-controls";
import { DCA_INVESTMENT_MODES, type DcaInvestmentMode } from "@/lib/dca-investment-mode";

export function DcaWorkspaceToolbar({ workspace }: { workspace: DcaWorkspace }) {
  return <section className="dca-workspace-toolbar" aria-label="定投工作区" data-dca-mode={workspace.mode}>
    <select className="dca-chart-strategy-select" aria-label="定投算法" title="选择当前研究的图表算法"
      value={workspace.selectedStrategy} disabled={!workspace.symbol}
      onChange={event => workspace.setSelectedStrategy(event.target.value as StrategyKey)}>
      {DCA_STRATEGIES.map(key => <option key={key} value={key}>{strategyLabel(key, workspace.mode === "scenario" ? workspace.scenarioWorkspace.state.submitted?.parameters.reference_symbol : workspace.exitOverlay.parameters.reference_symbol)}</option>)}
    </select>
    <span className="dca-investment-mode-control" title={`${DCA_INVESTMENT_MODES.find(item => item.value === workspace.investmentMode)?.label}；历史立即重算，模拟与胜率需重新计算`}>
      <span aria-hidden="true">{workspace.investmentMode === "amount" ? "定额金额" : workspace.investmentMode === "ideal_amount" ? "理想金额" : "定额股数"}</span>
      <span aria-hidden="true" className="dca-investment-mode-arrow">▾</span>
    <select className="dca-investment-mode-select" aria-label="定投投入模式"
      value={workspace.investmentMode} disabled={!workspace.symbol || (workspace.mode === "history" && !workspace.context) || (workspace.mode === "scenario" && workspace.scenarioWorkspace.state.loading) || (workspace.mode === "rolling" && workspace.rollingWorkspace.status === "running")}
      onChange={event => workspace.setInvestmentMode(event.target.value as DcaInvestmentMode)}>
      {DCA_INVESTMENT_MODES.map(item => <option key={item.value} value={item.value}>{item.label}</option>)}
    </select>
    </span>
    {workspace.mode !== "scenario" && <>
      {workspace.mode === "history" && <Button size="small" type={workspace.showTrades ? "primary" : "default"} aria-label="显示定投买入点" aria-pressed={workspace.showTrades}
        disabled={!workspace.chartEnabled} title="显示或收起定投买入、跳过标记与收益图层" onClick={workspace.toggleTrades}>买入点</Button>}
      <Button size="small" type={workspace.exitOverlay.visible ? "primary" : "default"} aria-label="显示盈利退出窗口" aria-pressed={workspace.exitOverlay.visible}
        disabled={!workspace.chartEnabled} title="日 K 主图回本参考线与盈亏时间带，不增加副图" onClick={workspace.exitOverlay.toggle}>盈利窗口</Button>
    </>}
    {workspace.mode === "scenario" && <KlineScenarioControls workspace={workspace} presentation="controls" />}
    {workspace.scenarioWorkspace.state.loading && <span className="dca-compact-status" role={workspace.panelOpen && workspace.mode === "scenario" ? "status" : "progressbar"}
      aria-label={workspace.panelOpen && workspace.mode === "scenario" ? undefined : "情景模拟计算进度"}
      aria-valuemin={workspace.panelOpen && workspace.mode === "scenario" ? undefined : 0}
      aria-valuemax={workspace.panelOpen && workspace.mode === "scenario" ? undefined : 100}
      aria-valuenow={workspace.panelOpen && workspace.mode === "scenario" ? undefined : Math.min(99, Math.floor((workspace.scenarioWorkspace.state.progress?.completed ?? 0) / (workspace.scenarioWorkspace.state.progress?.total || 800) * 100))}>
      模拟计算 {workspace.scenarioWorkspace.state.progress?.completed ?? 0}/{workspace.scenarioWorkspace.state.progress?.total ?? 800}
    </span>}
    {workspace.scenarioWorkspace.state.error && <span className="dca-compact-status" role="alert" title={workspace.scenarioWorkspace.state.error}>模拟失败</span>}
    {workspace.rollingWorkspace.status === "running" && <span className="dca-compact-status" role="status">胜率计算 {workspace.rollingWorkspace.completed}/{workspace.rollingWorkspace.total}</span>}
  </section>;
}
