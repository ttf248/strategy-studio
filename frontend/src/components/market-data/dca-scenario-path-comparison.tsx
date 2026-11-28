"use client";
import type { DcaWorkspace } from "@/hooks/use-dca-workspace";
import { useDcaResource } from "@/hooks/use-dca-comparison";
import type { ScenarioDetails, StrategyKey } from "@/lib/dca-scenarios";
import { DCA_STRATEGIES, formatNumber, formatPercent, strategyLabel, returnClass } from "./dca-format";

function PathRow({ workspace, strategy }: { workspace: DcaWorkspace; strategy: StrategyKey }) {
  const { state, effectivePath } = workspace.scenarioWorkspace;
  const available = state.result?.scenarios.find((s) => s.key === state.scenario)?.strategies.find((s) => s.strategy === strategy);
  const request = state.submitted && effectivePath != null && available?.status === "ok"
    ? { ...state.submitted, scenario: state.scenario, path_id: effectivePath, strategy } : null;
  const cached = useDcaResource<ScenarioDetails>("/api/market-data/dca-scenario-details", request,
    state.strategy !== strategy && workspace.panelOpen && workspace.panelView === "data" && workspace.mode === "scenario" && workspace.state.tabs.scenario === "overview");
  const resource = state.strategy === strategy ? workspace.scenarioWorkspace.detail : cached;
  const result = resource.data?.details.result;
  return <tr><th><button aria-pressed={state.strategy === strategy} onClick={() => workspace.setSelectedStrategy(strategy)}>{strategyLabel(strategy, state.submitted?.parameters.reference_symbol)}</button></th>
    {result ? <><td className={returnClass(result.profit)}>{formatNumber(result.profit)}</td><td>{formatPercent(result.return_pct)}</td><td>{result.buy_count} / {result.skip_count}</td></>
      : <td colSpan={3}>{available?.reason ?? resource.error ?? "计算中…"}{resource.error && <button onClick={resource.refresh}>重试</button>}</td>}</tr>;
}
export function DcaScenarioPathComparison({ workspace }: { workspace: DcaWorkspace }) {
  return <div className="dca-path-comparison"><table><thead><tr><th>算法</th><th>未来盈亏</th><th>收益率</th><th>买入 / 跳过</th></tr></thead>
    <tbody>{DCA_STRATEGIES.map((strategy) => <PathRow key={strategy} strategy={strategy} workspace={workspace} />)}</tbody></table></div>;
}
