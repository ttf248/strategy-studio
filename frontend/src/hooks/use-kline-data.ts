"use client";

import { useApiResource } from "@/lib/api-resource";
import { buildApiPath } from "@/lib/api";
import type { MarketDataPriceBar } from "@/lib/api-types/market-data";

/**
 * 子任务 5：按 (symbol, interval, start, end, limit) 拉取 K 线，喂入
 * ``KlineTradingChart``。与现有 ``/market-data/kline`` 页面共用同一套
 * 后端 API；区别仅在 limit 上调大到 12000（默认 2000 只够 8 年日线，
 * 单次回测常跨越 10+ 年）。
 *
 * 行为约定：
 * - ``enabled=false`` 时不发请求；
 * - ``start`` / ``end`` 为 null 时不传 query 字段，让后端按 limit
 *   自然回退（与现有 kline 页面行为一致）。
 * - 返回的 ``bars`` 已按 ``bar_time`` 升序；``loading`` /
 *   ``error`` 来自 ``useApiResource``，UI 直接消费。
 */

export type UseKlineDataOptions = {
  symbol: string;
  interval: string;
  start?: string | null;
  end?: string | null;
  limit?: number;
  enabled?: boolean;
};

export type UseKlineDataResult = {
  bars: MarketDataPriceBar[];
  loading: boolean;
  error: string | null;
  refresh: () => void;
};

export function useKlineData(options: UseKlineDataOptions): UseKlineDataResult {
  const { symbol, interval, start, end, limit = 12000, enabled = true } = options;
  const path = enabled
    ? buildApiPath("/api/market-data/bars", { symbol, interval, start: start || null, end: end || null, limit: limit || null })
    : "";
  const resource = useApiResource<MarketDataPriceBar[]>(
    `kline:${symbol}:${interval}:${start ?? ""}:${end ?? ""}:${limit}`,
    path,
    { enabled },
  );
  return {
    bars: resource.data ?? [],
    loading: resource.loading,
    error: resource.error,
    refresh: resource.refresh,
  };
}
