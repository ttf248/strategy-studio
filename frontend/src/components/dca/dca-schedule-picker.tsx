"use client";
import { useState } from "react";
import { Button, InputNumber, Radio } from "antd";
import { applySchedulePreset, DCA_SCHEDULE_PRESET_OPTIONS, detectSchedulePreset, formatScheduleSummary, WEEKDAY_LABELS, type DcaScheduleFields, type DcaSchedulePreset } from "@/lib/dca-schedule";

export function DcaSchedulePicker<T extends DcaScheduleFields>({ value, onChange, disabled }: {
  value: T; onChange: (next: T) => void; disabled?: boolean;
}) {
  const [selection, setSelection] = useState<{ fields: string; preset: DcaSchedulePreset }>();
  const signature = (fields: DcaScheduleFields) => `${fields.frequency}:${fields.weekdays.join(",")}:${fields.month_day}`;
  const preset = selection && selection.fields === signature(value) ? selection.preset : detectSchedulePreset(value);
  function update(next: T, mode = preset) {
    setSelection({ fields: signature(next), preset: mode });
    onChange(next);
  }
  const labels = ["按天", "每周一次", "每周多次", "每月一次"];
  return <div className="dca-schedule-box">
    <div className="dca-schedule-head">
      <span>定投周期 · {preset === "monthly" && !Number.isInteger(value.month_day) ? "请选择每月买入日" : formatScheduleSummary(value)}</span>
      <Radio.Group size="small" optionType="button" buttonStyle="solid" aria-label="定投周期快捷切换"
        value={preset} disabled={disabled} onChange={event => update(applySchedulePreset(value, event.target.value), event.target.value)}
        options={DCA_SCHEDULE_PRESET_OPTIONS.map((option, index) => ({ value: option.value, label: labels[index] }))} />
    </div>
    {preset === "monthly" && <div className="dca-weekday-pills">
      {[1, 10, 15, 25].map(day => <Button key={day} size="small" disabled={disabled} type={value.month_day === day ? "primary" : "default"}
        onClick={() => update({ ...value, month_day: day })}>{day} 日</Button>)}
      <InputNumber size="small" aria-label="每月买入日" min={1} max={31} precision={0} disabled={disabled}
        value={Number.isFinite(value.month_day) ? value.month_day : null} onChange={day => update({ ...value, month_day: day ?? NaN })} />
    </div>}
    {(preset === "weekly_single" || preset === "weekly_custom") && <div className="dca-weekday-pills" role="group" aria-label="每周买入日">
      {WEEKDAY_LABELS.slice(0, preset === "weekly_custom" ? 7 : Math.max(5, value.weekdays[0] ?? 5)).map((label, index) => {
        const day = index + 1;
        const selected = value.weekdays.includes(day);
        return <Button size="small" key={day} disabled={disabled} aria-label={label} type={selected ? "primary" : "default"} aria-pressed={selected}
          onClick={() => update({ ...value, weekdays: preset === "weekly_single" ? [day] : selected
            ? value.weekdays.filter(item => item !== day) : [...value.weekdays, day].sort((a, b) => a - b) })}>{label}</Button>;
      })}
    </div>}
  </div>;
}
