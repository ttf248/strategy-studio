"use client";
import { useState, type FormEvent } from "react";
import { Alert, Button } from "antd";
import type { DcaComparisonRequest, DcaComparisonResponse, DcaQuantityReference } from "@/lib/api-types/dca";
import { formatNumber } from "./dca-format";

export type DcaParameters = Omit<DcaComparisonRequest, "symbol" | "start_date" | "end_date" | "include_curves">;
export const DEFAULT_DCA_PARAMETERS: DcaParameters = {
  investment_mode: "amount", base_amount: null, base_quantity: null, weekdays: [3, 5], ma_window: 250, danjuan_mode: "buy_less",
  fee_rate_bps: 0, minimum_fee: 0, frequency: "weekly", month_day: 1, reference_symbol: "510300.SS",
  execution_mode: "close", slippage_bps: 0, price_limit_bps: 200, volume_participation_pct: 100,
};
const WEEKDAYS = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"];
const FEE_PRESETS = [{ label: "未计费用", rate: 0, minimum: 0 }, { label: "成本示例：3 bp / 最低 5", rate: 3, minimum: 5 },
  { label: "成本示例：15 bp / 最低 15", rate: 15, minimum: 15 }];

function NumberField({ label, value, onChange, min = 0, max, step = 1, readOnly = false }: {
  label: string; value: number | null; onChange?: (value: number) => void; min?: number; max: number; step?: number; readOnly?: boolean;
}) {
  return <label>{label}<input aria-label={label} type="number" value={value == null || !Number.isFinite(value) ? "" : value}
    min={min} max={max} step={step} readOnly={readOnly} onChange={(event) => onChange?.(event.target.value === "" ? NaN : Number(event.target.value))} /></label>;
}

