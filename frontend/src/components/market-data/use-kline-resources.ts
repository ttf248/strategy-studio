"use client";

import { useEffect, useState } from "react";
import { apiFetch, buildApiPath } from "@/lib/api";
import { useApiResource } from "@/lib/api-resource";
import type { KlineContextResponse, MacroDataPointSeries, MacroWorkspaceResponse, MarketDataPriceBar } from "@/lib/api-types/market-data";
import type { ResearchCatalogResponse } from "@/lib/api-types/platform";
import { EMPTY_MACRO_SERIES, resolveBarLimit, type ViewMode } from "./kline-view-model";

export function useKlineResources({ activeSymbol, selectedInterval, viewMode, loadMacroCatalog, loadResearchCatalog }: {
  activeSymbol: string; selectedInterval: string; viewMode: ViewMode; loadMacroCatalog: boolean; loadResearchCatalog: boolean;
}) {
  const klineContextResource = useApiResource<KlineContextResponse>(
    `market-data:kline-context:${activeSymbol || "no-symbol"}`,
    buildApiPath("/api/market-data/kline-context", { symbol: activeSymbol }),
  );
  const macroWorkspaceResource = useApiResource<MacroWorkspaceResponse>("macro-data:workspace", "/api/macro-data/workspace", { enabled: loadMacroCatalog });
  const researchCatalogResource = useApiResource<ResearchCatalogResponse>("market-data:research-catalog", "/api/market-data/research-catalog", { enabled: loadResearchCatalog });
  const barLimit = resolveBarLimit(selectedInterval);
  const barsResource = useApiResource<MarketDataPriceBar[]>(
    activeSymbol && selectedInterval ? `market-data:bars:${activeSymbol}:${selectedInterval}:${barLimit}` : "market-data:bars:empty",
    buildApiPath("/api/market-data/bars", { symbol: activeSymbol, interval: selectedInterval, limit: barLimit }),
    { enabled: Boolean(activeSymbol && selectedInterval && viewMode !== "macro") },
  );
  return { klineContextResource, macroWorkspaceResource, researchCatalogResource, barsResource, barLimit };
}

/** 宏观选择变化取消在途读取，保留原有切换期间的数据与 loading 行为。 */
export function useKlineMacroPoints(selectedKeys: string[], viewMode: ViewMode) {
  const [macroPointSeries, setSeries] = useState<MacroDataPointSeries[]>(EMPTY_MACRO_SERIES);
  const [macroLoading, setLoading] = useState(false);
  const [macroError, setError] = useState<string | null>(null);
  const signature = selectedKeys.join(",");
  useEffect(() => {
    const controller = new AbortController();
    async function load() {
      if (viewMode === "price" || signature.length === 0) {
        setSeries(EMPTY_MACRO_SERIES); setError(null); setLoading(false);
        return;
      }
      setLoading(true); setError(null);
      try {
        const payload = await apiFetch<{ series_count: number; series: MacroDataPointSeries[] }>("/api/macro-data/points/batch", {
          method: "POST", body: JSON.stringify({ series_keys: signature.split(",").filter(Boolean), limit: 2400 }),
          retries: 0, signal: controller.signal,
        });
        if (!controller.signal.aborted) setSeries(payload.series);
      } catch (error) {
        if (!controller.signal.aborted) {
          setSeries(EMPTY_MACRO_SERIES);
          setError(error instanceof Error ? error.message : "宏观数据读取失败");
        }
      } finally {
        if (!controller.signal.aborted) setLoading(false);
      }
    }
    void load();
    return () => controller.abort();
  }, [signature, viewMode]);
  return { macroPointSeries, macroLoading, macroError };
}
