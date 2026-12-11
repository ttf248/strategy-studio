"use client";

import { AppstoreOutlined, CheckOutlined, CopyOutlined } from "@ant-design/icons";
import { Button, Popover } from "antd";
import Link from "next/link";
import { useRuntimeCapabilities } from "@/components/runtime-capabilities-context";
import { MODULE_NAMES, type ModuleId } from "@/lib/runtime-capabilities";
import { useEffect, useRef, useState } from "react";

const compactLabels: Record<string, string> = {
  "dca-only": "定投研究", "signal-research": "信号研究", "market-only": "行情看图",
  "backtest-lab": "策略研发", "report-viewer": "报告复盘", "ops-only": "运维诊断",
};

export function ModuleScopeContent() {
  const { capabilities, dependencyNavItems, isModuleExplicit } = useRuntimeCapabilities();
  const workerQueues = capabilities.workers.work_pool_queues;
  const moduleLink = (id: ModuleId) => {
    const route = dependencyNavItems.find((item) => item.module_id === id) ??
      capabilities.navigation.find((item) => item.module_id === id);
    const name = capabilities.modules[id]?.name ?? MODULE_NAMES[id];
    return route ? <Link href={route.key}>{name}</Link> : name;
  };
  const dependencies = capabilities.enabled_modules.filter((id) => !isModuleExplicit(id));
  const command = capabilities.profile === "custom"
    ? `start.bat --modules ${capabilities.requested_modules.join(",")}`
    : `start.bat --profile ${capabilities.profile}`;
  return (
    <div className="module-scope-popover">
      <strong>{capabilities.profile_label}</strong>
      <p>定投队列 {capabilities.workers.dca_pool_worker ? "ON" : "OFF"} · 同步队列 {workerQueues.includes("market_data") ? "ON" : "OFF"} · 回测队列 {workerQueues.includes("backtest") ? "ON" : "OFF"}</p>
      <h3>已启用功能</h3>
      <ul className="module-scope-list">
        {capabilities.requested_modules.map((id) => <li key={id}>{moduleLink(id)}</li>)}
      </ul>
      {dependencies.length > 0 && <>
        <h3>自动补齐的基础依赖</h3>
        <ul className="module-scope-list module-scope-dependencies">
          {dependencies.map((id) => <li key={id}>
            {moduleLink(id)}
            <small>由 {capabilities.modules[id]?.required_by.map((peer) => MODULE_NAMES[peer]).join("、")} 依赖</small>
          </li>)}
        </ul>
      </>}
      {capabilities.disabled_modules.length > 0 && <details>
        <summary>未加载模块</summary>
        <ul className="module-scope-list">{capabilities.disabled_modules.map((id) => <li key={id}>{MODULE_NAMES[id]}</li>)}</ul>
      </details>}
      <p>编辑 start.bat 中的 STRATEGY_STUDIO_MODULES 后重启即可切换。</p>
      <CopyModuleCommand command={command} />
    </div>
  );
}

export function ModuleScopeBadge() {
  const { capabilities } = useRuntimeCapabilities();
  const count = `${capabilities.enabled_modules.length} 模块`;
  const full = capabilities.profile === "full";
  const label = `${compactLabels[capabilities.profile] ?? capabilities.profile_label} · ${count}`;
  return (
    <Popover trigger="click" placement="bottomRight" content={<ModuleScopeContent />}>
      <button type="button" className="topbar-v2-profile-badge" data-full={full} aria-label={label} title={label}>
        {full ? <AppstoreOutlined /> : <span className="topbar-v2-profile-dot" />}
        <span className="module-scope-wide">{full ? "全量" : label}</span>
        <span className="module-scope-narrow">{full ? "全量" : count}</span>
      </button>
    </Popover>
  );
}
export function CopyModuleCommand({ command }: { command: string }) {
  const [state, setState] = useState<"idle" | "copied" | "failed">("idle");
  const timer = useRef<number | undefined>(undefined);
  useEffect(() => () => window.clearTimeout(timer.current), []);
  return (
    <div className="module-command">
      <code>{command}</code>
      <Button size="small" icon={state === "copied" ? <CheckOutlined /> : <CopyOutlined />} onClick={async () => {
        window.clearTimeout(timer.current);
        try {
          await navigator.clipboard.writeText(command);
          setState("copied");
        } catch {
          setState("failed");
        }
        timer.current = window.setTimeout(() => setState("idle"), 2000);
      }}>
        <span aria-live="polite">{state === "copied" ? "已复制" : state === "failed" ? "请手动复制" : "复制命令"}</span>
      </Button>
    </div>
  );
}
