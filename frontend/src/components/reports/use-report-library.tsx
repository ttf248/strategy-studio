"use client";

import { useRuntimeCapabilities } from "@/components/runtime-capabilities-context";

import { type ListMode, type ReportSortKey, type ReportModeFilter, REPORT_SORT_OPTIONS, buildRerunHref, reportInputLabel, compareReportsForReview, parseCompareIds, reportMarket } from "@/components/reports/library-model";
import { PlayCircleOutlined, PlusOutlined, ReloadOutlined, StarFilled, StarOutlined } from "@ant-design/icons";
import { Button, message } from "antd";
import { IntentLink } from "@/components/intent-link";
import { usePathname, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { apiFetch, apiFetchSafe } from "@/lib/api";
import { useReportLibraryResources } from "./use-report-library-resources";
import { useRequestScope } from "@/hooks/use-request-scope";
import type { FavoriteListResult, FavoriteToggleResult, ReportDeleteResult, ReportSummary } from "@/lib/api-types/research";


import { formatDateTime } from "@/lib/page-summary";
import { strategyLabel } from "@/lib/strategy-template-config";
import { getValidationMetrics } from "@/lib/report-detail-format";
import { enrichInstrumentAliases, fuzzyMatch } from "@/lib/fuzzy-search";


export function useReportLibrary() {
  const { isModuleEnabled } = useRuntimeCapabilities();
  const { reports, librarySummary, loading, loadError, loadReports } = useReportLibraryResources();
  const favoritesRequests = useRequestScope();
  const [symbolFilter, setSymbolFilter] = useState("");
  const [textKeyword, setTextKeyword] = useState("");
  const [interval, setInterval] = useState<string | undefined>(undefined);
  const [strategy, setStrategy] = useState<string | undefined>(undefined);
  const [modeFilter, setModeFilter] = useState<ReportModeFilter>("all");
  const [sortKey, setSortKey] = useState<ReportSortKey>("latest");
  const [selectedReportIds, setSelectedReportIds] = useState<number[]>([]);
  const [favoriteReportIds, setFavoriteReportIds] = useState<number[]>([]);
  const [showFavoritesOnly, setShowFavoritesOnly] = useState(false);
  const [listMode, setListMode] = useState<ListMode>("table");
  const [isComparePanelOpen, setIsComparePanelOpen] = useState(false);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [messageApi, contextHolder] = message.useMessage();
  const pathname = usePathname();
  const [secondaryDataGate, setSecondaryDataGate] = useState({ pathname: "", enabled: false });
  const secondaryDataEnabled = secondaryDataGate.pathname === pathname && secondaryDataGate.enabled;
  const searchParams = useSearchParams();
  const searchPresetAppliedRef = useRef(false);

  const loadFavorites = useCallback(async () => {
    const request = favoritesRequests.begin();
    const result = await apiFetchSafe<FavoriteListResult>("/api/principal/favorites", { signal: request.signal });
    if (!request.isCurrent()) return;
    if (result.ok) setFavoriteReportIds(result.data.favorite_report_ids);
    else messageApi.warning(`收藏读取失败：${result.error.message}`);
  }, [favoritesRequests, messageApi]);

  const enableSecondaryData = useCallback(() => {
    setSecondaryDataGate({ pathname, enabled: true });
  }, [pathname]);
  useEffect(() => {
    if (pathname !== "/reports" || secondaryDataEnabled) return;
    const timer = window.setTimeout(() => {
      setSecondaryDataGate({ pathname, enabled: true });
    }, 1500);
    return () => window.clearTimeout(timer);
  }, [pathname, secondaryDataEnabled]);

  useEffect(() => {
    if (!secondaryDataEnabled) return;
    const timer = setTimeout(() => {
      void loadFavorites();
    }, 0);
    return () => clearTimeout(timer);
  }, [loadFavorites, secondaryDataEnabled]);

  const queryPreset = useMemo(() => {
    const compareIds = parseCompareIds(searchParams.getAll("compare"));
    const keywordValue = searchParams.get("keyword")?.trim().toUpperCase();
    const intervalValue = searchParams.get("interval")?.trim();
    if (compareIds.length === 0 && !keywordValue && !intervalValue) return null;
    return {
      compareIds,
      keyword: keywordValue || undefined,
      interval: intervalValue || undefined,
    };
  }, [searchParams]);

  useEffect(() => {
    if (searchPresetAppliedRef.current || !queryPreset) return;
    queueMicrotask(() => {
      if (queryPreset.keyword) setSymbolFilter(queryPreset.keyword);
      if (queryPreset.interval) setInterval(queryPreset.interval);
      if (queryPreset.compareIds.length > 0) setSelectedReportIds(queryPreset.compareIds);
      searchPresetAppliedRef.current = true;
    });
  }, [queryPreset]);

  const validFavoriteReportIds = useMemo(
    () => favoriteReportIds.filter((reportId) => reports.some((item) => item.id === reportId)),
    [favoriteReportIds, reports],
  );

  // 三个筛选下拉选项同源：都是 reports 派生且只读，把它们压到一次 reduce 里，
  // 避免连跑 3 遍 Array.from(new Set(...))。每个选项独立 .sort() 一下，
  // 保持与原来"按出现顺序"的差异。
  const filterOptions = useMemo(() => {
    const intervalSet = new Set<string>();
    const strategySet = new Set<string>();
    const symbolSet = new Set<string>();
    for (const item of reports) {
      intervalSet.add(item.interval);
      strategySet.add(item.strategy_kind);
      symbolSet.add(item.symbol);
    }
    return {
      intervalOptions: Array.from(intervalSet).map((value) => ({ label: value, value })),
      strategyOptions: Array.from(strategySet)
        .map((value) => ({ label: strategyLabel(value), value }))
        .sort((a, b) => a.label.localeCompare(b.label, "zh-Hans")),
      symbolOptions: Array.from(symbolSet)
        .map((value) => ({ label: value, value }))
        .sort((a, b) => a.value.localeCompare(b.value)),
    };
  }, [reports]);
  const { intervalOptions, strategyOptions, symbolOptions } = filterOptions;

  const filteredReports = useMemo(() => {
    return reports.filter((item) => {
      const matchesSymbol = !symbolFilter || item.symbol.toLowerCase() === symbolFilter.toLowerCase();
      const matchesKeyword = !textKeyword || fuzzyMatch(
        textKeyword,
        item.symbol,
        item.report_name,
        item.name,
        item.interval,
        strategyLabel(item.strategy_kind),
        reportInputLabel(item),
        ...enrichInstrumentAliases(item.symbol, item.name),
      );
      const matchesInterval = !interval || item.interval === interval;
      const matchesStrategy = !strategy || item.strategy_kind === strategy;
      const matchesMode = modeFilter === "all" || (item.backtest_mode || "strategy") === modeFilter;
      const matchesFavorite = !showFavoritesOnly || validFavoriteReportIds.includes(item.id);
      return matchesSymbol && matchesKeyword && matchesInterval && matchesStrategy && matchesMode && matchesFavorite;
    });
  }, [reports, symbolFilter, textKeyword, interval, strategy, modeFilter, showFavoritesOnly, validFavoriteReportIds]);

  // 单次遍历 derived：把原来散落在 useMemo 外的 positiveReports /
  // averageNetReturn / latestFilteredReportAt / bestSharpeReport / latestReport /
  // topReportMetrics 全部汇总到一次 for-of。
  // 之前 5+ 次 filter/reduce/sort 各跑一遍，每遍都再调一次 getValidationMetrics，
  // 累计 N×6+ 次 metric 提取；这里只跑 1 次。
  const filteredInsights = useMemo(() => {
    if (filteredReports.length === 0) {
      return {
        positiveCount: 0,
        averageNetReturn: 0,
        latestCreatedAt: "",
        bestSharpeReport: null,
        latestReport: null,
      };
    }
    let positiveCount = 0;
    let totalNetReturn = 0;
    let latestCreatedAt = "";
    let bestSharpeReport: ReportSummary | null = null;
    let bestSharpeValue = -Infinity;
    let latestReport: ReportSummary | null = null;
    for (const report of filteredReports) {
      const metrics = getValidationMetrics(report);
      if (metrics.netReturn > 0) positiveCount += 1;
      totalNetReturn += metrics.netReturn;
      if (report.created_at > latestCreatedAt) {
        latestCreatedAt = report.created_at;
        latestReport = report;
      }
      const sharpe = Number(report.summary_metrics.validation?.SharpeRatio ?? 0);
      if (sharpe > bestSharpeValue) {
        bestSharpeValue = sharpe;
        bestSharpeReport = report;
      }
    }
    return {
      positiveCount,
      averageNetReturn: totalNetReturn / filteredReports.length,
      latestCreatedAt,
      bestSharpeReport,
      latestReport,
    };
  }, [filteredReports]);
  const { positiveCount: positiveReports, averageNetReturn, latestCreatedAt: latestFilteredReportAt, bestSharpeReport, latestReport } = filteredInsights;

  // 把 comparedReports + favoriteReports 合并到单次 for-of：
  // 原写法 2 个 useMemo 各 filter 一遍 = 2 遍遍历 + 2 个 Set 转换 / includes 命中；
  // 现在一次循环同时按两份白名单筛 reports。Set.has 替代 includes 把 O(N×M) 拉到 O(N+M)。
  const { comparedReports, favoriteReports } = useMemo(() => {
    const selectedSet = new Set(selectedReportIds);
    const favoriteSet = new Set(validFavoriteReportIds);
    const compared: ReportSummary[] = [];
    const favorite: ReportSummary[] = [];
    for (const report of reports) {
      if (selectedSet.has(report.id)) compared.push(report);
      if (favoriteSet.has(report.id)) favorite.push(report);
    }
    return { comparedReports: compared, favoriteReports: favorite };
  }, [reports, selectedReportIds, validFavoriteReportIds]);
  const sortedReports = useMemo(
    () => [...filteredReports].sort((left, right) => compareReportsForReview(left, right, validFavoriteReportIds, sortKey)),
    [filteredReports, validFavoriteReportIds, sortKey],
  );
  // 前端分页：筛选或排序变化时重置到第一页
  const paginatedReports = useMemo(() => {
    const start = (page - 1) * pageSize;
    return sortedReports.slice(start, start + pageSize);
  }, [sortedReports, page, pageSize]);
  const topReport = sortedReports[0] ?? null;
  // 复用排序比较里已经计算好的 topReport metrics，避免再次调用 getValidationMetrics。
  const topReportMetrics = topReport ? getValidationMetrics(topReport) : null;
  const lowSampleMode = filteredReports.length <= 2;
  const compareMetricRows = [
    {
      key: "return",
      label: "累计收益",
      getValue: (report: ReportSummary) => `${getValidationMetrics(report).netReturn.toFixed(2)}%`,
      tone: (report: ReportSummary) => (getValidationMetrics(report).netReturn > 0 ? "value-up" : "value-down"),
    },
    {
      key: "drawdown",
      label: "最大回撤",
      getValue: (report: ReportSummary) => `${getValidationMetrics(report).maxDrawdown.toFixed(2)}%`,
      tone: () => "value-down",
    },
    {
      key: "sharpe",
      label: "夏普",
      getValue: (report: ReportSummary) => Number(report.summary_metrics.validation?.SharpeRatio ?? 0).toFixed(2),
      tone: () => "",
    },
    {
      key: "win-rate",
      label: "胜率",
      getValue: (report: ReportSummary) => `${Number(report.summary_metrics.validation?.WinRatePct ?? 0).toFixed(2)}%`,
      tone: () => "",
    },
    {
      // 盈亏比：平均盈利 / 平均亏损；后端在 summary_metrics.validation 下不一定
      // 返回 AvgWinAmount / AvgLossAmount，未返回时显示 "—" 并配 tooltip。
      key: "profit-loss-ratio",
      label: "盈亏比",
      getValue: (report: ReportSummary) => {
        const validation = report.summary_metrics.validation ?? {};
        const avgWin = Number(validation.AvgWinAmount ?? NaN);
        const avgLoss = Number(validation.AvgLossAmount ?? NaN);
        if (!Number.isFinite(avgWin) || !Number.isFinite(avgLoss) || avgLoss === 0) return "—";
        return (Math.abs(avgWin) / Math.abs(avgLoss)).toFixed(2);
      },
      tooltip: "AvgWinAmount / AvgLossAmount；后端 summary_metrics.validation 缺失时显示 —",
      tone: () => "",
    },
    {
      // 最大回撤天数：后端在 validation.MaxDrawdownDays 下返回；缺失则显示 "—"
      key: "max-drawdown-days",
      label: "回撤天数",
      getValue: (report: ReportSummary) => {
        const days = Number(report.summary_metrics.validation?.MaxDrawdownDays ?? NaN);
        return Number.isFinite(days) ? `${days.toFixed(0)} 天` : "—";
      },
      tooltip: "summary_metrics.validation.MaxDrawdownDays",
      tone: () => "",
    },
    {
      // 波动率（年化，%）：后端在 validation.VolatilityPct 下返回；缺失则显示 "—"
      key: "volatility",
      label: "波动率",
      getValue: (report: ReportSummary) => {
        const v = Number(report.summary_metrics.validation?.VolatilityPct ?? NaN);
        return Number.isFinite(v) ? `${v.toFixed(2)}%` : "—";
      },
      tooltip: "summary_metrics.validation.VolatilityPct（年化波动率）",
      tone: () => "",
    },
    {
      // 胜率 × 平均盈亏比 = 期望收益指标
      key: "expectancy",
      label: "期望收益",
      getValue: (report: ReportSummary) => {
        const validation = report.summary_metrics.validation ?? {};
        const winRate = Number(validation.WinRatePct ?? 0) / 100;
        const avgWin = Number(validation.AvgWinAmount ?? NaN);
        const avgLoss = Number(validation.AvgLossAmount ?? NaN);
        if (!Number.isFinite(avgWin) || !Number.isFinite(avgLoss)) return "—";
        // 期望 = 胜率 × 盈 + (1-胜率) × 亏；输出金额而非百分比，便于与盈亏比区分
        return (winRate * avgWin + (1 - winRate) * avgLoss).toFixed(2);
      },
      tooltip: "胜率×AvgWinAmount + (1-胜率)×AvgLossAmount",
      tone: (report: ReportSummary) => {
        const validation = report.summary_metrics.validation ?? {};
        const winRate = Number(validation.WinRatePct ?? 0) / 100;
        const avgWin = Number(validation.AvgWinAmount ?? NaN);
        const avgLoss = Number(validation.AvgLossAmount ?? NaN);
        if (!Number.isFinite(avgWin) || !Number.isFinite(avgLoss)) return "";
        return winRate * avgWin + (1 - winRate) * avgLoss >= 0 ? "value-up" : "value-down";
      },
    },
  ] as const;

  // 市场聚合视图：按市场分组，计算每个市场的汇总指标。
  const marketGroups = useMemo(() => {
    const groups = new Map<string, { market: string; reports: ReportSummary[] }>();
    for (const report of filteredReports) {
      const market = reportMarket(report) || "其他";
      const existing = groups.get(market);
      if (existing) {
        existing.reports.push(report);
      } else {
        groups.set(market, { market, reports: [report] });
      }
    }
    return Array.from(groups.values()).map((group) => {
      const metrics = group.reports.map((r) => getValidationMetrics(r));
      const avgReturn = metrics.length > 0
        ? metrics.reduce((s, m) => s + m.netReturn, 0) / metrics.length
        : 0;
      const positiveCount = metrics.filter((m) => m.netReturn > 0).length;
      const avgSharpe = group.reports.length > 0
        ? group.reports.reduce((s, r) => s + Number(r.summary_metrics.validation?.SharpeRatio ?? 0), 0) / group.reports.length
        : 0;
      const bestReport = [...group.reports].sort((a, b) => getValidationMetrics(b).netReturn - getValidationMetrics(a).netReturn)[0];
      return {
        market: group.market,
        count: group.reports.length,
        avgReturn,
        positiveCount,
        positiveRate: group.reports.length > 0 ? positiveCount / group.reports.length : 0,
        avgSharpe,
        bestReport,
        reports: group.reports,
      };
    }).sort((a, b) => b.avgReturn - a.avgReturn);
  }, [filteredReports]);

  const activeFilterCount = [symbolFilter, textKeyword, interval, strategy, modeFilter !== "all" ? modeFilter : "", showFavoritesOnly ? "favorite" : ""].filter(Boolean).length;
  const currentSortLabel = REPORT_SORT_OPTIONS.find((item) => item.value === sortKey)?.label ?? "最新更新";
  const filterSummaryText = [
    activeFilterCount > 0 ? `当前启用 ${activeFilterCount} 项筛选` : "当前未附加筛选条件",
    showFavoritesOnly ? `只看收藏 ${favoriteReports.length} 份` : `结果库 ${reports.length} 份`,
    `排序 ${currentSortLabel}`,
    latestFilteredReportAt ? `最新 ${formatDateTime(latestFilteredReportAt)}` : "暂无最新结果",
  ].join(" · ");
  const heroSubtitleText = lowSampleMode
    ? "对历史报告表现做轻量复盘，先确认当前焦点样本，再决定下一轮补样本方向。"
    : "对历史报告表现、识别稳健策略族群，提炼可复用的市场假设。";
  const heroMetaText = lowSampleMode
    ? `当前筛选覆盖 ${filteredReports.length} 份报告，平均累计收益 ${averageNetReturn.toFixed(2)}%，最近更新 ${latestFilteredReportAt ? formatDateTime(latestFilteredReportAt) : "暂无"}。`
    : `当前筛选覆盖 ${filteredReports.length} 份报告，平均累计收益 ${averageNetReturn.toFixed(2)}%；正收益 ${positiveReports} 份，收藏 ${favoriteReports.length} 份，最近更新 ${latestFilteredReportAt ? formatDateTime(latestFilteredReportAt) : "暂无"}。`;
  const emptyCompareHint = topReport
    ? lowSampleMode
      ? `当前仅 ${filteredReports.length} 份结果，先把焦点加入对比，再沿同标的同周期补 1-2 份样本。`
      : "从列表加入 1-4 份报告后，这里会出现对比清单和指标矩阵。"
    : "先生成至少 1 份报告，再开始建立对比区。";
  const insightItems = [
    {
      key: "focus",
      tone: "tone-success",
      title: topReport
        ? lowSampleMode && topReportMetrics?.closedTrades === 0
          ? `${topReport.report_name || `#${topReport.id}`} 当前更适合作为触发条件诊断样本`
          : `${topReport.report_name || `#${topReport.id}`} 更适合作为当前焦点`
        : "暂无焦点报告",
      description: topReport
        ? lowSampleMode
          ? `${reportMarket(topReport)} · ${topReport.symbol} 样本仍少，先确认这份结果为什么 ${topReportMetrics?.closedTrades === 0 ? "没有成交" : "成为焦点"}。`
          : `${reportMarket(topReport)} · ${topReport.symbol} 在当前筛选下收益与回撤平衡更优。`
        : "先放宽筛选条件或生成更多报告。",
    },
    {
      key: "sample",
      tone: "tone-brand",
      title: lowSampleMode
        ? "当前库样本不足，先补横向对照"
        : bestSharpeReport
          ? `${bestSharpeReport.report_name || `#${bestSharpeReport.id}`} 的风险调整收益更优`
          : "夏普信息不足",
      description: lowSampleMode
        ? "优先沿相同标的、周期或模板再补 1-2 份报告，避免只凭单次结果下结论。"
        : bestSharpeReport
          ? `当前最高夏普 ${Number(bestSharpeReport.summary_metrics.validation?.SharpeRatio ?? 0).toFixed(2)}，适合作为下一轮模板参考。`
          : "等待更多报告或后端补齐指标。",
    },
    {
      key: "latest",
      tone: "tone-warning",
      title: latestReport ? `${latestReport.report_name || `#${latestReport.id}`} 是最新运行结果` : "暂无最近运行",
      description: latestReport
        ? lowSampleMode
          ? `生成于 ${formatDateTime(latestReport.created_at)}，可先确认它和焦点报告是否共享参数口径。`
          : `生成于 ${formatDateTime(latestReport.created_at)}，可优先检查它和焦点报告是否共享参数口径。`
        : "当前库中还没有报告。",
    },
  ] as const;
  // 筛选或排序变化时重置到第一页
  useEffect(() => {
    // 将派生状态更新放到当前 effect 之后，避免筛选变更与表格渲染互相级联。
    queueMicrotask(() => setPage(1));
  }, [symbolFilter, textKeyword, interval, strategy, modeFilter, showFavoritesOnly, sortKey]);

  const hasActiveFilters = Boolean(symbolFilter || textKeyword || interval || strategy || modeFilter !== "all" || showFavoritesOnly);

  function clearFilters() {
    setSymbolFilter("");
    setTextKeyword("");
    setInterval(undefined);
    setStrategy(undefined);
    setModeFilter("all");
    setShowFavoritesOnly(false);
  }

  function toggleCompare(reportId: number) {
    setSelectedReportIds((current) => {
      if (current.includes(reportId)) return current.filter((item) => item !== reportId);
      if (current.length >= 4) {
        messageApi.warning("最多只能对比 4 份报告");
        return current;
      }
      return [...current, reportId];
    });
  }

  function toggleFavorite(reportId: number) {
    const isFavorited = favoriteReportIds.includes(reportId);
    // 乐观更新：先改本地状态，再请求服务端。
    favoritesRequests.cancel();
    setFavoriteReportIds((current) =>
      isFavorited ? current.filter((item) => item !== reportId) : [reportId, ...current],
    );
    const request = isFavorited
      ? apiFetch<FavoriteToggleResult>(`/api/principal/favorites/${reportId}`, { method: "DELETE" })
      : apiFetch<FavoriteToggleResult>(`/api/principal/favorites/${reportId}`, { method: "POST" });
    void request
      .then((result) => {
        if (result.favorited) {
          messageApi.success(`已收藏报告 #${reportId}`);
        } else {
          messageApi.success(`已取消收藏报告 #${reportId}`);
        }
      })
      .catch((failure: unknown) => {
        // 回滚乐观更新
        setFavoriteReportIds((current) =>
          isFavorited ? [reportId, ...current.filter((item) => item !== reportId)] : current.filter((item) => item !== reportId),
        );
        messageApi.error(failure instanceof Error ? failure.message : "收藏操作失败");
      });
  }

  async function deleteReport(reportId: number) {
    try {
      await apiFetch<ReportDeleteResult>(`/api/reports/${reportId}`, { method: "DELETE" });
      favoritesRequests.cancel();
      setSelectedReportIds((current) => current.filter((item) => item !== reportId));
      setFavoriteReportIds((current) => current.filter((item) => item !== reportId));
      messageApi.success(`已删除报告 #${reportId}`);
      await loadReports(false);
    } catch (failure) {
      messageApi.error(failure instanceof Error ? failure.message : "删除报告失败");
    }
  }

  // 批量导出 CSV：先尝试 POST /api/reports/export.csv 走聚合接口；
  // 后端 404 / 405 时降级为按份下载 /api/reports/{id}/export.csv，循环触发。
  // 这样即便后端聚合接口暂未实现，用户也能逐份拿到数据。
  async function handleBulkExport() {
    const targets = selectedReportIds.length > 0 ? selectedReportIds : reports.map((r) => r.id);
    if (targets.length === 0) {
      messageApi.warning("当前没有可导出的报告");
      return;
    }
    const hiddenLink = document.createElement("a");
    document.body.appendChild(hiddenLink);
    hiddenLink.style.display = "none";

    let aggregated = false;
    try {
      const response = await fetch("/api/reports/export.csv", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ids: targets }),
      });
      if (response.ok) {
        const blob = await response.blob();
        const url = URL.createObjectURL(blob);
        hiddenLink.href = url;
        hiddenLink.download = `reports-batch-${Date.now()}.csv`;
        hiddenLink.click();
        URL.revokeObjectURL(url);
        aggregated = true;
      } else {
        // 服务端聚合接口未实现 / 拒绝，落到逐份下载
        console.warn(`批量导出聚合接口返回 ${response.status}，改用逐份下载`);
      }
    } catch (failure) {
      console.warn("批量导出聚合接口不可用，改用逐份下载", failure);
    }

    if (!aggregated) {
      for (const id of targets) {
        window.open(`/api/reports/${id}/export.csv`, "_blank", "noopener,noreferrer");
      }
      messageApi.warning(`后端未提供批量聚合导出，已改为逐份下载 ${targets.length} 份`);
    } else {
      messageApi.success(`已导出 ${targets.length} 份报告`);
    }
    document.body.removeChild(hiddenLink);
  }

  // 批量操作：按当前 selectedReportIds 集合，触发对所有目标报告的
  // POST/DELETE /api/principal/favorites/{id}；"移出对比"是纯本地动作。
  async function handleBulkAction(kind: "favorite" | "unfavorite" | "clear-compare") {
    if (kind === "clear-compare") {
      setSelectedReportIds([]);
      return;
    }
    const targets =
      selectedReportIds.length > 0 ? selectedReportIds : favoriteReportIds;
    if (targets.length === 0) {
      messageApi.warning("当前没有可操作的目标报告，请先在列表里加入对比或收藏");
      return;
    }
    const method = kind === "favorite" ? "POST" : "DELETE";
    favoritesRequests.cancel();
    const results = await Promise.allSettled(
      targets.map((id) =>
        apiFetch<FavoriteToggleResult>(`/api/principal/favorites/${id}`, { method }),
      ),
    );
    const succeeded = results.filter((r) => r.status === "fulfilled").length;
    const failed = results.length - succeeded;
    if (kind === "favorite") {
      setFavoriteReportIds((current) => Array.from(new Set([...targets, ...current])));
    } else {
      setFavoriteReportIds((current) => current.filter((id) => !targets.includes(id)));
    }
    if (failed === 0) {
      messageApi.success(
        kind === "favorite" ? `已批量收藏 ${succeeded} 份报告` : `已批量取消收藏 ${succeeded} 份报告`,
      );
    } else {
      messageApi.warning(
        kind === "favorite"
          ? `批量收藏完成：成功 ${succeeded} / 失败 ${failed}`
          : `批量取消收藏完成：成功 ${succeeded} / 失败 ${failed}`,
      );
    }
  }

  const heroActions = (
    <>
      {isModuleEnabled("backtests") && <IntentLink href="/backtests">
        <Button type="primary" icon={<PlusOutlined />}>新建回测</Button>
      </IntentLink>}
      {isModuleEnabled("backtests") && topReport ? (
        <IntentLink href={buildRerunHref(topReport)}>
          <Button icon={<PlayCircleOutlined />}>按此配置重跑</Button>
        </IntentLink>
      ) : null}
      <Button icon={<ReloadOutlined />} onClick={() => void loadReports(false)}>刷新</Button>
      <Button
        icon={showFavoritesOnly ? <StarFilled /> : <StarOutlined />}
        onClick={() => setShowFavoritesOnly((current) => !current)}
      >
        {showFavoritesOnly ? `只看收藏 (${favoriteReports.length})` : "只看收藏"}
      </Button>
    </>
  );
  return {
    loading,
    reports,
    contextHolder,
    heroSubtitleText,
    heroMetaText,
    heroActions,
    loadError,
    loadReports,
    enableSecondaryData,
    secondaryDataEnabled,
    comparedReports,
    isComparePanelOpen,
    setIsComparePanelOpen,
    toggleCompare,
    emptyCompareHint,
    topReport,
    compareMetricRows,
    setSelectedReportIds,
    lowSampleMode,
    insightItems,
    symbolFilter,
    setSymbolFilter,
    symbolOptions,
    interval,
    setInterval,
    intervalOptions,
    strategy,
    setStrategy,
    strategyOptions,
    modeFilter,
    setModeFilter,
    textKeyword,
    setTextKeyword,
    sortKey,
    setSortKey,
    listMode,
    setListMode,
    clearFilters,
    hasActiveFilters,
    filterSummaryText,
    librarySummary,
    latestFilteredReportAt,
    filteredReports,
    averageNetReturn,
    positiveReports,
    favoriteReports,
    sortedReports,
    handleBulkExport,
    handleBulkAction,
    showFavoritesOnly,
    marketGroups,
    paginatedReports,
    validFavoriteReportIds,
    selectedReportIds,
    toggleFavorite,
    deleteReport,
    pageSize,
    page,
    setPage,
    setPageSize,
  };
}
