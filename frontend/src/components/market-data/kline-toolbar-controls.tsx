"use client";
import { useEffect, useEffectEvent, useRef, useState } from "react";
import { Dropdown, Popover, Select, type DropdownProps, type PopoverProps } from "antd";
type KlineSignalEducation = {
  title: string;
  logicSummary: string;
  algorithmBasis: string;
  usageNotes: string;
  riskNotes: string;
  referenceNotes?: string;
  parameters?: Record<string, unknown>;
};

type KlineToolbarOption<T extends string> = {
  key: T;
  label: string;
  disabled?: boolean;
};

function formatEducationParameters(parameters: Record<string, unknown> | undefined): string {
  if (!parameters || Object.keys(parameters).length === 0) return "默认参数：无";
  return `默认参数：${Object.entries(parameters).map(([key, value]) => `${key}=${String(value)}`).join("，")}`;
}

export function SignalEducationPopoverContent({ education }: { education: KlineSignalEducation }) {
  return (
    <div className="kline-signal-education-popover" data-testid="kline-signal-education-popover">
      <header>
        <strong>{education.title}</strong>
        <span>{formatEducationParameters(education.parameters)}</span>
      </header>
      <dl>
        <div>
          <dt>金融逻辑</dt>
          <dd>{education.logicSummary}</dd>
        </div>
        <div>
          <dt>算法依据</dt>
          <dd>{education.algorithmBasis}</dd>
        </div>
        <div>
          <dt>适用场景</dt>
          <dd>{education.usageNotes}</dd>
        </div>
        <div>
          <dt>风险提示</dt>
          <dd>{education.riskNotes}</dd>
        </div>
        {education.referenceNotes ? (
          <div>
            <dt>资料依据</dt>
            <dd>{education.referenceNotes}</dd>
          </div>
        ) : null}
      </dl>
    </div>
  );
}

export function ChartToolSegment<T extends string>({
  label,
  options,
  value,
  onChange,
}: {
  label: string;
  options: Array<KlineToolbarOption<T>>;
  value: T;
  onChange: (next: T) => void;
}) {
  if (options.length === 0) return null;
  return (
    <div className="kline-chart-tool-segment">
      <span className="kline-chart-tool-label">{label}</span>
      <div className="kline-chart-tool-options">
        <span data-testid={`kline-chart-${label}-select`}>
          <Select
            aria-label={`${label}选择`}
            className="kline-chart-tool-select"
            size="small"
            value={value}
            onChange={(next) => onChange(next as T)}
            options={options.map((option) => ({
              value: option.key,
              label: option.label,
              disabled: option.disabled,
            }))}
            popupMatchSelectWidth={false}
          />
        </span>
      </div>
    </div>
  );
}


const openSettingsLayers: symbol[] = [];

export function hasOpenKlinePopup() {
  return openSettingsLayers.length > 0 || Boolean(document.querySelector(
    '.ant-select-dropdown:not(.ant-select-dropdown-hidden), .ant-dropdown:not(.ant-dropdown-hidden), .ant-popover:not(.ant-popover-hidden)',
  ));
}

/** 菜单只消费自身的 Escape；Select 和原生选择器先处理自己的选项层。 */
function useKlinePopup(controlledOpen: boolean | undefined, onOpenChange?: (open: boolean) => void) {
  const [internalOpen, setInternalOpen] = useState(false);
  const opener = useRef<HTMLElement | null>(null);
  const open = controlledOpen ?? internalOpen;
  const change = (next: boolean) => {
    if (next && !open) opener.current = document.activeElement as HTMLElement | null;
    setInternalOpen(next);
    onOpenChange?.(next);
  };
  const dismiss = useEffectEvent(() => {
    change(false);
    if (opener.current?.isConnected) opener.current.focus({ preventScroll: true });
  });
  useEffect(() => {
    if (!open) return;
    const layer = Symbol();
    openSettingsLayers.push(layer);
    const close = (event: KeyboardEvent) => {
      if (openSettingsLayers.at(-1) !== layer || event.key !== "Escape" || event.defaultPrevented
        || event.target instanceof HTMLSelectElement
        || document.querySelector('.ant-select [role="combobox"][aria-expanded="true"]')) return;
      event.preventDefault(); event.stopImmediatePropagation(); dismiss();
    };
    // 已关闭的 Select 仍会拦截冒泡 Escape，因此在捕获阶段处理父菜单。
    document.addEventListener("keydown", close, true);
    return () => { document.removeEventListener("keydown", close, true); const index = openSettingsLayers.indexOf(layer); if (index >= 0) openSettingsLayers.splice(index, 1); };
  }, [open]);
  return { open, change };
}

export function KlinePopover({ open: controlledOpen, onOpenChange, ...props }: PopoverProps) {
  const { open, change } = useKlinePopup(controlledOpen, onOpenChange);
  return <Popover {...props} open={open} onOpenChange={change} />;
}

export function KlineDropdown({ open: controlledOpen, onOpenChange, menu, ...props }: DropdownProps) {
  const { open, change } = useKlinePopup(controlledOpen, (next) => onOpenChange?.(next, { source: "trigger" }));
  return <Dropdown {...props} open={open} onOpenChange={change} menu={{ ...menu, onClick: (info) => {
    change(false);
    menu?.onClick?.(info);
  } }} />;
}
