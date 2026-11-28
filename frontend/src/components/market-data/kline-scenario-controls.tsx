"use client";

import { useState, type SelectHTMLAttributes } from "react";
import { Button } from "antd";
import { DownOutlined, ExperimentOutlined, InfoCircleOutlined } from "@ant-design/icons";
import type { DcaWorkspace } from "@/hooks/use-dca-workspace";
import type { ScenarioKey } from "@/lib/dca-scenarios";
import { KlinePopover } from "./kline-toolbar-controls";
import { DcaScenarioProgress } from "./dca-scenario-progress";
import { formatNumber, formatPercent, returnClass, signedNumber } from "./dca-format";

function ScenarioField({ label, ...props }: SelectHTMLAttributes<HTMLSelectElement> & { label: string }) {
  return <label className="kline-scenario-field"><span>{label}</span>
    <span className="kline-scenario-select"><select {...props} /><DownOutlined aria-hidden /></span>
  </label>;
}

function ScenarioMetric({ label, value, rate, currency, selected, caption }: {
  label: string; value: number | null; rate: number | null; currency: string; selected: boolean; caption: string;
}) {
  return <div className={`kline-scenario-metric ${returnClass(value)}${selected ? " is-selected" : ""}`} aria-label={label}>
    <dt><span>{label}</span><span className="kline-scenario-currency">{currency}</span></dt>
    <dd className="kline-scenario-metric-value">{signedNumber(value)}</dd>
    <dd className="kline-scenario-metric-meta"><span className="kline-scenario-rate">{rate != null && rate > 0 ? "+" : ""}{formatPercent(rate)}</span>
      <span>{selected ? "副图当前口径" : caption}</span></dd>
  </div>;
}

function ScenarioNotes() {
  const [open, setOpen] = useState(false);
  return <KlinePopover open={open} onOpenChange={setOpen} trigger={["hover", "click"]} placement="bottomRight"
    content={<div className="kline-scenario-notes"><strong>模拟数据与收益口径</strong><dl>
      <div><dt>起始价格</dt><dd>以估值日最新历史收盘价作为起点，与持仓成本、均线参考价格分开。首根模拟开盘等于该收盘价，首日收盘按情景涨跌变化。图上接缝统一使用主图复权口径，历史跳空保留。</dd></div>
      <div><dt>价格与成交量</dt><dd>条件假设，非真实行情。后续模拟开盘承接前收，高低价取开收区间；未模拟日内振幅，成交量按历史中位数假设。</dd></div>
      <div><dt>未来与累计盈亏</dt><dd>未来盈亏从估值日开始计算；累计总盈亏包含已有持仓的浮盈亏。数据卡展示所选实际路径的期末结果，副图可查看每日变化。</dd></div>
      <div><dt>路径与交易点</dt><dd>P10 / P50 / P90 附近均为实际生成路径，不是逐日分位数拼接线。实心点买入、空心点跳过；悬停查看资金明细，密集处可放大。</dd></div>
    </dl></div>}>
    <button type="button" className="kline-scenario-notes-trigger" aria-label="查看模拟口径" aria-expanded={open}><InfoCircleOutlined />模拟口径</button>
  </KlinePopover>;
}

