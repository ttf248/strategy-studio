"use client";
import { useEffect, useState } from "react";
import { Button, Input, Popover } from "antd";
import { DEFAULT_DCA_PARAMETERS, normalizeDcaParameters, type DcaConfigSurface, type DcaParameters } from "@/lib/dca-config-rules";
import { builtinDcaPresets, deleteUserDcaPreset, loadUserDcaPresets, matchDcaPreset, saveUserDcaPreset, type DcaSavedPreset } from "@/lib/dca-presets";

export function DcaPresetRibbon({ value, surface, onChange, canSave, disabled }: {
  value: DcaParameters; surface: DcaConfigSurface; onChange: (next: DcaParameters, adjusted: boolean) => void;
  canSave: boolean; disabled?: boolean;
}) {
  const [presets, setPresets] = useState<DcaSavedPreset[]>([]);
  const [name, setName] = useState("");
  const [open, setOpen] = useState(false);
  useEffect(() => {
    const read = () => setPresets(loadUserDcaPresets(DEFAULT_DCA_PARAMETERS));
    const frame = requestAnimationFrame(read);
    window.addEventListener("storage", read);
    window.addEventListener("dca-presets-change", read);
    return () => {
      cancelAnimationFrame(frame);
      window.removeEventListener("storage", read);
      window.removeEventListener("dca-presets-change", read);
    };
  }, []);
  function apply(preset: DcaSavedPreset) {
    const normalized = normalizeDcaParameters(preset.parameters, surface);
    onChange(normalized, normalized.base_amount !== preset.parameters.base_amount);
  }
  function save() {
    if (!name.trim() || !canSave) return;
    setPresets(saveUserDcaPreset(name, normalizeDcaParameters(value, surface), DEFAULT_DCA_PARAMETERS));
    window.dispatchEvent(new Event("dca-presets-change"));
    setName("");
    setOpen(false);
  }
  const pill = (preset: DcaSavedPreset) => {
    const selected = matchDcaPreset(value, normalizeDcaParameters(preset.parameters, surface));
    return <Button key={preset.id} className={`dca-preset-pill${selected ? " is-active" : ""}`} size="small" disabled={disabled}
      aria-pressed={selected} onClick={() => apply(preset)}>{preset.name}</Button>;
  };
  return <section className="dca-preset-ribbon" aria-label="常用方案">
    {builtinDcaPresets(DEFAULT_DCA_PARAMETERS).map(pill)}
    <Popover trigger="click" content={<div className="dca-feature-fields">
      {presets.length ? presets.map(preset => <div className="dca-weekday-pills" key={preset.id}>{pill(preset)}
        <Button size="small" aria-label={`删除方案 ${preset.name}`} onClick={() => {
          setPresets(deleteUserDcaPreset(preset.id, DEFAULT_DCA_PARAMETERS));
          window.dispatchEvent(new Event("dca-presets-change"));
        }}>删除</Button></div>) : <span>暂无自定义方案</span>}
    </div>}><Button size="small" disabled={disabled}>我的方案</Button></Popover>
    <Popover trigger="click" open={open} onOpenChange={setOpen} content={<div className="dca-weekday-pills">
      <Input size="small" aria-label="保存方案名称" maxLength={32} value={name}
        onChange={event => setName(event.target.value)} onPressEnter={save} />
      <Button size="small" disabled={!name.trim() || !canSave} onClick={save}>保存</Button>
    </div>}><Button size="small" disabled={disabled || !canSave}>存为方案</Button></Popover>
  </section>;
}
