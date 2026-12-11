"use client";

/**
 * 回测页顶部一级模式切换：单标的回测 / 批量回测。
 *
 * 设计取舍：
 * - 从原 PageHero.side 的 Segmented 上移为页面主 Tab，切换后整页内容大变，
 *   因此需要足够显眼的控件语义。这里用按钮组式 Tabs，与顶栏拉开层级。
 * - 激活态使用品牌色填充，未激活态使用浅底，符合本页"先选模式再配置"的操作习惯。
 */

type BacktestMode = "single" | "batch";

type BacktestModeTabsProps = {
  value: BacktestMode;
  onChange: (mode: BacktestMode) => void;
};

const OPTIONS: Array<{ value: BacktestMode; label: string; description: string }> = [
  { value: "single", label: "单标的回测", description: "选定一个合约与模板，提交参数寻优实验" },
  { value: "batch", label: "批量回测", description: "按市场或标的池批量提交多组实验" },
];

export function BacktestModeTabs({ value, onChange }: BacktestModeTabsProps) {
  return (
    <div className="bt-mode-tabs" role="tablist" aria-label="回测模式">
      {OPTIONS.map((option) => {
        const isActive = option.value === value;
        return (
          <button
            key={option.value}
            type="button"
            role="tab"
            aria-selected={isActive}
            className={`bt-mode-tab${isActive ? " is-active" : ""}`}
            onClick={() => onChange(option.value)}
          >
            <strong>{option.label}</strong>
            <span>{option.description}</span>
          </button>
        );
      })}
    </div>
  );
}
