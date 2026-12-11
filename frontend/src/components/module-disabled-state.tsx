"use client";

import { LockOutlined } from "@ant-design/icons";
import { Button } from "antd";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";
import { CopyModuleCommand, ModuleScopeContent } from "@/components/module-scope-badge";
import { useRuntimeCapabilities } from "@/components/runtime-capabilities-context";
import type { RouteGuardDecision } from "@/lib/runtime-capabilities";

export function ModuleDisabledState({ decision }: { decision: Extract<RouteGuardDecision, { status: "disabled" }> }) {
  const { capabilities, topbarNavItems } = useRuntimeCapabilities();
  const [details, setDetails] = useState(false);
  const fallbackLabel = capabilities.navigation.find((item) => item.key === decision.fallbackRoute)?.label ?? "工作台";
  return (
    <section className="module-disabled-shell">
      <div className="module-disabled-heading">
        <span className="module-disabled-icon"><LockOutlined /></span>
        <span>当前模式 · {capabilities.profile_label}</span>
      </div>
      <h1>「{decision.requiredModuleName}」模块当前未加载</h1>
      <p>当前运行模式未启用 <code>{decision.requiredModule}</code>，此页面需要该模块提供服务。</p>
      <div className="module-disabled-hint-box">
        <strong>如何临时开启此模块</strong>
        <CopyModuleCommand command={decision.suggestedCommand} />
      </div>
      <nav className="module-disabled-links" aria-label="可用工作台">
        {topbarNavItems.map((item) => <Link key={item.key} href={item.key}>{item.label}</Link>)}
      </nav>
      <div className="module-disabled-actions">
        <Button type="primary" href={decision.fallbackRoute}>返回 {fallbackLabel}</Button>
        <Button aria-expanded={details} onClick={() => setDetails(!details)}>查看当前已加载模块</Button>
      </div>
      {details && <ModuleScopeContent />}
    </section>
  );
}

export function RouteCapabilityGuard({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const { evaluateRoute } = useRuntimeCapabilities();
  const decision = evaluateRoute(pathname);
  const target = decision.status === "redirect" ? decision.target : null;
  useEffect(() => {
    if (target) router.replace(target);
  }, [router, target]);
  if (decision.status === "redirect") return null;
  if (decision.status === "disabled") return <ModuleDisabledState decision={decision} />;
  return children;
}