export function KlineScenarioControls({ workspace, presentation }: {
  workspace: DcaWorkspace; presentation: "controls" | "summary";
}) {
  const scenario = workspace.scenarioWorkspace;
  const { state, update, detail, effectivePath } = scenario;
  if (workspace.mode !== "scenario") return null;
  if (!state.loading && !state.result && !state.error && !state.progress) return null;
  const active = state.result?.scenarios.find((item) => item.key === state.scenario);
  const selected = active?.strategies.find((item) => item.strategy === state.strategy);
  const representatives = selected?.representatives;
  const metrics = workspace.scenarioActive && !detail.loading && !detail.error && selected?.status !== "unavailable" ? detail.data?.details.result : null;
  const currency = detail.data?.context.currency ?? state.result?.context.currency ?? "";
  const pathError = detail.error ?? (selected?.status === "unavailable" ? selected.reason : null);
  const showProgress = state.loading || state.error || !state.result;
  if (presentation === "controls") return state.result ? <>
    <KlinePopover trigger="click" placement="bottomLeft" content={<div className="kline-scenario-fields">
        <ScenarioField label="市场情景" aria-label="图上情景" value={state.scenario} onChange={(e) => update({ scenario: e.target.value as ScenarioKey, pathId: null })}>
          {state.result.scenarios.map((item) => <option key={item.key} value={item.key}>{item.label}</option>)}
        </ScenarioField>
        <ScenarioField label="代表路径" aria-label="图上代表路径" value={effectivePath ?? ""} onChange={(e) => update({ pathId: Number(e.target.value) })} disabled={!representatives}>
          {representatives && Object.entries(representatives).map(([q, id]) => <option key={q} value={id}>{q.toUpperCase()} 附近 · #{id}</option>)}
          {effectivePath != null && representatives && !Object.values(representatives).includes(effectivePath) && <option value={effectivePath}>固定路径 #{effectivePath}</option>}
        </ScenarioField>
        <ScenarioField label="副图收益口径" aria-label="情景收益口径" value={state.returnBasis} onChange={(e) => update({ returnBasis: e.target.value as "future" | "total" })}>
          <option value="future">未来期间盈亏</option><option value="total">累计总盈亏（含旧仓）</option>
        </ScenarioField>
      </div>}>
      <Button size="small" aria-label="情景与路径设置">{active?.label ?? "情景与路径"} ▾</Button>
    </KlinePopover>
  </> : null;
  return <section className="kline-scenario-controls" aria-label="K线情景模拟控制">
    <header className="kline-scenario-header">
      <div className="kline-scenario-heading"><span className="kline-scenario-icon"><ExperimentOutlined aria-hidden /></span>
        <div><div className="kline-scenario-title"><strong>{workspace.scenarioActive ? "未来情景模拟" : "已有持仓情景"}</strong>
          <span className="kline-scenario-badge">{state.loading ? "计算中" : workspace.scenarioActive ? "假设推演" : "历史视图"}</span></div>
          <span className="kline-scenario-subtitle">{state.result ? `估值日 ${state.result.context.valuation_date} · 起始收盘 ${formatNumber(state.result.context.price)} ${currency} · 模拟 ${state.result.months} 个月` : "基于已有持仓，比较不同市场走势"}</span>
        </div>
      </div>
      {state.loading && <div className="kline-scenario-actions">
        <Button size="small" onClick={() => { scenario.cancelRequest(); update({ loading: false }); }}>取消计算</Button>
      </div>}
    </header>
    {showProgress && <DcaScenarioProgress state={state} />}
    {state.error && <p className="kline-scenario-message is-error" role="alert"><InfoCircleOutlined />{state.error}</p>}
    {state.result && <>
      <div className="kline-scenario-workbench">
      {workspace.scenarioActive && <div className="kline-scenario-result">
        {detail.loading ? <div className="kline-scenario-path-loading" role="status"><span className="kline-scenario-loading-dot" />正在加载路径行情与交易…</div>
          : pathError ? <div className="kline-scenario-message is-error" role="alert">{pathError}{detail.error && <Button size="small" onClick={detail.refresh}>重试路径</Button>}</div>
          : metrics && <dl className="kline-scenario-metrics" aria-label="所选路径期末收益">
            <ScenarioMetric label="本路径未来盈亏" value={metrics.profit} rate={metrics.return_pct} currency={currency} selected={state.returnBasis === "future"} caption="从估值日开始" />
            <ScenarioMetric label="累计总盈亏" value={metrics.total_profit} rate={metrics.total_return_pct} currency={currency} selected={state.returnBasis === "total"} caption="含旧仓浮盈亏" />
          </dl>}
      </div>}
      </div>
      <footer className="kline-scenario-footer">
        <div className="kline-scenario-context"><span>实际路径 <b>#{effectivePath ?? "—"}</b></span><span>期末 {state.result.dates.at(-1)}</span></div>
        <div className="kline-scenario-footer-tools"><span className="kline-scenario-marker-key"><i className="is-buy" />买入<i className="is-skip" />跳过</span><ScenarioNotes /></div>
      </footer>
    </>}
  </section>;
}
