"use client";

import { useCallback } from "react";
import { useSearchParams } from "next/navigation";

export function useReportWindowNavigation() {
  const parameters = useSearchParams();
  const activeWindowLabel = parameters.get("window") ?? "";
  const handleSelectWindow = useCallback((label: string) => {
    const url = new URL(window.location.href);
    url.searchParams.set("window", label);
    window.history.replaceState(null, "", url.toString());
    document.getElementById("report-kline-section")?.scrollIntoView({ behavior: "smooth", block: "start" });
  }, []);
  return { activeWindowLabel, handleSelectWindow };
}
