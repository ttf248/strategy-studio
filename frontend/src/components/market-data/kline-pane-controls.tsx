"use client";

import { CloseOutlined, LayoutOutlined } from "@ant-design/icons";
import { Button, Checkbox } from "antd";
import { useMemo, useSyncExternalStore, type RefObject } from "react";
import { KlinePopover } from "./kline-toolbar-controls";
import { getPaneSnapshot, getServerPaneSnapshot, parseHiddenKlinePanes, setKlinePanesVisible, subscribeKlinePanes, type KlinePaneOption } from "@/lib/kline-pane-visibility";

export function useKlinePaneVisibility() {
  const snapshot = useSyncExternalStore(subscribeKlinePanes, getPaneSnapshot, getServerPaneSnapshot);
  return useMemo(() => parseHiddenKlinePanes(snapshot), [snapshot]);
}

export function PaneCloseButton({ label, onClose }: { label: string; onClose: () => void }) {
  return <button type="button" className="kline-pane-close" aria-label={`关闭${label}副图`} title={`关闭${label}副图，可在「副图」中重新开启`}
    onPointerDown={event => event.stopPropagation()} onDoubleClick={event => event.stopPropagation()}
    onClick={event => { event.stopPropagation(); onClose(); }}><CloseOutlined /></button>;
}

export function KlinePaneManager({ panes, hidden, triggerRef }: {
  panes: KlinePaneOption[]; hidden: readonly string[]; triggerRef: RefObject<HTMLButtonElement | null>;
}) {
  const visibleCount = panes.filter(pane => !hidden.includes(pane.key)).length;
  return <KlinePopover trigger={["click"]} placement="bottomLeft" content={
    <div className="kline-pane-manager" role="group" aria-label="副图管理">
      <header><strong>副图</strong><span>{visibleCount} / {panes.length} 已显示</span></header>
      <p>关闭仅收起图表，指标与研究参数保留。</p>
      <div className="kline-pane-manager-list">
        {panes.map(pane => <Checkbox key={pane.key} checked={!hidden.includes(pane.key)}
          onChange={event => setKlinePanesVisible([pane.key], event.target.checked)}>{pane.label}</Checkbox>)}
      </div>
      <footer><Button size="small" type="text" disabled={visibleCount === 0} onClick={() => setKlinePanesVisible(panes.map(pane => pane.key), false)}>关闭全部副图</Button>
        <Button size="small" type="text" disabled={visibleCount === panes.length} onClick={() => setKlinePanesVisible(panes.map(pane => pane.key), true)}>显示全部副图</Button></footer>
    </div>
  }><button ref={triggerRef} type="button" className="kline-drawing-button" aria-label="管理副图" title="管理副图的显示与关闭"><LayoutOutlined /><span>副图 {visibleCount} ▾</span></button></KlinePopover>;
}
