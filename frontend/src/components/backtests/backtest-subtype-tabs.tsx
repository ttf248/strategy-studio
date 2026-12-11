"use client";

import { useRuntimeCapabilities } from "@/components/runtime-capabilities-context";

/**
 * 回测参数区的二级切换：策略回测 / 信号回测。
 *
 * 策略回测依赖模板参数空间做寻优；信号回测直接读取已落库信号事件。
 * 两者在表单字段、后端 payload 上差异较大，用子 Tabs 区分比 Segmented 更清晰。
 */

type BacktestSubtype = "strategy" | "signal";

type BacktestSubtypeTabsProps = {
  value: BacktestSubtype;
  onChange: (subtype: BacktestSubtype) => void;
  ariaLabel?: string;
};

const OPTIONS: Array<{ value: BacktestSubtype; label: string }> = [
  { value: "strategy", label: "策略回测" },
  { value: "signal", label: "信号回测" },
];

export function BacktestSubtypeTabs({ value, onChange, ariaLabel = "单标的回测类型" }: BacktestSubtypeTabsProps) {
  const { isModuleEnabled } = useRuntimeCapabilities();
  const options = isModuleEnabled("signals") ? OPTIONS : OPTIONS.filter((item) => item.value === "strategy");
  return (
    <div className="bt-subtype-tabs" role="tablist" aria-label={ariaLabel}>
      {options.map((option) => {
        const isActive = option.value === value;
        return (
          <button
            key={option.value}
            type="button"
            role="tab"
            aria-selected={isActive}
            className={`bt-subtype-tab${isActive ? " is-active" : ""}`}
            onClick={() => onChange(option.value)}
          >
            {option.label}
          </button>
        );
      })}
    </div>
  );
}
