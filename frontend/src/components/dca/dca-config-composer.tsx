"use client";
import { useId, useRef, useState } from "react";
import { Alert, Button, InputNumber, Radio, Select, Switch } from "antd";
import { InstrumentAutocomplete } from "@/components/instrument-autocomplete";
import type { DcaComparisonResponse, DcaQuantityReference } from "@/lib/api-types/dca";
import type { MarketDataSyncOptionItem } from "@/lib/api-types/market-data";
import {
  formatDcaNaturalSummary, normalizeDcaParameters, validateDcaConfig, type DcaConfigSurface, type DcaParameters,
} from "@/lib/dca-config-rules";
import { applyOpeningFields, openingDraftFromFields, validateOpeningDraft } from "@/lib/dca-opening";
import { poolDates } from "@/lib/dca-pools";
import type { RollingStartStep } from "@/lib/dca-rolling";
import { DcaAdvancedSection } from "./dca-advanced-section";
import { DcaOpeningEditor } from "./dca-opening-editor";
import { DcaPresetRibbon } from "./dca-preset-ribbon";
import { DcaSchedulePicker } from "./dca-schedule-picker";

type DateRange = { startDate: string; endDate: string; preset: string };
export type DcaConfigComposerProps = {
  surface: DcaConfigSurface; value: DcaParameters; onChange: (next: DcaParameters) => void; currency: string;
  orderRule?: DcaComparisonResponse["order_rule"] | null; quantityReference?: DcaQuantityReference | null;
  poolSlot?: { pools: MarketDataSyncOptionItem[]; selectedPoolKey?: string; onPoolChange: (key: string) => void; onPreviewPool?: (key: string) => void };
  dateRangeSlot?: DateRange & { onChange: (next: DateRange) => void; allowFollowVisible?: boolean };
  rollingSlot?: { startStep: RollingStartStep; onStartStepChange: (step: RollingStartStep) => void; estimatedDailyMs?: number | null; estimatedWeeklyMs?: number | null };
  sharedSyncSlot?: { shared: boolean; onSharedChange: (shared: boolean) => void };
  disabled?: boolean; submitLabel?: string; cancelLabel?: string; onSubmit?: (normalized: DcaParameters) => void; onCancel?: () => void;
  submitHint?: string;
};

const datePresets = [["6", "近6月"], ["12", "近1年"], ["24", "近2年"], ["36", "近3年"], ["60", "近5年"], ["120", "近10年"], ["custom", "自定义"]];
export function DcaDateRangePicker({ value, onChange, disabled, allowFollowVisible, portfolio = false }: {
  value: DateRange; onChange: (next: DateRange) => void; disabled?: boolean; allowFollowVisible?: boolean; portfolio?: boolean;
}) {
  const today = poolDates().end;
  return <section className="dca-config-date-range" data-dca-field="dates">
    <div className="dca-weekday-pills" role="group" aria-label={portfolio ? "组合定投时间快捷范围" : "定投时间快捷范围"}>
      {[...(portfolio ? datePresets.slice(1) : datePresets), ...(allowFollowVisible ? [["visible", "跟随可视区间"]] : [])].map(([key, label]) =>
        <Button size="small" key={key} type={value.preset === key ? "primary" : "default"} aria-pressed={value.preset === key} disabled={disabled} onClick={() => {
          if (key === "custom" || key === "visible") { onChange({ ...value, preset: key }); return; }
          const range = poolDates(new Date(), Number(key));
          onChange({ startDate: range.start, endDate: range.end, preset: key });
        }}>{label}</Button>)}
    </div>
    <div className="dca-config-grid">
      <label>起始日期<input aria-label={portfolio ? "组合起始日期" : "起始日期"} type="date" value={value.startDate} max={value.endDate || today} disabled={disabled}
        onChange={event => onChange({ ...value, startDate: event.target.value, preset: "custom" })} /></label>
      <label>截止日期<input aria-label={portfolio ? "组合截止日期" : "截止日期"} type="date" value={value.endDate} min={value.startDate || undefined} max={today} disabled={disabled}
        onChange={event => onChange({ ...value, endDate: event.target.value, preset: "custom" })} /></label>
    </div>
  </section>;
}

