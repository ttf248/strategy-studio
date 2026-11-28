"use client";

import { useEffect, useEffectEvent, useRef } from "react";
import { createActivityRefresh, type ActivityRefreshResource } from "@/lib/activity-refresh";

export function useActivityRefresh({ enabled, active, intervalMs, resources }: {
  enabled: boolean;
  active: boolean;
  intervalMs: number;
  resources: () => ActivityRefreshResource[];
}) {
  const resourcesCurrent = useEffectEvent(resources);
  const loop = useRef<ReturnType<typeof createActivityRefresh> | null>(null);
  useEffect(() => {
    if (!enabled) return;
    const current = createActivityRefresh({ intervalMs, resources: () => resourcesCurrent(), host: {
      isVisible: () => document.visibilityState === "visible",
      every: (callback, delay) => {
        const timer = window.setInterval(callback, delay);
        return () => window.clearInterval(timer);
      },
      onVisibilityChange: callback => {
        document.addEventListener("visibilitychange", callback);
        return () => document.removeEventListener("visibilitychange", callback);
      },
    } });
    loop.current = current;
    return () => { current.dispose(); loop.current = null; };
  }, [enabled, intervalMs]);
  useEffect(() => { loop.current?.setActive(active); }, [active, enabled, intervalMs]);
}
