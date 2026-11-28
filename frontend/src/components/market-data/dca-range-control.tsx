"use client";
import type { DcaWorkspace } from "@/hooks/use-dca-workspace";

export function DcaRangeControl({ workspace }: { workspace: DcaWorkspace }) {
  return <div className="kline-dca-range-control" aria-label="定投研究区间">
    <span>定投区间：{workspace.context ? `${workspace.context.start_date} ～ ${workspace.context.end_date}` : "等待可视区间"} · {workspace.pinned ? "固定区间" : "跟随可视区间"}</span>
    <button type="button" className="kline-dca-detail-trigger" disabled={!workspace.context} onClick={workspace.adoptVisibleRange}>采用当前可视区间</button>
    <button type="button" className="kline-dca-detail-trigger" disabled={!workspace.context} aria-pressed={workspace.pinned}
      onClick={workspace.togglePinned}>{workspace.pinned ? "跟随可视区间" : "固定回测区间"}</button>
  </div>;
}
