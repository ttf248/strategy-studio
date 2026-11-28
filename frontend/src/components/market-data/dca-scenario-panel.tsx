"use client";

import { ThemedECharts as ReactECharts } from "@/components/themed-echarts";

import { useState } from "react";
import { Alert, Button, Segmented, Table } from "antd";
import type { TableColumnsType } from "antd";
import { apiStream } from "@/lib/api";
import type { DcaEquityPoint } from "@/lib/api-types/dca";
import { useDcaResource } from "@/hooks/use-dca-comparison";
import { type ScenarioContext, type ScenarioRequest, type ScenarioEvent,
  type ScenarioStrategy, type ScenarioMetrics, type StrategyKey,
  SCENARIO_NAMES, validateScenarioDraft } from "@/lib/dca-scenarios";
import type { DcaWorkspace } from "@/hooks/use-dca-workspace";
import { DcaPanelContent } from "./dca-panel-navigation";
import { DcaScenarioPathComparison } from "./dca-scenario-path-comparison";
import { DcaSettingsForm } from "./dca-settings-form";
import { DcaExecutionRecords } from "./dca-execution-records";
import { DcaExecutionRules } from "./dca-allocation-details";
import { DcaScenarioProgress } from "./dca-scenario-progress";
import { formatQuantity, formatNumber, formatPercent, strategyLabel, returnClass } from "./dca-format";

const PERCENTILES = ["p10", "p50", "p90"] as const;

function NumberInput({ label, value, onChange, min = 0, max = 1e12, step = .01, placeholder }: {
  label: string; value: number | null; onChange: (value: number | null) => void;
  min?: number; max?: number; step?: number; placeholder?: string;
}) {
  return <label><span>{label}</span><input type="number" aria-label={label} value={value == null || !Number.isFinite(value) ? "" : value}
    min={min} max={max} step={step} placeholder={placeholder}
    onChange={(e) => onChange(e.target.value === "" ? null : Number(e.target.value))} /></label>;
}

