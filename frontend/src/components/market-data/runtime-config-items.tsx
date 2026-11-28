"use client";


import { memo } from "react";


export function RuntimeConfigItemListImpl({ items }: { items: Array<{ key: string; display_name: string }> }) {
  if (items.length === 0) return <span>未启用</span>;
  return (
    <div className="mr-runtime-config-items">
      {items.map((item) => (
        <span key={item.key}>
          {item.display_name.toLowerCase() === item.key.toLowerCase()
            ? item.display_name
            : `${item.display_name}（${item.key}）`}
        </span>
      ))}
    </div>
  );
}

export const RuntimeConfigItemList = memo(RuntimeConfigItemListImpl);
