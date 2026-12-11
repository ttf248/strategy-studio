"use client";

/**
 * 平台运维页一级模式切换：概览 / 服务进程 / 运行日志 / 诊断工具。
 *
 * 设计取舍：
 * - 平台页内容多而杂，原来全部堆在一页首屏导致密度过大、维护难。
 *   改为 Tabs 后，第一屏只保留对应模式的摘要与入口，其它面板按需进入。
 * - 视觉与回测/行情的 Mode Tabs 保持一致：按钮组卡片，激活态品牌色填充，
 *   方便用户在不同页面间形成统一的"先选模式再操作"心智。
 */

export type PlatformMode = "overview" | "processes" | "logs" | "diagnostics";

type PlatformModeTabsProps = {
  value: PlatformMode;
  onChange: (mode: PlatformMode) => void;
};

const OPTIONS: Array<{ value: PlatformMode; label: string; description: string }> = [
  { value: "overview", label: "概览", description: "系统状态摘要、核心指标卡片" },
  { value: "processes", label: "服务进程", description: "所有服务进程的运行状态" },
  { value: "logs", label: "运行日志", description: "实时日志流与级别过滤" },
  { value: "diagnostics", label: "诊断工具", description: "数据库诊断、健康检查与运维操作" },
];

export function PlatformModeTabs({ value, onChange }: PlatformModeTabsProps) {
  return (
    <div className="pf-mode-tabs" role="tablist" aria-label="运维模式">
      {OPTIONS.map((option) => {
        const isActive = option.value === value;
        return (
          <button
            key={option.value}
            type="button"
            role="tab"
            aria-selected={isActive}
            className={`pf-mode-tab${isActive ? " is-active" : ""}`}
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
