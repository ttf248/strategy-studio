"use client";
import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { Button } from "antd";
import { CloseOutlined } from "@ant-design/icons";
import type { DcaWorkspace } from "@/hooks/use-dca-workspace";
import { DCA_MODE_LABELS } from "@/lib/dca-workspace";
import { hasOpenKlinePopup } from "./kline-toolbar-controls";
import { DcaCompactBar } from "./dca-compact-bar";
import { DcaHistoryPanel } from "./dca-history-panel";
import { DcaRollingPanel } from "./dca-rolling-panel";
import { DcaPanelNavigation } from "./dca-panel-navigation";

export function DcaResearchPanel({ workspace, fullscreen, navigation }: {
  workspace: DcaWorkspace; fullscreen: boolean; navigation: ReactNode;
}) {
  const panelRef = useRef<HTMLElement>(null);
  const bodyRef = useRef<HTMLDivElement>(null);
  const opener = useRef<HTMLElement | null>(null);
  const restoringScroll = useRef(false);
  const [compact, setCompact] = useState(false);
  const { panelOpen, panelView, mode, state, closePanel } = workspace;
  const overlay = compact || state.expanded || fullscreen;
  const scrollKey = `${workspace.sourceKey()}:${panelView}:${state.tabs[mode]}`;
  const contentKey = panelView === "settings" ? "settings" : state.tabs[mode];
  useEffect(() => {
    const media = window.matchMedia("(max-width: 1180px)");
    const change = () => setCompact(media.matches);
    change(); media.addEventListener("change", change);
    return () => media.removeEventListener("change", change);
  }, []);
  useEffect(() => {
    if (panelOpen) { opener.current = document.activeElement as HTMLElement; panelRef.current?.focus(); }
    else if (opener.current?.isConnected && opener.current.getClientRects().length) opener.current.focus({ preventScroll: true });
    else if (opener.current) document.querySelector<HTMLButtonElement>(".kline-panel-toggle")?.focus({ preventScroll: true });
  }, [panelOpen]);
  useEffect(() => {
    if (!panelOpen || !overlay) return;
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => { document.body.style.overflow = overflow; };
  }, [panelOpen, overlay]);
  useEffect(() => {
    if (!panelOpen) return;
    const close = (event: KeyboardEvent) => {
      if (event.key === "Escape" && !event.defaultPrevented && !hasOpenKlinePopup() && !(event.target instanceof HTMLSelectElement)) { event.preventDefault(); event.stopPropagation(); closePanel(); }
    };
    document.addEventListener("keydown", close);
    return () => document.removeEventListener("keydown", close);
  }, [panelOpen, closePanel]);
  useLayoutEffect(() => {
    const body = bodyRef.current;
    if (!body || !panelOpen) return;
    const top = workspace.scrollPositions.get(scrollKey) ?? 0;
    restoringScroll.current = true;
    const restore = () => {
      if (!restoringScroll.current) return;
      body.scrollTop = top;
      if (body.scrollHeight - body.clientHeight >= top) restoringScroll.current = false;
    };
    restore();
    // 切换合约或模式时明细可能尚未返回，等内容恢复高度后再还原位置。
    const observer = new ResizeObserver(restore);
    Array.from(body.children).forEach((child) => observer.observe(child));
    return () => { observer.disconnect(); restoringScroll.current = false; };
  }, [scrollKey, panelOpen, workspace.scrollPositions]);
  const title = `${workspace.symbol} · ${DCA_MODE_LABELS[mode]}`;
  return <>
    {panelOpen && overlay && <div className="dca-panel-backdrop" onClick={workspace.closePanel} />}
    <aside id="dca-research-panel" ref={panelRef} tabIndex={-1} hidden={!panelOpen} role={overlay ? "dialog" : "region"} aria-modal={overlay || undefined}
      aria-label={`${title}工作区`} className={`dca-research-panel${overlay ? " is-expanded" : ""}${compact ? " is-mobile" : ""}`}
      onKeyDown={(event) => {
        if (event.key === "Tab" && overlay) {
          const items = Array.from(panelRef.current?.querySelectorAll<HTMLElement>('button:not(:disabled), a[href], input:not(:disabled), select:not(:disabled), [tabindex="0"]') ?? []).filter((el) => el.getClientRects().length && el.tabIndex >= 0);
          const first = items[0], last = items.at(-1);
          if (event.shiftKey && (document.activeElement === first || document.activeElement === panelRef.current)) { event.preventDefault(); last?.focus(); }
          else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus(); }
        }
      }}>
      <header className="dca-research-header">{navigation}
        {(compact || fullscreen) && <Button className="dca-research-close" type="text" size="small" icon={<CloseOutlined />} aria-label="返回图表" onClick={workspace.closePanel} />}
      </header>
      {state.handoffNotice && <div className="dca-handoff-banner" role="status">
        <span>已还原「{state.handoffNotice.sourceLabel}」的参数与区间</span>
        <Button size="small" type="link" onClick={() => workspace.dismissHandoff(true)}>恢复本地记忆</Button>
        <Button size="small" type="text" icon={<CloseOutlined />} aria-label="关闭还原提示" onClick={() => workspace.dismissHandoff(false)} />
      </div>}
      {panelOpen && panelView !== "settings" && <DcaCompactBar key={`${workspace.symbol}:${mode}`} workspace={workspace} />}
      <DcaPanelNavigation mode={mode} panelView={panelView} tab={state.tabs[mode]}
        resultsAvailable={mode === "history" || Boolean(workspace.rollingWorkspace.displayResult)}
        running={Boolean(mode === "rolling" && workspace.rollingWorkspace.status === "running")}
        onSelect={(view, tab) => workspace.openPanel(view, { tab })} />
      <div ref={bodyRef} className="dca-research-body" onWheel={() => { restoringScroll.current = false; }} onPointerDown={() => { restoringScroll.current = false; }}
        onScroll={(event) => { if (!restoringScroll.current) workspace.scrollPositions.set(scrollKey, event.currentTarget.scrollTop); }}>
        <div role="tabpanel" id={`dca-content-${mode}-${contentKey}`} aria-labelledby={`dca-navigation-${mode}-${contentKey}`}>
          <div role="tabpanel" id="kline-panel-content-history" aria-label="历史定投" hidden={mode !== "history"}>{mode === "history" && workspace.request && <DcaHistoryPanel workspace={workspace} expanded={overlay && !compact} />}</div>
          <div role="tabpanel" id="kline-panel-content-rolling" aria-label="滚动回测" hidden={mode !== "rolling"}>{mode === "rolling" && panelOpen && <DcaRollingPanel workspace={workspace} expanded={overlay && !compact} />}</div>
        </div>
      </div>
    </aside>
  </>;
}
