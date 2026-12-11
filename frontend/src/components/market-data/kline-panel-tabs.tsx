"use client";

import type { DcaMode } from "@/lib/dca-workspace";
import { Button, Tooltip } from "antd";
import { CompressOutlined, ExpandOutlined, FundOutlined, HistoryOutlined, LineChartOutlined } from "@ant-design/icons";

export type KlinePanelKey = "data" | DcaMode;
export const KLINE_PANELS: { key: KlinePanelKey; label: string }[] = [
  { key: "data", label: "研究数据" }, { key: "history", label: "历史定投" },
  { key: "rolling", label: "滚动回测" },
];
const PANEL_ICONS = { data: FundOutlined, history: HistoryOutlined, rolling: LineChartOutlined };

export function KlinePanelTabs({ selected, disabled, onSelect, onToggleExpand, expanded = false, showDca = true }: {
  selected: KlinePanelKey; disabled: KlinePanelKey[]; onSelect: (key: KlinePanelKey) => void;
  onToggleExpand?: () => void; expanded?: boolean; showDca?: boolean;
}) {
  const panels = showDca ? KLINE_PANELS : KLINE_PANELS.filter((panel) => panel.key === "data");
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
    {panels.map(({ key, label }) => {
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
        const available = panels.filter(panel => !disabled.includes(panel.key));
        const index = available.findIndex(panel => panel.key === key);
        const next = event.key === "Home" ? 0 : event.key === "End" ? available.length - 1
          : (index + (event.key === "ArrowRight" ? 1 : -1) + available.length) % available.length;
        if (available[next]) activate(available[next].key);
      }}><Icon aria-hidden="true" />{label}</button></Tooltip>;
    })}
    {onToggleExpand && <Tooltip title={expanded ? "收回侧栏（Alt+Enter）" : "大屏阅读（Alt+Enter）"}>
      <Button className="kline-panel-expand-btn" type="text" size="small" aria-label={expanded ? "收回侧栏" : "大屏阅读"}
        aria-keyshortcuts="Alt+Enter" icon={expanded ? <CompressOutlined /> : <ExpandOutlined />} onClick={onToggleExpand}
        onDoubleClick={event => event.stopPropagation()} onKeyDown={event => {
          if (event.altKey && event.key === "Enter") { event.preventDefault(); onToggleExpand(); }
        }} />
    </Tooltip>}
  </div>;
}