export function DcaScenarioPanel({ workspace: research }: { workspace: DcaWorkspace }) {
  const { symbol } = research;
  const workspace = research.scenarioWorkspace;
  const { state, update } = workspace;
  const { draft } = state;
  const [settingsOpen, setSettingsOpen] = useState(research.state.scenarioParametersDraft != null);
  const [metric, setMetric] = useState<"profit" | "total_profit" | "price">("profit");
  const tab = research.state.tabs.scenario;
  const contextResource = useDcaResource<ScenarioContext>("/api/market-data/dca-scenario-context", {
    symbol, reference_symbol: draft.parameters.reference_symbol, ma_window: draft.parameters.ma_window,
  }, research.mode === "scenario" && research.panelOpen);
  const context = contextResource.data;
  const currency = context?.currency || "交易币种";
  const investmentDraftChanged = research.state.scenarioParametersDraft != null && JSON.stringify(research.state.scenarioParametersDraft) !== JSON.stringify(draft.parameters);
  const error = investmentDraftChanged ? "请先保存或取消后续投入设置。" : validateScenarioDraft(draft, context);
  const result = state.result;
  const active = result?.scenarios.find((s) => s.key === state.scenario);
  const strategy = active?.strategies.find((s) => s.strategy === state.strategy);
  const { detail } = workspace;
  const data = detail.data?.details;
  const pendingChanges = investmentDraftChanged || Boolean(state.submitted && JSON.stringify(draft) !== JSON.stringify(
    Object.fromEntries(Object.keys(draft).map((key) => [key, state.submitted![key as keyof ScenarioRequest]]))));
  const baseQuantity = draft.parameters.base_quantity ?? context?.order_rule.minimum_quantity ?? null;
  const quantityReference = context && baseQuantity != null ? { price_date: context.valuation_date, price: context.price,
    base_quantity: baseQuantity, estimated_amount: context.price * baseQuantity,
    estimated_fee: Math.max(context.price * baseQuantity * draft.parameters.fee_rate_bps / 10000, draft.parameters.minimum_fee), calibration_only: false } : null;
  const change = (patch: Partial<typeof draft>) => update({ draft: { ...draft, ...patch } });
  const resetPath = () => update({ pathId: null });

  async function simulate() {
    if (error || !context || draft.cost == null || draft.units == null) return;
    const abort = workspace.beginRequest();
    const request: ScenarioRequest = structuredClone({ ...draft, cost: draft.cost, units: draft.units,
      symbol, fingerprint: context.fingerprint, model_version: context.model_version });
    update({ loading: true, error: null, progress: { type: "progress", completed: 0, total: 800, scenario: null, stage: "读取行情与校验数量" } });
    try {
      let receivedResult = false;
      await apiStream<ScenarioEvent>("/api/market-data/dca-scenarios", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(request),
        timeoutMs: 180000, signal: abort.signal,
      }, (event) => {
        if (abort.signal.aborted) return;
        if (event.type === "error") throw new Error(event.message);
        if (event.type === "progress") update({ progress: event });
        if (event.type === "result") {
          receivedResult = true;
          workspace.finishRequest(event.data, request);
        }
      });
      if (!receivedResult && !abort.signal.aborted) throw new Error("计算连接已中断，未收到完整结果，请重新模拟。");
    } catch (reason) {
      if (!abort.signal.aborted) update({ loading: false, error: reason instanceof Error ? reason.message : "情景模拟失败" });
    }
  }

  const summaryColumns: TableColumnsType<ScenarioStrategy> = [
    { title: "算法", dataIndex: "strategy", render: (key: StrategyKey) => strategyLabel(key, state.submitted?.parameters.reference_symbol) },
    ...([ ["profit", "未来盈亏中位数"], ["total_profit", "累计总盈亏中位数"], ["excess_fixed", "较常规定投"],
      ["excess_hold", "较持有旧仓"], ["max_drawdown_pct", "最大回撤中位数"] ] as [ScenarioMetrics, string][]).map(([key, title]) => ({
      title, render: (_: unknown, row: ScenarioStrategy) => row.metrics ? key === "max_drawdown_pct" ? formatPercent(row.metrics[key].p50) : formatNumber(row.metrics[key].p50) : row.reason,
    })),
  ];
  const equityColumns: TableColumnsType<DcaEquityPoint & { total_profit: number }> = [
    { title: "模拟计划日", dataIndex: "date", width: 110 },
    ...([ ["contribution", "当日注资"], ["units", "持股数"], ["total_assets", "总资产"], ["cash_balance", "现金"],
      ["profit", "未来期间盈亏"], ["total_profit", "累计总盈亏"] ] as const).map(([key, title]) => ({ title, dataIndex: key, render: formatNumber })),
  ];
  const curve = active && strategy?.profit_curve ? metric === "price" ? active.price_curve : strategy.profit_curve : null;
  const offset = metric === "total_profit" ? result?.opening.profit ?? 0 : 0;
  const chartOption = result && curve ? {
    animation: false, tooltip: { trigger: "axis", confine: true }, legend: { top: 0 },
    grid: { left: 80, right: 25, top: 45, bottom: 55 },
    xAxis: { type: "category", data: result.dates, boundaryGap: false },
    yAxis: { type: "value", scale: true, name: result.context.currency },
    dataZoom: [{ type: "inside" }, { type: "slider", height: 18, bottom: 5 }],
    series: PERCENTILES.map((q, i) => ({ name: q === "p50" ? "P50 中位数" : q === "p10" ? "P10 较低位置" : "P90 较高位置",
      type: "line", showSymbol: false, data: curve[q].map((v) => v + offset),
      lineStyle: { width: i === 1 ? 2.5 : 1, type: i === 1 ? "solid" : "dashed" } })),
  } : null;

  const modelNotes = <>    <details className="kline-dca-explanation"><summary>模型与计算说明</summary>
      <p>{draft.parameters.investment_mode === "ideal_amount" ? "理想金额：按算法建议足额注资，按收盘价全额买入小数份额，忽略交易规则与费用。" : draft.parameters.investment_mode !== "quantity" ? "定额金额：按算法建议足额注资，超过基准的部分自动补足，剩余预算结转。" : "定额股数：算法调整买入股数，按成交额加费用投入资金。"}</p>
      <p>持仓成本只用于计算盈亏，不作新增现金；模拟从估值日后开始，不随历史图表区间变化。</p>
      {(result?.context ?? context)?.warnings.map((warning) => <p key={warning}>{warning}</p>)}
      <p>模型 {result?.context.model_version ?? context?.model_version ?? "dca-scenario-v5"}：mₜ＝ln(P₀)＋t/N×ln(1＋中心涨跌幅)，xₜ＝2^(−1/半衰期)×xₜ₋₁＋σ/√252×εₜ，Pₜ＝exp(mₜ＋xₜ)。σ 为年化波动率乘情景倍数，ε 为标准正态扰动。中心涨跌幅是所选期限的假设终点，不是年化预测。</p>
      <p>外部参考标的使用共同历史收益估计相关系数及 beta，按相关扰动联合生成；同一标的共享价格变化。共同样本 {(result?.context ?? context)?.reference_sample_count ?? "—"}，相关系数 {formatNumber((result?.context ?? context)?.correlation)}；参考历史不足仅均线算法不可计算。</p>
      <p>{draft.parameters.investment_mode === "ideal_amount" ? "理想模式忽略成交量、整手与数量限制，费用和滑点为 0。" : "实际交易模式按成交量、数量限制和费用执行。"} 假设每日成交量 {(result?.context ?? context)?.assumed_volume?.toLocaleString() ?? "—"} 股（近 20 个有效交易日中位数）。模型不包含盘口、封单和未来公司行动；不同路径不保证最终达到中心价格，也不保证盈利。</p>
      <p>期末资产 E＝持仓市值＋剩余现金。未来盈亏＝E−（起点持仓市值＋后续注资）；累计总盈亏＝E−（原始持仓成本＋后续注资）。旧持仓不重新买入或扣历史费用。仅模拟从估值日起的年化与净值回撤。</p>
    </details></>;
  return <section className="dca-scenarios" aria-label="已有持仓情景模拟">
    <div className="dca-scenario-settings" hidden={research.panelView !== "settings"}>
    <p className="kline-dca-note">基于当前持仓模拟未来走势</p>
    <fieldset disabled={state.loading} className="dca-scenario-inputs"><section className="dca-scenario-section"><h3>1 · 当前持仓</h3>
      <div className="dca-scenario-fields">
        <NumberInput label="当前持仓总成本（含已付买入费用）" value={draft.cost} onChange={(cost) => change({ cost })} />
        <NumberInput label="当前持股数量" value={draft.units} onChange={(units) => change({ units })} step={.000001} />
      </div>
      {context ? <>
        <p className="kline-dca-note">估值 {context.valuation_date} · 收盘价 <b>{formatNumber(context.price)} {currency}</b>（非实时）</p>
        <dl className="kline-dca-primary-metrics">
          <div><dt>平均持仓成本</dt><dd>{draft.cost && draft.units ? formatQuantity(draft.cost / draft.units) : "—"}</dd></div>
          <div><dt>当前持仓市值</dt><dd>{draft.units ? formatQuantity(draft.units * context.price) : "—"}</dd></div>
          <div><dt>当前浮盈亏 · {currency}</dt><dd className={returnClass(draft.cost && draft.units ? draft.units * context.price - draft.cost : null)}>{draft.cost && draft.units ? formatQuantity(draft.units * context.price - draft.cost) : "—"}</dd></div>
          <div><dt>当前持仓收益率</dt><dd>{draft.cost && draft.units ? formatPercent((draft.units * context.price / draft.cost - 1) * 100) : "—"}</dd></div>
        </dl>
      </> : <p>{contextResource.loading ? "正在读取估值和历史样本…" : "估值尚不可用"}</p>}
      {contextResource.error && <Alert type="error" title={contextResource.error} action={<Button onClick={contextResource.refresh}>重试估值</Button>} />}
    </section>
    <section className="dca-scenario-section"><h3>2 · 后续投入与情景假设</h3>
      <p>当前每期基准 <b>{draft.parameters.investment_mode !== "quantity" ? draft.parameters.base_amount == null ? "起点一手含费金额（自动）" : `${formatNumber(draft.parameters.base_amount)} ${currency}` : `${formatQuantity(baseQuantity)} 股（份）`}</b>；
        买入日程：{draft.parameters.frequency === "monthly" ? `每月 ${draft.parameters.month_day} 日` : draft.parameters.weekdays.map((d) => `周${"一二三四五六日"[d - 1]}`).join("、")}；
        {draft.parameters.investment_mode === "ideal_amount" ? "费用与滑点为 0。" : draft.parameters.fee_rate_bps || draft.parameters.minimum_fee ? `费用 ${draft.parameters.fee_rate_bps} bp，最低 ${draft.parameters.minimum_fee}。` : "未计交易费用。"}
      </p>
      <Button onClick={() => setSettingsOpen((v) => !v)}>{settingsOpen ? "收起后续投入设置" : "后续投入设置"}</Button>
      {settingsOpen && <DcaSettingsForm submitLabel="保存后续投入设置" submitHint="保存后点击开始情景模拟" parameters={draft.parameters}
        quantityReference={quantityReference} orderRule={context?.order_rule} currency={currency}
        draftState={{ value: research.state.scenarioParametersDraft ?? draft.parameters, onChange: (scenarioParametersDraft) => research.update({ scenarioParametersDraft }) }}
        onCancel={() => { research.update({ scenarioParametersDraft: null }); setSettingsOpen(false); }} onApply={(parameters) => { change({ parameters }); research.update({ scenarioParametersDraft: null }); setSettingsOpen(false); }} />}
      <div className="dca-scenario-fields">
        <label><span>模拟期限</span><select aria-label="模拟期限" value={draft.months} onChange={(e) => change({ months: Number(e.target.value) })}>
          {[3, 6, 12, 24, 36].map((months) => <option key={months} value={months}>{months} 个月</option>)}</select></label>
        <NumberInput label="人工年化波动率（%，留空使用历史估计）" value={draft.manual_volatility} max={300} placeholder="样本不足时可填写 30" onChange={(manual_volatility) => change({ manual_volatility })} />
        <NumberInput label="随机种子" value={draft.seed} max={2147483647} step={1} onChange={(seed) => change({ seed: seed ?? NaN })} />
      </div>
      <p className="kline-dca-note">历史年化波动率 {formatPercent(context?.annual_volatility_pct)}，使用 {context?.sample_count ?? "—"} 个收益样本；每情景 200 条路径；更换种子可重新抽样。</p>
      <details className="kline-dca-explanation"><summary>调整四种情景参数</summary>
        {draft.assumptions.map((assumption, i) => <fieldset className="dca-scenario-assumption" key={i}><legend>{SCENARIO_NAMES[i]}</legend>
          <div className="dca-scenario-fields">{([
            ["return_pct", "期末中心涨跌幅（%）", -95, 500, .1], ["volatility_multiplier", "波动率倍数", 0, 3, .05],
            ["half_life_days", "回复半衰期（模拟日）", 1, 252, 1],
          ] as const).map(([key, label, min, max, step]) => <NumberInput key={key} label={`${SCENARIO_NAMES[i]} · ${label}`} value={assumption[key]} min={min} max={max} step={step}
            onChange={(value) => change({ assumptions: draft.assumptions.map((a, j) => j === i ? { ...a, [key]: value ?? NaN } : a) })} />)}</div>
        </fieldset>)}
      </details>
      </section></fieldset><section className="dca-scenario-section dca-scenario-submit"><div className="dca-scenario-actions"><Button type="primary" aria-label="开始情景模拟" aria-busy={state.loading} disabled={Boolean(error) || state.loading} loading={state.loading} onClick={simulate}>{result ? "更新模拟" : "开始情景模拟"}</Button>
        <Button disabled={state.loading} onClick={() => change({ seed: (draft.seed + 1) % 2147483648 })}>更换随机种子</Button>
        <Button disabled={state.loading} onClick={contextResource.refresh}>刷新估值</Button>
        {state.loading && <Button onClick={() => { workspace.cancelRequest(); update({ loading: false }); }}>取消计算</Button>}
        <span>{state.loading ? "正在模拟…" : error ?? `金额单位：${currency}`}</span>
      </div>
      <DcaScenarioProgress state={state} />
      {state.error && <Alert type="error" title="情景模拟失败" description={state.error} />}
    </section>
    {modelNotes}</div>
    <div hidden={research.panelView !== "data"}>
    {state.loading && <DcaScenarioProgress state={state} />}
    {state.error && <Alert type="error" title="情景模拟失败" description={state.error} />}
    {result && active ? <>
      <div className="dca-scenario-result-controls">
        <span className="kline-dca-note">{strategyLabel(state.strategy, state.submitted?.parameters.reference_symbol)}</span>
        <label>情景 <select aria-label="数据面板情景" value={state.scenario} onChange={(e) => { update({ scenario: e.target.value as typeof state.scenario }); resetPath(); }}>{result.scenarios.map((item) => <option key={item.key} value={item.key}>{item.label}</option>)}</select></label>
      </div>
      {pendingChanges && <Alert type="warning" title="参数未应用，显示上次结果" />}
      {strategy?.status === "unavailable" && <Alert type="info" title="当前算法暂不可计算" description={strategy.reason} />}
          {detail.error && <Alert type="error" title={detail.error} action={<Button onClick={detail.refresh}>重试路径</Button>} />}
      <DcaPanelContent activeKey={tab} items={[
        { key: "overview", children: <>
          <h3>当前路径收益 · {currency}</h3>
          {detail.loading && <p>正在加载指定路径…</p>}
          {data && <>
            <dl className="kline-dca-detail-metrics">
              <div><dt>期末总资产</dt><dd>{formatNumber(data.result.final_value)}</dd></div>
              <div><dt>剩余现金</dt><dd>{formatNumber(data.result.cash_balance)}</dd></div>
              <div><dt>追加本金</dt><dd>{formatNumber(data.result.additional_contributions)}</dd></div>
              <div><dt>额外补资</dt><dd>{formatNumber(data.result.supplemental_contributions)}</dd></div>
              <div><dt>期末持股</dt><dd>{formatQuantity(data.result.units)}</dd></div>
              <div><dt>费用</dt><dd>{formatNumber(data.result.fees)}</dd></div>
              <div><dt>模拟期间 XIRR</dt><dd>{formatPercent(data.result.xirr_pct)}</dd></div>
              <div><dt>最大净值回撤</dt><dd>{formatPercent(data.result.max_drawdown_pct)}</dd></div>
            </dl>
            {data.result.xirr_reason && <p>{data.result.xirr_reason}</p>}
          </>}
          <h4>四种算法 · 同一价格路径</h4><DcaScenarioPathComparison workspace={research} />
          <details className="kline-dca-explanation"><summary>选择代表路径</summary>
            <p>按当前算法收益分布选择路径；切换算法保留已选路径。</p>
            <div className="dca-scenario-actions">{PERCENTILES.map((q) => <Button key={q} disabled={!strategy?.representatives} onClick={() => update({ pathId: strategy?.representatives?.[q] ?? null })}>{q.toUpperCase()} 附近 #{strategy?.representatives?.[q] ?? "—"}</Button>)}</div>
                </details>
        </> },
        { key: "transactions", children: data ? <DcaExecutionRecords data={data} automaticBase={state.submitted?.parameters.base_quantity == null} view={research.recordView("scenario")} onChange={(patch) => research.updateRecordView("scenario", patch)} onLocate={research.locateTrade} /> : <p>{strategy?.reason ?? detail.error ?? "正在加载执行记录…"}</p> },
        { key: "assets", children: data ? <>
          <Table rowKey="date" size="small" columns={equityColumns} dataSource={data.equity_curve} pagination={{ current: research.assetPage("scenario"), onChange: (page) => research.setAssetPage("scenario", page), pageSize: 12, showSizeChanger: false }} scroll={{ x: 850 }} />
          <details className="kline-dca-explanation"><summary>计算说明</summary>
      <p>未来收益率分母＝起点市值＋新增注资；累计收益率分母＝原持仓成本＋新增注资。</p>
    </details>
        </> : <p>{strategy?.reason ?? detail.error ?? "正在加载路径资产…"}</p> },
        { key: "funding", children: <>{data ? <DcaExecutionRules data={data} automaticBase={state.submitted?.parameters.base_quantity == null} /> : <p>{strategy?.reason ?? detail.error ?? "正在加载投入说明…"}</p>}{modelNotes}</> },
        { key: "distribution", children: <>
          <h3>全部路径统计</h3><p>每种情景 {result.path_count} 条路径 · 种子 {result.seed} · {currency}</p>
      <div className="dca-scenario-cards">{result.scenarios.map((scenario) => {
        const row = scenario.strategies.find((s) => s.strategy === state.strategy);
        return <button type="button" key={scenario.key} aria-pressed={scenario.key === state.scenario}
          onClick={() => { update({ scenario: scenario.key }); resetPath(); }}>
          <strong>{scenario.label}</strong><span>未来盈亏中位数</span><b className={returnClass(row?.metrics?.profit.p50)}>{formatNumber(row?.metrics?.profit.p50)} {result.context.currency}</b>
          <small>P10 {formatNumber(row?.metrics?.profit.p10)} ～ P90 {formatNumber(row?.metrics?.profit.p90)}</small>
          {row?.status === "unavailable" && <small>{row.reason}</small>}
        </button>;
      })}</div>
      {strategy?.metrics && <>
        <dl className="kline-dca-primary-metrics">
          <div><dt>累计总盈亏中位数</dt><dd>{formatNumber(strategy.metrics.total_profit.p50)}</dd></div>
          <div><dt>期末总资产中位数</dt><dd>{formatNumber(strategy.metrics.final_value.p50)}</dd></div>
          <div><dt>未来亏损路径占比</dt><dd>{formatPercent((strategy.loss_fraction ?? 0) * 100)}</dd></div>
          <div><dt>期末累计回本路径占比</dt><dd>{formatPercent((strategy.recovery_fraction ?? 0) * 100)}</dd></div>
        </dl>
        <p className="kline-dca-note">模拟比例不代表市场概率</p>
      </>}
      <Table rowKey="strategy" size="small" columns={summaryColumns} dataSource={active.strategies} pagination={false} scroll={{ x: 900 }} />
      {strategy?.metrics && <details className="kline-dca-explanation"><summary>资金与收益分布 · P10 / P50 / P90</summary>
        <Table size="small" rowKey="key" pagination={false} scroll={{ x: 550 }} dataSource={([
          ["return_pct", "未来期间收益率", true], ["total_return_pct", "累计总收益率", true],
          ["additional_contributions", "未来追加本金", false], ["base_contributions", "基础投入", false], ["supplemental_contributions", "累计额外补资", false], ["budget_cash", "待买预算", false], ["final_value", "期末总资产", false],
          ["market_value", "期末持仓市值", false], ["cash_balance", "期末现金", false],
          ["units", "期末股数", false], ["fees", "模拟期间费用", false],
          ["buy_count", "买入次数", false], ["skip_count", "跳过次数", false],
          ["pending_units", "零散结转股数", false], ["unfilled_units", "交易未成交股数", false], ["max_drawdown_pct", "最大净值回撤", true],
        ] as [ScenarioMetrics, string, boolean][]).map(([key, label, percent]) => ({ key, label, percent, ...strategy.metrics![key] }))}
          columns={[{ title: "指标", dataIndex: "label" }, ...PERCENTILES.map((q) => ({ title: q.toUpperCase(), dataIndex: q,
            render: (value: number, row: { percent: boolean }) => row.percent ? formatPercent(value) : formatNumber(value) }))]} />
      </details>}
          <Segmented value={metric} onChange={(v) => setMetric(v as typeof metric)} options={[{ value: "profit", label: "未来期间盈亏" }, { value: "total_profit", label: "累计总盈亏" }, { value: "price", label: "价格分布" }]} />
          {chartOption ? <ReactECharts option={chartOption} notMerge className="dca-scenario-distribution-chart" /> : <p>{strategy?.reason}</p>}
          <p className="kline-dca-note">逐日分位数，不代表单条路径。</p>
          <details className="kline-dca-explanation"><summary>计算说明</summary>
            <p className="kline-dca-note">这些比例只描述本组条件模拟，不是实际市场概率。累计总盈亏＝未来期间盈亏＋起点已有浮盈亏 {formatNumber(result.opening.profit)}。</p>
            <p className="kline-dca-note">各策略按所选金额或股数模式足额追加本金，与常规定投的收益金额差不是等本金比较；持有对照只计算旧持仓损益。差额逐路径配对计算后再求分位数，资金不分成四份。</p>
          </details>
        </> },
      ]} />
    </> : <p>请设置持仓并开始模拟。</p>}
    </div>
  </section>;
}
