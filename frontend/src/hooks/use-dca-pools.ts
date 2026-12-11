"use client";
import { useEffect, useState } from "react";
import { apiFetch } from "@/lib/api";

/** 请求身份隔离，切换任务/页签时旧响应不能覆盖新结果。 */
export function usePoolResource<T>(path: string | null, interval = 0, revision = 0, enabled = true, keepPolling?: (data: T) => boolean) {
  const key = `${path}:${revision}`;
  const [state, setState] = useState<{ key: string; data?: T; error?: string }>({ key: "" });
  useEffect(() => {
    if (!path || !enabled) return;
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    const controller = new AbortController();
    const read = async () => {
      let repeat = true;
      try {
        const data = await apiFetch<T>(path, { signal: controller.signal, retries: 0, timeoutMs: 60000 });
        repeat = keepPolling?.(data) ?? true;
        if (active) setState({ key, data });
      } catch (error) {
        if (active) setState(previous => ({ key, data: previous.key === key ? previous.data : undefined,
          error: error instanceof Error ? error.message : "读取失败" }));
      } finally {
        if (active && interval && repeat) timer = setTimeout(read, interval);
      }
    };
    void read();
    return () => { active = false; controller.abort(); clearTimeout(timer); };
  }, [path, key, interval, enabled, keepPolling]);
  return state.key === key ? state : { key };
}
