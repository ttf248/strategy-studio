"use client";

import type { DcaMode } from "@/lib/dca-workspace";
import { Tooltip } from "antd";
import { ExperimentOutlined, FundOutlined, HistoryOutlined, LineChartOutlined } from "@ant-design/icons";

export type KlinePanelKey = "data" | DcaMode;
export const KLINE_PANELS: { key: KlinePanelKey; label: string }[] = [
  { key: "data", label: "研究数据" }, { key: "history", label: "历史定投" },
  { key: "rolling", label: "定投胜率" }, { key: "scenario", label: "持仓模拟" },
];
const PANEL_ICONS = { data: FundOutlined, history: HistoryOutlined, rolling: LineChartOutlined, scenario: ExperimentOutlined };

export function KlinePanelTabs({ selected, disabled, onSelect, onToggleExpand, expanded = false }: {
  selected: KlinePanelKey; disabled: KlinePanelKey[]; onSelect: (key: KlinePanelKey) => void;
  onToggleExpand?: () => void; expanded?: boolean;
}) {
  const activate = (key: KlinePanelKey) => {
    if (key !== selected) onSelect(key);
    // 切换时顶部栏会转移到另一个面板；将焦点接到新面板的当前 Tab。
    window.requestAnimationFrame(() => {
      const tab = Array.from(document.querySelectorAll<HTMLButtonElement>(`[data-kline-panel-tab="${key}"]`))
        .find(node => node.getClientRects().length > 0);
      tab?.focus({ preventScroll: true });
    });
  };
  return <div className="kline-panel-tabs" role="tablist" aria-label="研究面板" onDoubleClick={onToggleExpand}>
    {KLINE_PANELS.map(({ key, label }) => {
      const Icon = PANEL_ICONS[key];
      return <Tooltip key={key} mouseEnterDelay={0.5} placement="top" classNames={{ root: "kline-panel-tab-tip" }}
      title={selected === key && onToggleExpand ? `${label} · 双击标题栏${expanded ? "收回侧栏" : "放大阅读"}（Alt+Enter）` : undefined}>
      <button type="button" role="tab" data-kline-panel-tab={key}
      aria-selected={selected === key} aria-controls={`kline-panel-content-${key}`} disabled={disabled.includes(key)}
      aria-keyshortcuts={selected === key && onToggleExpand ? "Alt+Enter" : undefined}
      tabIndex={selected === key ? 0 : -1} onClick={() => activate(key)} onKeyDown={event => {
        if (event.altKey && event.key === "Enter" && onToggleExpand) { event.preventDefault(); onToggleExpand(); return; }
        if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
        event.preventDefault();
        const available = KLINE_PANELS.filter(panel => !disabled.includes(panel.key));
        const index = available.findIndex(panel => panel.key === key);
        const next = event.key === "Home" ? 0 : event.key === "End" ? available.length - 1
          : (index + (event.key === "ArrowRight" ? 1 : -1) + available.length) % available.length;
        if (available[next]) activate(available[next].key);
      }}><Icon aria-hidden="true" />{label}</button></Tooltip>;
    })}
  </div>;
}
