"use client";
import { Button, Select, Tooltip } from "antd";
import { DCA_STRATEGIES, strategyLabel } from "./dca-format";
import type { DcaWorkspace } from "@/hooks/use-dca-workspace";
import { DCA_INVESTMENT_MODES } from "@/lib/dca-investment-mode";

export function DcaWorkspaceToolbar({ workspace, onOpenRolling }: { workspace: DcaWorkspace; onOpenRolling?: () => void }) {
  return <section className="dca-workspace-toolbar" aria-label="定投工作区" data-dca-mode={workspace.mode}>
    <Select size="small" variant="filled" popupMatchSelectWidth={false} aria-label="定投算法" className="dca-chart-algorithm"
      value={workspace.selectedStrategy} disabled={!workspace.symbol} onChange={workspace.setSelectedStrategy}
      options={DCA_STRATEGIES.map(value => ({ value, label: strategyLabel(value, workspace.exitOverlay.parameters.reference_symbol) }))} />
    <Select size="small" variant="filled" popupMatchSelectWidth={false} aria-label="定投投入模式"
      value={workspace.investmentMode} disabled={!workspace.symbol || (workspace.mode === "history" && !workspace.context) || (workspace.mode === "rolling" && workspace.rollingWorkspace.status === "running")}
      onChange={workspace.setInvestmentMode} options={DCA_INVESTMENT_MODES.map(item => ({ value: item.value,
        label: item.value === "amount" ? "定额金额" : item.value === "ideal_amount" ? "理想金额" : "定额股数" }))} />
    {workspace.mode === "history" && <Button size="small" type={workspace.showTrades ? "primary" : "default"} aria-label="显示定投买入点" aria-pressed={workspace.showTrades}
      disabled={!workspace.chartEnabled} title="显示或收起定投买入、跳过标记与收益图层" onClick={workspace.toggleTrades}>买入点</Button>}
    <Tooltip title="在主图叠加扣除卖出成本后的实时清仓收益率曲线与回本参考线"><Button size="small" type={workspace.exitOverlay.visible ? "primary" : "default"} aria-label="显示清仓曲线" aria-pressed={workspace.exitOverlay.visible}
      disabled={!workspace.chartEnabled} onClick={workspace.exitOverlay.toggle}>清仓曲线</Button></Tooltip>
    <Button size="small" type={workspace.panelOpen && workspace.mode === "rolling" ? "primary" : "default"} aria-label="打开滚动回测"
      aria-pressed={workspace.panelOpen && workspace.mode === "rolling"} disabled={!workspace.symbol}
      title="基于全历史数据回测多久能回本以及各持有期限到期收益分布"
      onClick={() => (onOpenRolling ? onOpenRolling() : workspace.openPanel(workspace.state.panels.rolling, { mode: "rolling" }))}>滚动回测</Button>
    {workspace.rollingWorkspace.status === "running" && <span className="dca-compact-status" role="status">回测计算 {workspace.rollingWorkspace.completed}/{workspace.rollingWorkspace.total}</span>}
  </section>;
}
