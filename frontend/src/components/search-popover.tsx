"use client";

// 统一搜索下拉浮层：面板壳 + 分组列表 + kbd footer + 滚动容器。
//
// 设计目标：把顶栏 GlobalSearchBox 与表单 InstrumentAutocomplete
// 的候选面板收敛到同一套视觉与节奏（v4 暖米系）。两个组件各自只负责
// 准备数据 + 渲染行内容；面板壳、meta、分组、滚动、kbd 都由本组件提供。
//
// 行渲染约定：消费者通过 renderRow 返回单个根元素（推荐 <div role="option">），
// 并自行把 rowKey / isActive 落到 data-popover-row / data-popover-active 上，
// 这样可被 SearchPopover 的滚动入视逻辑以及 e2e 选择器命中。

import { Fragment, useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties, type ReactNode } from "react";

export type SearchPopoverGroup<Row> = {
  key: string;
  label?: ReactNode;
  rows: Row[];
};

export type SearchPopoverRenderParams<Row> = {
  row: Row;
  index: number;
  isActive: boolean;
  rowKey: string;
};

export type SearchPopoverProps<Row> = {
  open: boolean;
  listId: string;
  meta?: ReactNode;
  groups: SearchPopoverGroup<Row>[];
  activeRowKey: string | null;
  renderRow: (params: SearchPopoverRenderParams<Row>) => ReactNode;
  empty?: ReactNode;
  footer?: ReactNode;
  maxHeight?: number;
  className?: string;
  style?: CSSProperties;
};

export function SearchPopover<Row>({
  open,
  listId,
  meta,
  groups,
  activeRowKey,
  renderRow,
  empty,
  footer,
  maxHeight,
  className,
  style,
}: SearchPopoverProps<Row>) {
  // 计算扁平行顺序，便于面板内滚动入视以及消费者侧追踪索引。
  // memo 化：上游 GlobalSearchBox / InstrumentAutocomplete 在 query / 输入变化
  // 时会让 groups 引用变（从而 memo 失效），但只要 groups 引用稳定（典型场景：
  // 父组件其他 state 变化导致本组件 rerender）就跳过 O(N) 的 Map 重建 + filter。
  const { visibleGroups, flatIndexByKey, totalCount } = useMemo(() => {
    const visibleGroupsLocal = groups.filter((group) => group.rows.length > 0);
    const flatIndexByKeyLocal = new Map<string, number>();
    let cursorLocal = 0;
    for (const group of visibleGroupsLocal) {
      for (const row of group.rows) {
        flatIndexByKeyLocal.set(rowKeyOf(row, cursorLocal), cursorLocal);
        cursorLocal += 1;
      }
    }
    return {
      visibleGroups: visibleGroupsLocal,
      flatIndexByKey: flatIndexByKeyLocal,
      totalCount: cursorLocal,
    };
  }, [groups]);

  // 高亮行变化时把对应行滚入可视区，避免键盘选择被遮挡。
  useEffect(() => {
    if (!open || !activeRowKey) return;
    const root = document.getElementById(listId);
    if (!root) return;
    const target = root.querySelector<HTMLElement>(
      `[data-popover-row="${cssEscape(activeRowKey)}"]`,
    );
    if (target) {
      target.scrollIntoView({ block: "nearest" });
    }
  }, [activeRowKey, listId, open]);

  const panelRef = useRef<HTMLDivElement | null>(null);
  const [horizontalShift, setHorizontalShift] = useState(0);

  // 下拉面板宽度不强制受限于窄输入框，同时确保不会超出视口左右边界。
  useLayoutEffect(() => {
    if (!open) return;
    const updatePosition = () => {
      const panel = panelRef.current;
      const parent = panel?.parentElement;
      if (!panel || !parent) return;
      const margin = 12;
      const parentRect = parent.getBoundingClientRect();
      const panelWidth = panel.offsetWidth;
      const viewportWidth = window.innerWidth;
      const rightOverflow = parentRect.left + panelWidth - (viewportWidth - margin);
      let nextShift = rightOverflow > 0 ? -rightOverflow : 0;
      if (parentRect.left + nextShift < margin) {
        nextShift = margin - parentRect.left;
      }
      setHorizontalShift(Math.round(nextShift));
    };
    updatePosition();
    window.addEventListener("resize", updatePosition);
    return () => window.removeEventListener("resize", updatePosition);
  }, [open, totalCount]);

  if (!open) return null;

  const panelStyle: CSSProperties = {
    ...style,
    ...(maxHeight ? { maxHeight } : {}),
    ...(horizontalShift !== 0 ? { left: horizontalShift } : {}),
  };

  return (
    <div
      ref={panelRef}
      id={listId}
      role="listbox"
      className={`search-popover${className ? ` ${className}` : ""}`}
      style={panelStyle}
    >
      {meta ? <div className="search-popover-meta">{meta}</div> : null}

      {totalCount === 0 ? (
        <div className="search-popover-empty">{empty ?? "暂无候选。"}</div>
      ) : (
        <div className="search-popover-list">
          {visibleGroups.map((group) => (
            <div key={group.key} className="search-popover-group" data-popover-group={group.key}>
              {group.label ? (
                <div className="search-popover-group-label" data-popover-group-label={group.key}>
                  {group.label}
                </div>
              ) : null}
              {group.rows.map((row) => {
                const rowKey = rowKeyOf(row, 0);
                const index = flatIndexByKey.get(rowKey) ?? 0;
                const isActive = rowKey === activeRowKey;
                return (
                  <Fragment key={rowKey}>
                    {renderRow({ row, index, isActive, rowKey })}
                  </Fragment>
                );
              })}
            </div>
          ))}
        </div>
      )}

      {footer ? <div className="search-popover-footer">{footer}</div> : null}
    </div>
  );
}

// 行 key 提取：消费者应保证 row 带稳定 key；缺失时退化到对象身份。
// SearchPopover 不假设 row 的形状，因此通过 duck-typing 兼容。
function rowKeyOf(row: unknown, fallback: number): string {
  if (row && typeof row === "object" && "key" in row) {
    const candidate = (row as { key?: unknown }).key;
    if (typeof candidate === "string" && candidate.length > 0) return candidate;
  }
  return `__row_${fallback}`;
}

// CSS.escape 不是所有目标环境都自带；这里给属性选择器做一次轻量转义。
function cssEscape(value: string): string {
  if (typeof CSS !== "undefined" && typeof CSS.escape === "function") {
    return CSS.escape(value);
  }
  return value.replace(/(["\\\]\[\(\)\.\#\:\>\+\~\*\=\^\$\|\{\}\@\?\/\%\!])/g, "\\$1");
}
