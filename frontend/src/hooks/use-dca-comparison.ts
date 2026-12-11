"use client";

import { useEffect, useRef, useState } from "react";
import { apiFetch } from "@/lib/api";
import type { DcaComparisonRequest, DcaComparisonResponse, DcaDetailsRequest, DcaDetailsResponse } from "@/lib/api-types/dca";

type RequestState<T> = {
  key: string;
  data: T | null;
  error: string | null;
  loading: boolean;
};

/** 范围与参数一起防抖；请求身份匹配后才展示结果，禁止旧响应覆盖新范围。 */
export function useDcaComparison(request: DcaComparisonRequest | null, enabled: boolean) {
  return useDcaResource<DcaComparisonResponse>("/api/market-data/dca-comparison", request, enabled);
}

export function useDcaDetails(request: DcaDetailsRequest | null) {
  return useDcaResource<DcaDetailsResponse>("/api/market-data/dca-details", request, true);
}

export function useDcaResource<T>(path: string, request: object | null, enabled: boolean, reuseCompleted = false) {
  const completed = useRef<string | null>(null);
  const [state, setState] = useState<RequestState<T> | null>(null);
  const [revision, setRevision] = useState(0);
  const body = request ? JSON.stringify(request) : "";
  const key = `${path}:${body}:${revision}`;
  useEffect(() => {
    if (!enabled || !body || reuseCompleted && completed.current === key) return;
    const controller = new AbortController();
    let cancelled = false;
    const timer = window.setTimeout(() => {
      setState({ key, data: null, error: null, loading: true });
      apiFetch<T>(path, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body,
        signal: controller.signal,
        retries: 0,
      }).then((data) => {
        if (!cancelled) { completed.current = key; setState({ key, data, error: null, loading: false }); }
      }).catch((error: unknown) => {
        if (!cancelled) setState({ key, data: null, error: error instanceof Error ? error.message : "定投计算失败", loading: false });
      });
    }, 220);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [body, enabled, key, path, reuseCompleted]);

  const current = state?.key === key ? state : null;
  return {
    data: current?.data ?? null,
    error: current?.error ?? null,
    loading: Boolean(enabled && body && (!current || current.loading)),
    refresh: () => setRevision((value) => value + 1),
  };
}
