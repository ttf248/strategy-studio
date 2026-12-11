"use client";
import { Collapse, Tag } from "antd";
import type { ReactNode } from "react";

export function DcaAdvancedSection({ customizedCount, open, onOpenChange, children }: {
  customizedCount: number; open: boolean; onOpenChange: (open: boolean) => void; children: ReactNode;
}) {
  return <Collapse ghost className="dca-advanced-collapse" activeKey={open ? ["advanced"] : []}
    onChange={keys => onOpenChange(keys.includes("advanced"))} items={[{
      key: "advanced",
      label: "专业与模拟参数",
      extra: <Tag className={customizedCount ? "is-customized" : undefined}>{customizedCount ? `已改 ${customizedCount} 项` : "默认设置"}</Tag>,
      children,
    }]} />;
}