export function DcaConfigComposer({ surface, value, onChange, currency, orderRule, quantityReference, poolSlot, dateRangeSlot,
  rollingSlot, sharedSyncSlot, disabled, onSubmit, onCancel, submitLabel, cancelLabel, submitHint }: DcaConfigComposerProps) {
  const [opening, setOpening] = useState(() => openingDraftFromFields(value));
  const [adjusted, setAdjusted] = useState(false);
  const [advancedOpen, setAdvancedOpen] = useState(false);
  const form = useRef<HTMLFormElement>(null);
  const referenceId = useId();
  const update = <K extends keyof DcaParameters>(key: K, next: DcaParameters[K]) => onChange({ ...value, [key]: next });
  const checkedOpening = validateOpeningDraft(opening);
  const validation = validateDcaConfig({ draft: value, surface, orderRule, poolKey: poolSlot?.selectedPoolKey,
    startDate: dateRangeSlot?.startDate, endDate: dateRangeSlot?.endDate, todayIso: poolDates().end });
  const error = checkedOpening.error ?? validation.error;
  const quantity = value.investment_mode === "quantity";
  const ideal = value.investment_mode === "ideal_amount";
  const pool = surface.startsWith("pool-");
  const takeProfit = value.take_profit_mode ?? "none";
  const num = (key: keyof DcaParameters, label: string, min: number, max: number, step = 1, empty: number | null = NaN) => {
    const current = value[key];
    return <label data-dca-field={key}>{label}<InputNumber aria-label={label} aria-valuemin={min} aria-valuemax={max} step={step} disabled={disabled}
      status={validation.fieldErrors[key] ? "error" : undefined}
      value={typeof current === "number" && Number.isFinite(current) ? current : null}
      onChange={number => update(key, number ?? empty)} /></label>;
  };
  function submit() {
    if (disabled || !onSubmit) return;
    if (error) {
      const field = checkedOpening.error ? "opening" : Object.keys(validation.fieldErrors)[0];
      setAdvancedOpen(true);
      requestAnimationFrame(() => {
        const target = form.current?.querySelector<HTMLElement>(`[data-dca-field="${field}"]`);
        target?.scrollIntoView({ block: "nearest" });
        target?.querySelector<HTMLElement>("input, button, select")?.focus();
      });
      return;
    }
    onSubmit(normalizeDcaParameters(applyOpeningFields(value, checkedOpening.fields), surface));
  }
  const weeklyMs = rollingSlot?.estimatedWeeklyMs;
  const dailyMs = rollingSlot?.estimatedDailyMs;
  const runtimeLabel = (ms: number | null | undefined) => ms == null ? "" : ` · 约 ${(ms / 1000).toFixed(1)} 秒`;
  const turnover = quantityReference ? (orderRule?.minimum_quantity ?? quantityReference.base_quantity) * quantityReference.price : null;
  const estimate = turnover == null ? null : Math.ceil(turnover + (ideal ? 0 : Math.max(value.minimum_fee, turnover * value.fee_rate_bps / 10000)));
  return <form ref={form} className="dca-config-composer" aria-label="定投参数设置" noValidate
    onSubmit={event => { event.preventDefault(); submit(); }}
    onKeyDown={event => { if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) { event.preventDefault(); submit(); } }}>
    <DcaPresetRibbon value={value} surface={surface} canSave={!error} disabled={disabled} onChange={(next, adjustedAmount) => {
      onChange(next); setOpening(openingDraftFromFields(next)); setAdjusted(adjustedAmount);
    }} />
    <section className="dca-config-section">
      {poolSlot && <div className="dca-weekday-pills" data-dca-field="pool_key"><label>股票池
        <Select aria-label="股票池" showSearch optionFilterProp="label" placeholder="选择股票池" disabled={disabled} value={poolSlot.selectedPoolKey}
          onChange={poolSlot.onPoolChange} options={poolSlot.pools.map(item => ({ value: item.key, label: item.label }))} /></label>
        {poolSlot.onPreviewPool && poolSlot.selectedPoolKey && <Button onClick={() => poolSlot.onPreviewPool?.(poolSlot.selectedPoolKey!)}>预览成分</Button>}
      </div>}
      {dateRangeSlot && <DcaDateRangePicker value={dateRangeSlot} onChange={dateRangeSlot.onChange} disabled={disabled} allowFollowVisible={dateRangeSlot.allowFollowVisible} />}
      {rollingSlot && <label>抽样精度<Radio.Group size="small" optionType="button" aria-label="抽样精度" disabled={disabled} value={rollingSlot.startStep}
        onChange={event => rollingSlot.onStartStepChange(event.target.value)} options={[
          { value: "weekly", label: `每周快速（推荐）${runtimeLabel(weeklyMs)}` }, { value: "daily", label: `每日精确${runtimeLabel(dailyMs)}` },
        ]} /></label>}
      <div className="dca-config-grid">
        <label>投入方式<Select aria-label="定投方式" value={value.investment_mode} disabled={disabled} onChange={mode => {
          onChange({ ...value, investment_mode: mode, base_amount: pool && mode !== "quantity" ? value.base_amount ?? 1000 : value.base_amount });
        }} options={[{ value: "amount", label: "定额金额" }, { value: "ideal_amount", label: "理想金额（小数份额）" }, { value: "quantity", label: "定额股数" }]} /></label>
        {quantity ? num("base_quantity", "每期基准股数", orderRule?.minimum_quantity ?? 1, orderRule?.maximum_quantity ?? 1e9, orderRule?.quantity_step ?? 1, null)
          : num("base_amount", "每期基准金额", 1, 1e9, 1, null)}
      </div>
      <div className="dca-weekday-pills">
        {(quantity || !pool) && <Button size="small" disabled={disabled} type={(quantity ? value.base_quantity : value.base_amount) == null ? "primary" : "default"}
          onClick={() => update(quantity ? "base_quantity" : "base_amount", null)}>自动一手</Button>}
        {!quantity && [500, 1000, 3000, 5000].map(amount => <Button size="small" key={amount} disabled={disabled} type={value.base_amount === amount ? "primary" : "default"}
          onClick={() => update("base_amount", amount)}>{amount.toLocaleString("zh-CN")}</Button>)}
      </div>
      {adjusted && <small>已将自动一手调整为 1,000 原币。</small>}
      {!quantity && value.base_amount == null && estimate != null && <small>起点一手约 {estimate.toLocaleString("zh-CN")} {currency}</small>}
      {quantity && orderRule && <small>最少 {orderRule.minimum_quantity} 股／份，按 {orderRule.quantity_step} 递增。</small>}
      {quantity && quantityReference && <small>参考 {quantityReference.price_date} 收盘价 {quantityReference.price} {currency}</small>}
      {quantityReference?.calibration_only && <small>缺少起点前价格，首日仅校准。</small>}
      <DcaSchedulePicker value={value} onChange={onChange} disabled={disabled} />
    </section>
    <div className="dca-feature-cards-grid">
      <DcaOpeningEditor draft={opening} disabled={disabled} currency={currency} onChange={next => {
        setOpening(next);
        const checked = validateOpeningDraft(next);
        if (!checked.error) onChange(applyOpeningFields(value, checked.fields));
      }} />
      <section className={`dca-feature-card${takeProfit !== "none" ? " is-enabled" : ""}`}>
        <div className="dca-feature-head"><label><Switch size="small" disabled={disabled} aria-label="止盈落袋"
          checked={takeProfit !== "none"} onChange={checked => update("take_profit_mode", checked ? "target_return" : "none")} /> 止盈落袋</label>
          <span className={takeProfit !== "none" ? "dca-feature-badge" : undefined}>{takeProfit === "none" ? "买入并持有"
            : `触发 +${value.take_profit_pct ?? 20}% · 卖出 ${value.take_profit_sell_ratio_pct ?? 100}%`}</span></div>
        {takeProfit !== "none" && <div className="dca-feature-fields dca-config-grid">
          <label>止盈模式<Select aria-label="止盈模式" value={takeProfit} disabled={disabled} onChange={mode => update("take_profit_mode", mode)}
            options={[{ value: "target_return", label: "目标收益率止盈" }, { value: "trailing_stop", label: "移动止盈" }]} /></label>
          {num("take_profit_pct", "止盈触发收益率（%）", 1, 1000)}
          {takeProfit === "trailing_stop" && num("trailing_drawdown_pct", "高点回撤触发卖出（%）", .5, 90, .5)}
          {num("take_profit_sell_ratio_pct", "止盈卖出比例（%）", 10, 100)}
        </div>}
      </section>
      <section className={`dca-feature-card${value.reinvest_dividends ? " is-enabled" : ""}`}>
        <div className="dca-feature-head"><label><Switch size="small" disabled={disabled} aria-label="分红自动再投资"
          checked={Boolean(value.reinvest_dividends)} onChange={checked => update("reinvest_dividends", checked)} /> 红利再投资</label>
          <span>{value.reinvest_dividends ? "除息日自动复投" : "分红保留为现金"}</span></div>
      </section>
    </div>
    <DcaAdvancedSection customizedCount={validation.customizedAdvancedCount} open={advancedOpen} onOpenChange={setAdvancedOpen}>
      <div className="dca-feature-fields">
        <strong>算法参考</strong>
        <div className="dca-config-grid">
          <label htmlFor={referenceId} data-dca-field="reference_symbol">均线参考标的
            <InstrumentAutocomplete id={referenceId} lookupLocal allowRemoteLookup={false} disabled={disabled}
              value={value.reference_symbol} onChange={symbol => update("reference_symbol", symbol)} onSelect={item => update("reference_symbol", item.symbol)} /></label>
          <label>参考均线<Select value={value.ma_window} disabled={disabled} onChange={days => update("ma_window", days)}
            options={([180, 250, 500] as const).map(days => ({ value: days, label: `${days} 日` }))} /></label>
          <label>蛋卷方案<Select value={value.danjuan_mode} disabled={disabled} onChange={mode => update("danjuan_mode", mode)}
            options={[{ value: "buy_less", label: "上涨少投、下跌多投" }, { value: "fixed_minimum", label: "上涨固定、下跌多投" }]} /></label>
        </div>
        <strong>成交与费用</strong>
        {ideal ? <small>理想模式免佣免滑点，按收盘价成交小数份额。</small> : <>
          <div className="dca-weekday-pills">{([["未计费用", 0, 0], ["3 bp / 最低 5", 3, 5], ["15 bp / 最低 15", 15, 15]] as const).map(([label, rate, minimum]) =>
            <Button key={label} size="small" disabled={disabled} type={value.fee_rate_bps === rate && value.minimum_fee === minimum ? "primary" : "default"}
              onClick={() => onChange({ ...value, fee_rate_bps: rate, minimum_fee: minimum })}>{label}</Button>)}</div>
          <div className="dca-config-grid">
            <label>成交模拟<Select value={value.execution_mode} disabled={disabled} onChange={mode => update("execution_mode", mode)}
              options={[{ value: "close", label: "收盘价模拟" }, { value: "bounded_close", label: "受限收盘模拟" }]} /></label>
            {value.execution_mode === "bounded_close" && num("price_limit_bps", "买入上限幅度（bp）", 0, 10000)}
            {num("fee_rate_bps", "综合交易费率（bp）", 0, 1000, .1)}
            {num("minimum_fee", "每笔最低费用", 0, 1e6, .01)}
            {num("slippage_bps", "滑点（bp）", 0, 1000, .1)}
            {num("volume_participation_pct", "成交量参与率（%）", .0001, 100, .1)}
          </div>
        </>}
        <strong>资金与风险口径</strong>
        <div className="dca-config-grid">{num("risk_free_rate_pct", "无风险利率 Rf（%）", 0, 20, .25)}
          {num("max_total_investment", "累计投入上限（留空不限）", 1, 1e9, 1000, null)}</div>
      </div>
    </DcaAdvancedSection>
    {sharedSyncSlot && <label><Switch size="small" aria-label="独立配置滚动参数" disabled={disabled}
      checked={!sharedSyncSlot.shared} onChange={independent => sharedSyncSlot.onSharedChange(!independent)} /> 独立配置滚动参数</label>}
    <footer className="dca-config-footer">
      <div className="dca-config-summary-bar">{formatDcaNaturalSummary(normalizeDcaParameters(value, surface), {
        currency, poolLabel: poolSlot?.pools.find(item => item.key === poolSlot.selectedPoolKey)?.label,
        dateRangeLabel: dateRangeSlot?.startDate && dateRangeSlot?.endDate ? `${dateRangeSlot.startDate} 至 ${dateRangeSlot.endDate}` : undefined,
        startStep: rollingSlot?.startStep,
      })}</div>
      {error && <Alert showIcon type="error" title={error} />}
      {submitHint && <small>{submitHint}</small>}
      {(onCancel || onSubmit) && <div className="kline-dca-settings-actions">
        {onCancel && <Button disabled={disabled} onClick={onCancel}>{cancelLabel ?? "取消修改"}</Button>}
        {onSubmit && <Button type="primary" htmlType="submit" disabled={disabled || Boolean(error)}>{submitLabel ?? "应用并重新计算"}</Button>}
      </div>}
    </footer>
  </form>;
}
