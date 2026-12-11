"use client";
import { useState } from "react";
import { Button, InputNumber, Popover, Segmented, Switch, Tooltip } from "antd";
import { LockOutlined, UnlockOutlined } from "@ant-design/icons";
import { DcaSchedulePicker } from "@/components/dca/dca-schedule-picker";
import { DcaOpeningEditor } from "@/components/dca/dca-opening-editor";
import type { DcaWorkspace } from "@/hooks/use-dca-workspace";
import { formatDcaNaturalSummary, normalizeDcaParameters, type DcaParameters } from "@/lib/dca-config-rules";
import type { RollingStartStep } from "@/lib/dca-rolling";
import { applyOpeningFields, formatOpeningSummary, openingDraftFromFields, validateOpeningDraft } from "@/lib/dca-opening";

function QuickSettings({ value, onApply, currency }: { value: DcaParameters; onApply: (next: DcaParameters) => void; currency: string }) {
  const field = value.investment_mode === "quantity" ? "base_quantity" : "base_amount";
  const [amount, setAmount] = useState(value[field]);
  const [opening, setOpening] = useState(() => openingDraftFromFields(value));
  const checked = validateOpeningDraft(opening);
  const commitAmount = () => {
    if (amount !== value[field] && (amount == null || Number.isInteger(amount) && amount >= 1 && amount <= 1e9)) {
      onApply({ ...value, [field]: amount });
    }
  };
  const commitOpening = () => {
    if (checked.error) return;
    const saved = validateOpeningDraft(openingDraftFromFields(value));
    if (JSON.stringify(saved.fields) !== JSON.stringify(checked.fields)) onApply(applyOpeningFields(value, checked.fields));
  };
  return <div className="dca-compact-popover">
    <label>{field === "base_amount" ? `每期金额（${currency}）` : "每期股数"}
      <InputNumber aria-label={field === "base_amount" ? "快捷每期金额" : "快捷每期股数"} value={amount} placeholder="自动一手"
        min={1} max={1e9} precision={0} onChange={setAmount} onBlur={commitAmount} onPressEnter={commitAmount} /></label>
    <DcaSchedulePicker value={value} onChange={next => { if (next.weekdays.length && Number.isFinite(next.month_day)) onApply(next); }} />
    <div onBlur={event => { if (!event.currentTarget.contains(event.relatedTarget)) commitOpening(); }}
      onKeyDown={event => { if (event.key === "Enter" && event.target instanceof HTMLInputElement) commitOpening(); }}>
      <DcaOpeningEditor draft={opening} currency={currency} onChange={next => {
        setOpening(next);
        const candidate = validateOpeningDraft(next);
        if (!candidate.error && (next.enabled !== opening.enabled || next.mode !== opening.mode)) onApply(applyOpeningFields(value, candidate.fields));
      }} />
      {checked.error && <small role="alert">{checked.error}</small>}
    </div>
    <label><Switch size="small" checked={Boolean(value.reinvest_dividends)} aria-label="快捷红利再投资"
      onChange={reinvest_dividends => onApply({ ...value, reinvest_dividends })} /> 红利复投</label>
  </div>;
}

export function DcaCompactBar({ workspace }: { workspace: DcaWorkspace }) {
  const [open, setOpen] = useState(false);
  const history = workspace.mode === "history";
  const study = workspace.rollingWorkspace;
  const parameters = history ? workspace.parameters : study.parameters;
  const currency = (history ? workspace.details.data?.currency ?? workspace.comparison.data?.currency : study.displayResult?.currency) ?? "原币";
  const range = workspace.context;
  const running = !history && study.status === "running";
  const summary = [formatDcaNaturalSummary(parameters, { currency }), formatOpeningSummary(parameters, currency)].filter(Boolean).join(" · ");
  return <div className="dca-compact-bar" aria-label="定投快捷参数栏">
    <Popover trigger="click" placement="bottomLeft" open={open} onOpenChange={setOpen} destroyOnHidden
      content={open && <QuickSettings value={parameters} currency={currency} onApply={next => {
        const normalized = normalizeDcaParameters(next, history ? "kline-history" : "kline-rolling");
        if (history) workspace.setParameters(normalized);
        else { if (study.startStep === "weekly") study.requestNextRun(); study.setParameters(normalized); }
      }} />}>
      <Button size="small" disabled={running} className="dca-compact-summary" title={summary}>{summary}</Button>
    </Popover>
    {history ? <div className="dca-compact-range" aria-label="定投研究区间">
      <Tooltip title={range ? `${range.start_date} 至 ${range.end_date}` : "等待可视区间"}>
        <span>{range ? `${range.start_date.slice(0, 7)} ～ ${range.end_date.slice(0, 7)}` : "等待可视区间"}</span>
      </Tooltip>
      <Tooltip title={workspace.pinned ? "跟随可视区间" : "锁定此区间"}>
        <Button size="small" type="text" disabled={!range} aria-label={workspace.pinned ? "跟随可视区间" : "锁定此区间"}
          aria-pressed={workspace.pinned} icon={workspace.pinned ? <LockOutlined /> : <UnlockOutlined />} onClick={workspace.togglePinned} />
      </Tooltip>
      {workspace.pinned && <Tooltip title="采用当前可视区间"><Button size="small" type="text" onClick={workspace.adoptVisibleRange}>采用可视区间</Button></Tooltip>}
    </div> : <Segmented<RollingStartStep> size="small" aria-label="滚动起点抽样精度" disabled={running} value={study.startStep}
      options={[{ value: "weekly", label: "每周快" }, { value: "daily", label: "每日精" }]} onChange={step => { study.requestNextRun(); study.setStartStep(step); }} />}
  </div>;
}
