"use client";

/**
 * 行情数据页顶部一级模式切换：合约池 / 单合约 / 按市场 / 宏观。
 *
 * v4 起改用 antd Segmented 控件，统一全局控件风格。
 * 合约池是日常数据准备的主入口，因此排在首位并由父组件默认选中。
 *
 * - Segmented 默认 role=radiogroup，选项 role=radio，
 *   Playwright 测试用 .ant-segmented-item / .ant-segmented-item-selected
 *   类名定位和断言选中态（rc-segmented 内部 input 是隐藏的，
 *   依赖 aria-checked 不如类名稳定）。
 * - 选项值保留 MarketDataSyncMode 字面量，
 *   父组件 setSyncMode 不需要做类型转换。
 * - 外层 div 上加 aria-label="行情同步模式"，
 *   rc-segmented 默认 aria-label="segmented control" 不够语义化，
 *   借外层 div 覆盖后方便辅助技术识别。
 */

import { Segmented } from "antd";

export type MarketDataSyncMode = "pool" | "single" | "market" | "macro";

type SyncModeTabsProps = {
  value: MarketDataSyncMode;
  showMacro?: boolean;
  onChange: (mode: MarketDataSyncMode) => void;
};

const OPTIONS: Array<{ value: MarketDataSyncMode; label: string }> = [
  { value: "pool", label: "按合约池同步" },
  { value: "single", label: "单合约同步" },
  { value: "market", label: "按市场批量同步" },
  { value: "macro", label: "宏观全量同步" },
];

export function SyncModeTabs({ value, onChange, showMacro = true }: SyncModeTabsProps) {
  return (
    <div className="md-segmented-row" role="group" aria-label="行情同步模式">
      <Segmented<MarketDataSyncMode>
        block
        value={value}
        onChange={(next) => onChange(next)}
        options={showMacro ? OPTIONS : OPTIONS.filter((item) => item.value !== "macro")}
      />
    </div>
  );
}
