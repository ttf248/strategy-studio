"use client";

import { useMemo } from "react";
import type { RecentSignalSegment } from "@/lib/api-types/signals";

export const SEGMENT_BENCHMARK_LABEL = "沪深300";

export type SegmentBenchmarkReturn = NonNullable<RecentSignalSegment["benchmark"]>;

/** 基准收益由后端按交易日和复权价格计算，两页共享同一返回字段。 */
export function useSegmentBenchmarkReturns(items: RecentSignalSegment[]) {
  const benchmarkBySegmentId = useMemo(() => Object.fromEntries(
    items.filter((item) => item.benchmark != null).map((item) => [item.segment_id, item.benchmark!]),
  ), [items]);
  return { benchmarkBySegmentId, benchmarkLoading: false, benchmarkSymbol: items.find((item) => item.benchmark?.symbol)?.benchmark?.symbol ?? "510300.SS" };
}
