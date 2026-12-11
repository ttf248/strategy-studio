"use client";

import { useCallback, useMemo } from "react";
import { apiFetch } from "@/lib/api";
import type { RecentSignalSegment, SignalSegmentSearchResponse } from "@/lib/api-types/signals";
import { useApiResource } from "@/lib/api-resource";

export type KlineSignalSegmentsResource = {
  loading: boolean;
  error: string | null;
  data: SignalSegmentSearchResponse | null;
  normalizedSignalKeys: string[];
  isMultiSignal: boolean;
  refresh: () => Promise<SignalSegmentSearchResponse | null>;
};

/** 图内卡片与侧栏共享完整信号段，切换合约/信号时立即隔离上一组数据。 */
export function useKlineSignalSegments(symbol: string | null, signalKeys: string[] | null, benchmarkSymbol = "510300.SS"): KlineSignalSegmentsResource {
  const signature = [...new Set((signalKeys ?? []).map((key) => key.trim().toLowerCase()).filter(Boolean))].sort().join(",");
  const normalizedSignalKeys = useMemo(() => signature ? signature.split(",") : [], [signature]);
  const requestKey = `${symbol ?? ""}:${signature}:${benchmarkSymbol}`;
  const enabled = Boolean(symbol && signature);
  const loader = useCallback(async (signal: AbortSignal) => {
    let combined: SignalSegmentSearchResponse | null = null;
    const items: RecentSignalSegment[] = [];
    let pages = 1;
    for (let page = 1; page <= pages; page += 1) {
      const response = await apiFetch<SignalSegmentSearchResponse>("/api/signals/segments/search", {
        retries: 0,
        method: "POST",
        signal,
        body: JSON.stringify({
          symbol, signal_keys: normalizedSignalKeys, benchmark_symbol: benchmarkSymbol,
          start_year: 1970, end_year: new Date().getFullYear(),
          sort_by: "start_time", sort_order: "desc", page, page_size: 100,
        }),
      });
      pages = response.pages || 1;
      items.push(...response.items);
      combined = { ...response, items };
    }
    return combined!;
  }, [benchmarkSymbol, normalizedSignalKeys, symbol]);
  const resource = useApiResource<SignalSegmentSearchResponse>(`kline-segments:${requestKey}`, "/api/signals/segments/search", { enabled, loader });
  return {
    data: enabled ? resource.data : null,
    error: enabled ? resource.error : null,
    loading: resource.loading,
    normalizedSignalKeys,
    isMultiSignal: normalizedSignalKeys.length > 1,
    refresh: resource.refresh,
  };
}
