"use client";

import { useCallback, useEffect, useState } from "react";
import { apiFetchSafe } from "@/lib/api";
import type { ReportLibrarySummary, ReportSummary } from "@/lib/api-types/research";
import { useRequestScope } from "@/hooks/use-request-scope";

/** 列表和摘要共同刷新；部分失败保留已有数据，仅最新一轮可提交状态。 */
export function useReportLibraryResources() {
  const [reports, setReports] = useState<ReportSummary[]>([]);
  const [librarySummary, setLibrarySummary] = useState<ReportLibrarySummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const requests = useRequestScope();
  const loadReports = useCallback(async (showSpinner = true) => {
    const request = requests.begin();
    if (showSpinner) setLoading(true);
    const [reportsResult, summaryResult] = await Promise.all([
      apiFetchSafe<ReportSummary[]>("/api/reports?limit=200", { signal: request.signal }),
      apiFetchSafe<ReportLibrarySummary>("/api/reports/summary", { signal: request.signal }),
    ]);
    if (!request.isCurrent()) return;
    const issues: string[] = [];
    if (reportsResult.ok) setReports(reportsResult.data);
    else issues.push(`报告列表读取失败：${reportsResult.error.message}`);
    if (summaryResult.ok) setLibrarySummary(summaryResult.data);
    else issues.push(`报告摘要读取失败：${summaryResult.error.message}`);
    setLoadError(issues.length > 0 ? issues.join("；") : null);
    setLoading(false);
  }, [requests]);
  useEffect(() => {
    const timer = setTimeout(() => { void loadReports(); }, 0);
    return () => clearTimeout(timer);
  }, [loadReports]);
  return { reports, librarySummary, loading, loadError, loadReports };
}