export function DcaSettingsForm({ parameters, quantityReference, orderRule, currency, onApply, onCancel, draftState, submitLabel, submitHint }: {
  parameters: DcaParameters; quantityReference: DcaQuantityReference | null; currency: string;
  orderRule?: DcaComparisonResponse["order_rule"];
  onApply: (parameters: DcaParameters) => void; onCancel: () => void;
  draftState?: { value: DcaParameters; onChange: (value: DcaParameters) => void };
  submitLabel?: string; submitHint?: string;
}) {
  const [localDraft, setLocalDraft] = useState<DcaParameters>(() => Object.fromEntries(
    Object.keys(DEFAULT_DCA_PARAMETERS).map((key) => [key, parameters[key as keyof DcaParameters]]),
  ) as DcaParameters);
  const draft = draftState?.value ?? localDraft;
  const ideal = draft.investment_mode === "ideal_amount";
  const setDraft = (apply: (previous: DcaParameters) => DcaParameters) => {
    if (draftState) draftState.onChange(apply(draftState.value)); else setLocalDraft(apply);
  };
  const normalized = { ...draft, weekdays: draft.frequency === "weekly" ? draft.weekdays : parameters.weekdays,
    month_day: draft.frequency === "monthly" ? draft.month_day : parameters.month_day,
    price_limit_bps: draft.execution_mode === "bounded_close" ? draft.price_limit_bps : parameters.price_limit_bps,
    ...(ideal ? { fee_rate_bps: 0, minimum_fee: 0, slippage_bps: 0, execution_mode: "close" as const, price_limit_bps: 200, volume_participation_pct: 100 } : {}) };
  const update = <K extends keyof DcaParameters>(key: K, value: DcaParameters[K]) => setDraft(previous => ({ ...previous, [key]: value }));
  const valid = (value: number, min: number, max: number, integer = true) => Number.isFinite(value) && value >= min && value <= max && (!integer || Number.isInteger(value));
  const quantity = draft.base_quantity ?? orderRule?.minimum_quantity ?? null;
  const amountMode = draft.investment_mode !== "quantity";
  const referenceTurnover = quantityReference ? Math.round((orderRule?.minimum_quantity ?? quantityReference.base_quantity) * quantityReference.price * 100) / 100 : null;
  const estimatedAmount = referenceTurnover == null ? null : Math.ceil(referenceTurnover + Math.round(Math.max(normalized.minimum_fee, referenceTurnover * normalized.fee_rate_bps / 10000) * 100) / 100);
  const amount = draft.base_amount ?? estimatedAmount;
  const error = amountMode && draft.base_amount != null && !valid(draft.base_amount, 1, 1e9) ? "基准金额须为 1 至 1000000000 的整数。"
    : !amountMode && draft.base_quantity != null && (!valid(draft.base_quantity, 1, 1e9) || orderRule &&
      (draft.base_quantity < orderRule.minimum_quantity || (draft.base_quantity - orderRule.minimum_quantity) % orderRule.quantity_step !== 0 || orderRule.maximum_quantity != null && draft.base_quantity > orderRule.maximum_quantity))
    ? "基准股数须符合标的最小数量、递增单位及单笔上限。"
    : !normalized.weekdays.length ? "每周至少保留一个买入日。"
    : !valid(normalized.month_day, 1, 31) ? "每月日期需为 1 至 31。"
    : !valid(normalized.fee_rate_bps, 0, 1000, false) || !valid(normalized.minimum_fee, 0, 1e6, false) ? "请填写有效费率和最低费用。"
    : !valid(normalized.slippage_bps, 0, 1000, false) || !valid(normalized.price_limit_bps, 0, 10000, false) || !valid(normalized.volume_participation_pct, .0001, 100, false) ? "请检查滑点、上限幅度和成交量参与率。"
    : !/^[A-Z0-9^][A-Z0-9.^=-]{0,79}$/i.test(draft.reference_symbol.trim()) ? "请填写有效的均线参考代码。" : null;
  const feePreset = FEE_PRESETS.findIndex(p => p.rate === draft.fee_rate_bps && p.minimum === draft.minimum_fee);
  function apply(event: FormEvent) { event.preventDefault(); if (!error) onApply({ ...normalized, reference_symbol: draft.reference_symbol.trim().toUpperCase() }); }
  return <form className="kline-dca-settings" aria-label="定投参数设置" onSubmit={apply} noValidate>
    <fieldset className="kline-dca-settings-group"><legend>定投方式与日程</legend><div className="kline-dca-fields">
      <label>定投方式<select aria-label="定投方式" value={draft.investment_mode} onChange={e => setDraft(previous => ({ ...previous, investment_mode: e.target.value as DcaParameters["investment_mode"],
        base_amount: previous.base_amount != null && valid(previous.base_amount, 1, 1e9) ? previous.base_amount : null,
        base_quantity: previous.base_quantity != null && valid(previous.base_quantity, 1, 1e9) ? previous.base_quantity : null }))}>
        <option value="amount">定额金额 · 自动补足资金（默认）</option><option value="ideal_amount">理想金额 · 小数份额</option><option value="quantity">定额股数 · 足额成交投入</option></select></label>
      {amountMode ? <>
        <label>基准金额方式<select aria-label="基准金额方式" value={draft.base_amount == null ? "automatic" : "custom"} onChange={e => update("base_amount", e.target.value === "automatic" ? null : amount ?? 1000)}>
          <option value="automatic">{ideal ? "起点一手市值（仅作金额基准）" : "起点一手含费金额"}</option><option value="custom">自定义金额</option></select></label>
        <NumberField label="每期基准金额" value={amount} min={1} max={1e9} readOnly={draft.base_amount == null} onChange={v => update("base_amount", v)} />
      </> : <><label>基准数量方式<select aria-label="基准数量方式" value={draft.base_quantity == null ? "minimum_order" : "custom"}
        onChange={e => update("base_quantity", e.target.value === "minimum_order" ? null : quantity ?? 1)}>
        <option value="minimum_order">标的最小买入单位</option><option value="custom">自定义股数</option></select></label>
      <NumberField label="每期基准股数（股／份）" value={quantity} min={orderRule?.minimum_quantity ?? 1} max={orderRule?.maximum_quantity ?? 1e9}
        step={orderRule?.quantity_step ?? 1} readOnly={draft.base_quantity == null} onChange={v => update("base_quantity", v)} /></>}
      <label>买入周期<select aria-label="买入周期" value={draft.frequency} onChange={e => update("frequency", e.target.value as DcaParameters["frequency"])}>
        <option value="weekly">每周</option><option value="monthly">每月</option></select></label>
      {draft.frequency === "monthly" ? <NumberField label="每月买入日" value={draft.month_day} min={1} max={31} onChange={v => update("month_day", v)} /> :
        <fieldset className="kline-dca-weekdays"><legend>每周买入日</legend>{WEEKDAYS.map((name, index) => <label key={name}>
          <input type="checkbox" aria-label={name} checked={draft.weekdays.includes(index + 1)} onChange={e => update("weekdays", e.target.checked ? [...draft.weekdays, index + 1].sort() : draft.weekdays.filter(d => d !== index + 1))} />{name}</label>)}</fieldset>}
    </div><p className="kline-dca-note">{ideal ? "小数份额 · 无费用与滑点" : amountMode ? "按策略金额注资 · 未用预算结转" : "按成交股数投入 · 零散股数结转"} · 本金因策略而异</p></fieldset>
    <fieldset className="kline-dca-settings-group"><legend>算法规则</legend><div className="kline-dca-fields">
      <label>均线参考标的<input aria-label="均线参考标的" value={draft.reference_symbol} onChange={(e) => update("reference_symbol", e.target.value)} /></label>
      <label>参考均线<select aria-label="参考均线" value={draft.ma_window} onChange={(e) => update("ma_window", Number(e.target.value) as DcaParameters["ma_window"])}>
        {[180, 250, 500].map((v) => <option value={v} key={v}>{v} 日</option>)}</select></label>
      <label>蛋卷方案<select aria-label="蛋卷方案" value={draft.danjuan_mode} onChange={(e) => update("danjuan_mode", e.target.value as DcaParameters["danjuan_mode"])}>
        <option value="buy_less">上涨少投、下跌多投</option><option value="fixed_minimum">{amountMode ? "上涨定额、下跌多投" : "上涨定股、下跌多投"}</option></select></label>
    </div><p className="kline-dca-note">参考标的需有足够日线；ETF 代理与指数规则不同。</p></fieldset>
    {ideal ? <p className="kline-dca-note" aria-label="理想成交规则">允许小数份额，不受交易数量限制，费用与滑点为 0。</p> : <fieldset className="kline-dca-settings-group"><legend>成交与费用</legend><div className="kline-dca-fields">
      <label>成交模拟<select aria-label="成交模拟" value={draft.execution_mode} onChange={(e) => update("execution_mode", e.target.value as DcaParameters["execution_mode"])}>
        <option value="close">收盘价模拟</option><option value="bounded_close">受限收盘模拟</option></select></label>
      {draft.execution_mode === "bounded_close" && <NumberField label="买入上限幅度（bp）" value={draft.price_limit_bps} max={10000} onChange={(v) => update("price_limit_bps", v)} />}
      <NumberField label="滑点（bp）" value={draft.slippage_bps} max={1000} step={.1} onChange={(v) => update("slippage_bps", v)} />
      <NumberField label="成交量参与率（%）" value={draft.volume_participation_pct} min={.0001} max={100} step={.1} onChange={(v) => update("volume_participation_pct", v)} />
      <label>费用模板<select aria-label="费用模板" value={feePreset} onChange={(e) => { const preset = FEE_PRESETS[Number(e.target.value)]; if (preset) setDraft((p) => ({ ...p, fee_rate_bps: preset.rate, minimum_fee: preset.minimum })); }}>
        {FEE_PRESETS.map((p, i) => <option key={p.label} value={i}>{p.label}</option>)}<option value={-1}>自定义费用</option></select></label>
      <NumberField label="综合交易费率（bp）" value={draft.fee_rate_bps} max={1000} step={.1} onChange={(v) => update("fee_rate_bps", v)} />
      <NumberField label="每笔最低费用" value={draft.minimum_fee} max={1e6} step={.01} onChange={(v) => update("minimum_fee", v)} />
    </div><p className="kline-dca-note">费用单位：{currency}；0 表示未计费用。</p>
      </fieldset>}
    <div className="kline-dca-quantity-reference" role="status" aria-label="买入数量参考">
      {!ideal && (orderRule ? <p>最少 {orderRule.minimum_quantity.toLocaleString()} 股（份），递增 {orderRule.quantity_step}，{orderRule.maximum_quantity ? `单笔最多 ${orderRule.maximum_quantity.toLocaleString()}。` : "未设单笔上限。"}</p> : <p>正在读取最小买入单位。</p>)}
      {amountMode && draft.base_amount == null && <p>自动基准：起点一手{ideal ? "市值" : "含费金额"}，区间内固定。</p>}
      {!amountMode && quantityReference && quantity != null && <p>参考 {quantityReference.price_date} 收盘价 {formatNumber(quantityReference.price)}，基准数量对应金额约 {formatNumber(quantity * quantityReference.price)} {currency}，另计费用与滑点。</p>}
      {quantityReference?.calibration_only && <p>缺少起点前价格，首日仅校准，后续计划日开始买入。</p>}
    </div>
    <details className="kline-dca-explanation"><summary>计算说明</summary>
      <p className="kline-dca-note">{ideal ? "按金额算法自动补足资金，全部按收盘价买入小数份额，累计额外补资单独展示。" : amountMode ? "沿用定额金额算法，按策略建议金额足额投入。超过每期基准金额的部分自动补足，累计额外补资单独展示；少投期按建议少投，未成交预算结转，费用从预算支付。" : "算法调整买入股数，实际成交额和费用足额计入投入。零散股数累计到下期；交易限制导致的未成交不自动追单。"}各策略本金可能不同。</p>
      <p className="kline-dca-note">均线默认以 510300.SS 的复权收盘价作 ETF 代理；支付宝规则使用参考指数，二者不等价。请按实际产品选择参考及周期，官方页面以 500 日为例；需本地已有足够日线。</p>
      {ideal && <p className="kline-dca-note">理想金额按策略建议足额注资，买入份额＝计划金额÷当日收盘价，允许小数份额；不受整手、最低数量、单笔上限、成交量和价格上限限制，费用与滑点均为 0。保留算法日程、分红暂停及公司行动。</p>}
      {!ideal && <p className="kline-dca-note">费用＝max（成交额×费率，最低费用）。模板仅用于成本敏感性比较，单位 {currency}，请按实际券商修改。0 表示未计费用。</p>}
      {!ideal && <p className="kline-dca-note">受限模式按前一交易日价格加上限幅度确定价格上限；超价不买入。成交量限额不足可部分买入。日线模拟未包含盘口队列，不代表实盘成交。</p>}
      {amountMode && <p>默认按起点一手市值加有效费用向上取整确定基准，区间内固定；理想模式费用为 0，一手仅用于确定金额尺度，不限制成交。补资＝每期 max（策略建议金额－基准金额，0）之和；它是累计追加额，不扣除少投期节省金额，也不代表相对常规定投的净投入差额。</p>}
    </details>
    {error && <Alert type="error" showIcon title={error} />}
    {submitHint && <p className="kline-dca-note">{submitHint}</p>}
    <div className="kline-dca-settings-actions"><Button onClick={onCancel}>取消修改</Button><Button type="primary" htmlType="submit" disabled={Boolean(error)}>{submitLabel ?? "应用并重新计算"}</Button></div>
  </form>;
}
