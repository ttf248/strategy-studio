"use client";
import { Input, Radio, Switch } from "antd";
import { validateOpeningDraft, type OpeningDraftState } from "@/lib/dca-opening";

export function DcaOpeningEditor({ draft, onChange, currency, disabled }: {
  draft: OpeningDraftState; onChange: (next: OpeningDraftState) => void; currency: string; disabled?: boolean;
}) {
  const { preview, error } = validateOpeningDraft(draft);
  const fields = draft.mode === "amount_return"
    ? [["amount", "期初持有金额"], ["returnPct", "期初持仓涨跌幅（%）"]] as const
    : [["cost", "期初持仓总成本"], ["units", "期初持股数量"]] as const;
  const amount = (value: number) => value.toLocaleString("zh-CN", { maximumFractionDigits: 2 });
  return <section className={`dca-feature-card${draft.enabled ? " is-enabled" : ""}`}>
    <div className="dca-feature-head"><label><Switch size="small" disabled={disabled} aria-label="带入已有持仓"
      checked={draft.enabled} onChange={enabled => onChange({ ...draft, enabled })} /> 已有持仓</label>
      <span className={draft.enabled ? "dca-feature-badge" : undefined}>{draft.enabled ? "测算回本" : "从零开始定投"}</span></div>
    {draft.enabled && <div className="dca-feature-fields" data-dca-field="opening">
      <Radio.Group size="small" optionType="button" disabled={disabled} value={draft.mode}
        onChange={event => onChange({ ...draft, mode: event.target.value })}
        options={[{ value: "amount_return", label: "持有金额 + 涨跌幅" }, { value: "cost_units", label: "总成本 + 持股数" }]} />
      <div className="dca-config-grid">{fields.map(([key, label]) => <label key={key}>{label}
        <Input inputMode="decimal" aria-label={label} status={error ? "error" : undefined} value={draft[key]} disabled={disabled}
          onChange={event => onChange({ ...draft, [key]: event.target.value })} /></label>)}</div>
      {preview && <small>反推期初成本 {amount(preview.estimatedCost)} {currency} · 期初浮盈亏 {amount(preview.estimatedProfit)} {currency}</small>}
      {draft.mode === "cost_units" && !error && <small>成本 {draft.cost} {currency} · {draft.units} 股／份</small>}
    </div>}
  </section>;
}
