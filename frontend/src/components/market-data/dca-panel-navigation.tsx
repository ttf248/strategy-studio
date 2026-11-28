"use client";

import { Fragment, type ReactNode } from "react";
import { SettingOutlined } from "@ant-design/icons";
import { DCA_MODE_LABELS, type DcaMode, type DcaPanel, type DcaTab } from "@/lib/dca-workspace";

export const DCA_CONTENT_TABS: Record<DcaMode, { key: DcaTab; label: string }[]> = {
  history: [
    { key: "overview", label: "收益概览" }, { key: "risk", label: "资金与亏损" },
    { key: "modes", label: "三模式对照" }, { key: "transactions", label: "执行记录" },
    { key: "assets", label: "每日资产" }, { key: "funding", label: "投入与规则" },
  ],
  rolling: [{ key: "overview", label: "胜率概览" }],
  scenario: [
    { key: "overview", label: "收益概览" }, { key: "transactions", label: "执行记录" },
    { key: "assets", label: "每日资产" }, { key: "funding", label: "投入与规则" },
    { key: "distribution", label: "情景分布" },
  ],
};

export function DcaPanelNavigation({ mode, panelView, tab, resultsAvailable, running, onSelect }: {
  mode: DcaMode; panelView: DcaPanel | null; tab: DcaTab; resultsAvailable: boolean; running: boolean;
  onSelect: (view: DcaPanel, tab?: DcaTab) => void;
}) {
  const selected = panelView === "settings" ? "settings" : tab;
  const items = [...DCA_CONTENT_TABS[mode], { key: "settings" as const, label: "参数设置" }];
  return <nav className="dca-research-navigation" aria-label={`${DCA_MODE_LABELS[mode]}内容导航`}>
    <div role="tablist" aria-label={`${DCA_MODE_LABELS[mode]}内容`}>
      {items.map(item => <button key={item.key} type="button" role="tab" id={`dca-navigation-${mode}-${item.key}`}
        className={item.key === "settings" ? "dca-navigation-settings" : undefined}
        aria-selected={selected === item.key} aria-controls={`dca-content-${mode}-${item.key}`}
        data-last-result={item.key === tab || undefined} tabIndex={selected === item.key ? 0 : -1}
        disabled={item.key !== "settings" && !resultsAvailable}
        onClick={() => onSelect(item.key === "settings" ? "settings" : "data", item.key === "settings" ? undefined : item.key)}
        onKeyDown={event => {
          if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
          event.preventDefault();
          const buttons = Array.from(event.currentTarget.parentElement!.querySelectorAll<HTMLButtonElement>("button:not(:disabled)"));
          const index = buttons.indexOf(event.currentTarget);
          const next = event.key === "Home" ? 0 : event.key === "End" ? buttons.length - 1
            : (index + (event.key === "ArrowRight" ? 1 : -1) + buttons.length) % buttons.length;
          buttons[next]?.click(); buttons[next]?.focus();
        }}>{item.key === "settings" && <SettingOutlined aria-hidden="true" />}{item.label}</button>)}
    </div>
    {running && <span className="dca-research-header-status" role="status">计算中</span>}
  </nav>;
}

// 内容由顶部二级导航切换，切换时销毁非当前页，与原结果页的生命周期一致。
export function DcaPanelContent({ activeKey, items }: {
  activeKey: DcaTab; items: { key: DcaTab; children: ReactNode }[];
}) {
  return <Fragment key={activeKey}>{items.find(item => item.key === activeKey)?.children ?? null}</Fragment>;
}
