"use client";

import { useCallback, useEffect, useState } from "react";
import { apiFetchSafe } from "@/lib/api";
import type { ReportDetail, ReportSummary } from "@/lib/api-types/research";
import { useRequestScope } from "@/hooks/use-request-scope";

/** 详情优先、同标的对比按需加载；两条读取链分别隔离过期响应。 */
export function useReportDetailResources(reportId: string, secondaryDataReady: boolean) {
  const [report, setReport] = useState<ReportDetail | null>(null);
  const [peerReports, setPeerReports] = useState<ReportSummary[]>([]);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [partialError, setPartialError] = useState<string | null>(null);
  const details = useRequestScope();
  const peers = useRequestScope();
  const loadReportDetail = useCallback(async () => {
    const request = details.begin();
    const result = await apiFetchSafe<ReportDetail>(`/api/reports/${reportId}`, { signal: request.signal });
    if (!request.isCurrent()) return;
    if (result.ok) {
      setReport(result.data);
      setLoadError(null);
    } else setLoadError(result.error.message);
  }, [details, reportId]);
  useEffect(() => {
    const timer = setTimeout(() => { void loadReportDetail(); }, 0);
    return () => clearTimeout(timer);
  }, [loadReportDetail]);
  const loadPeerReports = useCallback(async () => {
    const request = peers.begin();
    const result = await apiFetchSafe<ReportSummary[]>("/api/reports?limit=200", { signal: request.signal });
    if (!request.isCurrent()) return;
    if (result.ok) {
      setPeerReports(result.data);
      setPartialError(null);
    } else {
      setPeerReports([]);
      setPartialError(`同标的对比列表读取失败：${result.error.message}`);
    }
  }, [peers]);
  useEffect(() => {
    if (!report || !secondaryDataReady) return;
    const timer = setTimeout(() => { void loadPeerReports(); }, 0);
    return () => { clearTimeout(timer); peers.cancel(); };
  }, [loadPeerReports, peers, report, secondaryDataReady]);
  return { report, detailsLoaded: report !== null, peerReports, loadError, partialError, loadReportDetail, loadPeerReports };
}
