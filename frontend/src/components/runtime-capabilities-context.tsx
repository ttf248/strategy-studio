"use client";

import { createContext, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { apiFetch } from "@/lib/api";
import { clearAllApiResources } from "@/lib/api-resource";
import {
  evaluateRouteAccess, FULL_CAPABILITIES, getTopbarNavItems, isRuntimeCapabilities,
  type ModuleId, type RuntimeCapabilities,
} from "@/lib/runtime-capabilities";

function runtimeContextValue(capabilities: RuntimeCapabilities) {
  const enabledModules = new Set(capabilities.enabled_modules);
  return {
    capabilities,
    enabledModules,
    isModuleEnabled: (id: ModuleId) => enabledModules.has(id),
    isModuleExplicit: (id: ModuleId) => capabilities.modules[id]?.load_mode === "explicit",
    evaluateRoute: (pathname: string) => evaluateRouteAccess(pathname, capabilities),
    topbarNavItems: getTopbarNavItems(capabilities),
    dependencyNavItems: capabilities.navigation.filter((item) => item.load_mode === "dependency"),
    defaultRoute: capabilities.default_route,
  };
}

const RuntimeContext = createContext(runtimeContextValue(FULL_CAPABILITIES));

export function RuntimeCapabilitiesProvider({ initialCapabilities, children }: {
  initialCapabilities: RuntimeCapabilities;
  children: ReactNode;
}) {
  const [capabilities, setCapabilities] = useState(initialCapabilities);
  const fingerprint = useRef(JSON.stringify(initialCapabilities));
  useEffect(() => {
    let request: AbortController | undefined;
    const sync = async () => {
      request?.abort();
      const controller = new AbortController();
      request = controller;
      try {
        const next = await apiFetch<unknown>("/api/runtime/capabilities", {
          signal: controller.signal, cache: "no-store", timeoutMs: 5000,
        });
        if (controller.signal.aborted || !isRuntimeCapabilities(next)) return;
        const key = JSON.stringify(next);
        if (key === fingerprint.current) return;
        fingerprint.current = key;
        setCapabilities(next);
        clearAllApiResources();
      } catch {
        // 保留服务端配置，窗口再次聚焦时重试。
      }
    };
    void sync();
    window.addEventListener("focus", sync);
    window.addEventListener("strategy-studio:module-disabled", sync);
    return () => {
      request?.abort();
      window.removeEventListener("focus", sync);
      window.removeEventListener("strategy-studio:module-disabled", sync);
    };
  }, []);
  const value = useMemo(() => runtimeContextValue(capabilities), [capabilities]);
  return <RuntimeContext.Provider value={value}>{children}</RuntimeContext.Provider>;
}

export function useRuntimeCapabilities() {
  return useContext(RuntimeContext);
}
