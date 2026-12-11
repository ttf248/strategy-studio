"use client";
import { useState, type ReactNode } from "react";
import { Button } from "antd";

export function DcaDiagnosticStrip({ items }: { items: { key: string; label: string; tone?: "positive" | "negative"; content: ReactNode }[] }) {
  const [active, setActive] = useState<string>();
  return <section aria-label="收益诊断">
    <div className="dca-diagnostic-strip">
      {items.map(({ key, label, tone }) => <Button key={key} size="small" aria-expanded={active === key} data-tone={tone}
        type={active === key ? "primary" : "default"} onClick={() => setActive(active === key ? undefined : key)}>{label}</Button>)}
    </div>
    {items.find(item => item.key === active)?.content}
  </section>;
}
