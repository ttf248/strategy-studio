import { cache } from "react";
import type { ReportDetail } from "@/lib/api-types/research";
import { resolveBackendOrigin } from "@/lib/runtime-api-proxy";

// 服务端请求的硬上限：超出即放弃 SSR 预取、转为客户端拉取，避免首屏被后端慢响应拖死。
// 客户端 fetch 路径仍有完整 15s timeout 与骨架态兜底。
const SERVER_API_TIMEOUT_MS = 3500;

async function serverApiFetch<T>(path: string): Promise<T | null> {
  if (!path.startsWith("/")) {
    throw new Error(`API 路径必须以 "/" 开头，收到：${path}`);
  }
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort("timeout"), SERVER_API_TIMEOUT_MS);
  try {
    const response = await fetch(`${resolveBackendOrigin()}${path}`, {
      cache: "no-store",
      headers: {
        Accept: "application/json",
      },
      signal: controller.signal,
    });
    if (!response.ok) {
      return null;
    }
    return (await response.json()) as T;
  } catch {
    return null;
  } finally {
    clearTimeout(timer);
  }
}

// React `cache` 在同一次 SSR render 内对同一 reportId 做去重，
// 避免多次组件树读取触发多次后端往返；同时不跨请求缓存，保持数据新鲜度。
export const fetchReportDetailForInitialRender = cache(
  async (reportId: string): Promise<ReportDetail | null> => {
    const normalizedId = reportId.trim();
    if (!/^\d+$/.test(normalizedId)) {
      return null;
    }
    return serverApiFetch<ReportDetail>(`/api/reports/${normalizedId}/summary`);
  },
);
