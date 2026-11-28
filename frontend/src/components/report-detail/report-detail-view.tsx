"use client";

import { useCallback, useState, type ReactElement } from "react";
import dynamic from "next/dynamic";
import { useRouter } from "next/navigation";
import {
  FileExcelOutlined,
  FilePdfOutlined,
  LinkOutlined,
  StarOutlined,
} from "@ant-design/icons";
import { Skeleton, message } from "antd";
import { apiFetch, apiFetchSafe } from "@/lib/api";
import type { FavoriteListResult, FavoriteToggleResult, NoteContent, ReportDeleteResult, ReportDetail, ReportShareResult } from "@/lib/api-types/research";
import { InlineErrorBanner, PageErrorState } from "@/components/platform-ui";
import {
  buildCompareHref,
  getPerformanceMetrics,
  getRiskMetrics,
  getTradeQualityMetrics,
  readTemplateName,
} from "@/lib/report-detail-format";
import { useReportDetailResources } from "./use-report-detail-resources";
import { useReportWindowNavigation } from "./use-report-window-navigation";
import { useRequestScope } from "@/hooks/use-request-scope";
import { ReportDetailHeader } from "./report-detail-header";
import { ReportDetailLayout } from "./report-detail-layout";
import { VerdictBand } from "./verdict-band";
import { DecisionRailGuides } from "./decision-rail-guides";
import { WindowTable } from "./window-table";
import { InterpretationTable } from "./interpretation-table";
import type { CliReportWindow } from "@/lib/api-types/research";
import type { BacktestTradeMarker } from "@/hooks/use-trade-markers";

// 报告详情首屏优先展示结论与概览；图表、配置和大表在首个请求里按需加载，
// 避免冷启动时整页模块图过重拖慢 hero 可见时间。
const DeferredEquitySection = dynamic(
  () => import("./equity-section").then((module) => module.EquitySection),
  {
    ssr: false,
    loading: () => (
      <section className="section-card rd-equity-panel">
        <div className="rd-section-body">
          <Skeleton active paragraph={{ rows: 6 }} />
        </div>
      </section>
    ),
  },
);

const DeferredConfigSection = dynamic(
  () => import("./config-section").then((module) => module.ConfigSection),
  {
    ssr: false,
    loading: () => (
      <section className="section-card">
        <div className="rd-section-body">
          <Skeleton active paragraph={{ rows: 5 }} />
        </div>
      </section>
    ),
  },
);

const DeferredTradesSection = dynamic(
  () => import("./trades-section").then((module) => module.TradesSection),
  {
    ssr: false,
    loading: () => (
      <section className="section-card">
        <div className="rd-section-body">
          <Skeleton active paragraph={{ rows: 4 }} />
        </div>
      </section>
    ),
  },
);

const DeferredEventsSection = dynamic(
  () => import("./events-section").then((module) => module.EventsSection),
  {
    ssr: false,
    loading: () => (
      <section className="section-card">
        <div className="rd-section-body">
          <Skeleton active paragraph={{ rows: 4 }} />
        </div>
      </section>
    ),
  },
);

const DeferredKlineWithTrades = dynamic(
  () => import("./kline-with-trades").then((module) => module.KlineWithTrades),
  {
    ssr: false,
    loading: () => (
      <section id="report-kline-section" className="section-card rd-chart-card" aria-label="K 线与买卖点">
        <div className="rd-section-heading">
          <div>
            <span className="wb-kicker">K line</span>
            <h2>K 线 + 买卖点</h2>
            <p>正在加载 K 线图和价格条。</p>
          </div>
        </div>
        <Skeleton active paragraph={{ rows: 4 }} />
      </section>
    ),
  },
);

// 报告快速操作面板（PDF / CSV / 分享 / 收藏）的统一类型，便于扩展。
type QuickActionKey = "pdf" | "csv" | "share" | "favorite";

type QuickActionDescriptor = {
  key: QuickActionKey;
  icon: ReactElement;
  title: string;
  detail: string;
  disabled: boolean;
};

type ReportDetailViewProps = {
  reportId: string;
};

export function ReportDetailView({ reportId }: ReportDetailViewProps) {
  return <ReportDetailWorkspace key={reportId} reportId={reportId} />;
}

function ReportDetailWorkspace({ reportId }: ReportDetailViewProps) {
  const [deleting, setDeleting] = useState(false);
  const [secondaryDataReady, setSecondaryDataReady] = useState(false);
  const [noteHydrated, setNoteHydrated] = useState(false);
  const [messageApi, contextHolder] = message.useMessage();
  const router = useRouter();
  const { report, detailsLoaded, peerReports, loadError, partialError, loadReportDetail, loadPeerReports } = useReportDetailResources(reportId, secondaryDataReady);
  const { activeWindowLabel, handleSelectWindow } = useReportWindowNavigation();
  const noteRequests = useRequestScope();
  const favoriteRequests = useRequestScope();

  const handleDeleteReport = useCallback(async () => {
    if (!report || deleting) {
      return;
    }
    setDeleting(true);
    try {
      await apiFetch<ReportDeleteResult>(`/api/reports/${report.id}`, { method: "DELETE" });
      messageApi.success(`已删除报告 #${report.id}`);
      router.push("/reports");
      router.refresh();
    } catch (failure) {
      messageApi.error(failure instanceof Error ? failure.message : "删除报告失败");
      setDeleting(false);
    }
  }, [deleting, messageApi, report, router]);

  // 报告快速操作处理：4 个动作（PDF / CSV / 分享 / 收藏）已全部接通后端。
  // 下载走 ``window.open`` 让浏览器自己处理 ``Content-Disposition: attachment``。
  const [downloading, setDownloading] = useState<QuickActionKey | null>(null);
  const [noteBody, setNoteBody] = useState<string>("");
  const [noteUpdatedAt, setNoteUpdatedAt] = useState<string | null>(null);
  const [noteSaving, setNoteSaving] = useState<boolean>(false);
  const [isFavorited, setIsFavorited] = useState<boolean>(false);
  // 加载备注 + 收藏状态。
  const loadNote = useCallback(async () => {
    if (noteHydrated || noteBody.trim()) return;
    const request = noteRequests.begin();
    const result = await apiFetchSafe<NoteContent>(`/api/reports/${reportId}/note`, { signal: request.signal });
    if (!request.isCurrent()) return;
    if (result.ok) {
      setNoteBody(result.data.body ?? "");
      setNoteUpdatedAt(result.data.updated_at ?? null);
      setNoteHydrated(true);
    } else {
      // 备注读取失败要显式提示，否则用户改了备注、保存时才发现接口不通，体验断裂。
      // 不覆盖 noteBody 保留用户已输入的内容。
      messageApi.warning(`备注读取失败：${result.error.message}`);
    }
  }, [noteBody, noteHydrated, reportId, messageApi, noteRequests]);

  const loadFavoriteState = useCallback(async () => {
    const request = favoriteRequests.begin();
    const result = await apiFetchSafe<FavoriteListResult>("/api/principal/favorites", { signal: request.signal });
    if (!request.isCurrent()) return;
    if (result.ok) {
      setIsFavorited(result.data.favorite_report_ids.includes(Number(reportId)));
    }
  }, [reportId, favoriteRequests]);

  const handleSaveNote = useCallback(async () => {
    if (noteSaving) return;
    setNoteSaving(true);
    try {
      const result = await apiFetch<NoteContent>(`/api/reports/${reportId}/note`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ body: noteBody }),
      });
      setNoteUpdatedAt(result.updated_at ?? null);
      messageApi.success("备注已保存");
    } catch (failure) {
      // 404 表示报告已被删除；其他错误维持原样。失败时给用户可执行的指引。
      const isNotFound = failure instanceof Error && /404/.test(failure.message);
      messageApi.error(
        isNotFound
          ? "该报告已被删除，刷新以同步"
          : failure instanceof Error
            ? failure.message
            : "保存备注失败",
      );
    } finally {
      setNoteSaving(false);
    }
  }, [noteBody, noteSaving, reportId, messageApi]);

  const handleQuickAction = useCallback(
    async (action: QuickActionDescriptor, target: ReportDetail) => {
      if (action.disabled || downloading) return;
      if (action.key === "pdf") {
        setDownloading("pdf");
        try {
          window.open(`/api/reports/${target.id}/export.pdf`, "_blank", "noopener,noreferrer");
          messageApi.success(`已触发 PDF 导出：report #${target.id}`);
        } finally {
          setDownloading(null);
        }
        return;
      }
      if (action.key === "csv") {
        setDownloading("csv");
        try {
          window.open(`/api/reports/${target.id}/export.csv`, "_blank", "noopener,noreferrer");
          messageApi.success(`已触发 CSV 导出：report #${target.id}`);
        } finally {
          setDownloading(null);
        }
        return;
      }
      if (action.key === "share") {
        // 调用 ST-04 分享接口，把生成的 URL 写到剪贴板并提示用户。
        setDownloading("share");
        try {
          const share = await apiFetch<ReportShareResult>(
            `/api/reports/${target.id}/share`,
            {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ ttl_seconds: 7 * 24 * 3600 }),
            },
          );
          const absoluteUrl =
            typeof window !== "undefined"
              ? `${window.location.origin}${share.url}`
              : share.url;
          if (
            typeof navigator !== "undefined" &&
            navigator.clipboard &&
            typeof navigator.clipboard.writeText === "function"
          ) {
            await navigator.clipboard.writeText(absoluteUrl).catch(() => undefined);
            messageApi.success(`分享链接已复制到剪贴板（${share.expires_at} 过期）`);
          } else {
            messageApi.success(`分享链接已生成：${absoluteUrl}`);
          }
        } catch (failure) {
          messageApi.error(failure instanceof Error ? failure.message : "生成分享链接失败");
        } finally {
          setDownloading(null);
        }
        return;
      }
      // 收藏功能：调用 ``/api/principal/favorites/{id}`` 切换。
      if (action.key === "favorite") {
        favoriteRequests.cancel();
        setDownloading("favorite");
        try {
          const toggle = isFavorited
            ? await apiFetch<FavoriteToggleResult>(
                `/api/principal/favorites/${target.id}`,
                { method: "DELETE" },
              )
            : await apiFetch<FavoriteToggleResult>(
                `/api/principal/favorites/${target.id}`,
                { method: "POST" },
              );
          setIsFavorited(toggle.favorited);
          messageApi.success(toggle.favorited ? `已收藏报告 #${target.id}` : `已取消收藏报告 #${target.id}`);
        } catch (failure) {
          messageApi.error(failure instanceof Error ? failure.message : "收藏操作失败");
        } finally {
          setDownloading(null);
        }
        return;
      }
      messageApi.info(`${action.title}：${action.detail}`);
    },
    [downloading, messageApi, isFavorited, favoriteRequests],
  );

  if (!report) {
    if (loadError) {
      return (
        <PageErrorState
          title="报告详情暂时不可用"
          description={loadError}
          onRetry={() => void loadReportDetail()}
        />
      );
    }
    return null;
  }

  const templateSnapshot = report.artifacts.template_snapshot as Record<string, unknown> | undefined;
  const performance = getPerformanceMetrics(report);
  const risk = getRiskMetrics(report);
  const tradeQuality = getTradeQualityMetrics(report);
  const netReturn = performance.cumulativeReturnPct;
  const maxDrawdown = risk.maxDrawdownPct;
  const closedTrades = tradeQuality.tradeCount;
  const lowSampleMode = closedTrades === 0;
  const templateName = readTemplateName(report);
  const compareHref = buildCompareHref(report);

  // 子任务 5：把 ``report.trades`` 翻译成 ``BacktestTradeMarker``
  // 形态（与 ``useTradeMarkers`` 入参一致），同时按当前选中窗口
  // 抽出 summary_metrics.extra 的窗口级字段。K 线 + 解读表 + 侧栏
  // 全部消费这个 view-model。
  const windowsForView: CliReportWindow[] = report.windows ?? [];
  const activeWindowLabelView =
    activeWindowLabel || windowsForView[0]?.window_label || "";
  const activeWindowForView: CliReportWindow | null =
    windowsForView.find((item) => item.window_label === activeWindowLabelView) ?? null;
  const tradeMarkersForView: BacktestTradeMarker[] = (report.trades ?? []).map((trade) => ({
    trade_time: trade.trade_time,
    side: trade.side === "buy" ? "buy" : "sell",
    price: trade.price,
    trade_type: trade.trade_type,
    note: trade.note,
    pnl: trade.pnl ?? null,
    peak_return_pct_in_position: trade.peak_return_pct_in_position ?? null,
    trough_return_pct_in_position: trade.trough_return_pct_in_position ?? null,
    peak_bar_time_in_position: trade.peak_bar_time_in_position ?? null,
    trough_bar_time_in_position: trade.trough_bar_time_in_position ?? null,
  }));
  const summaryExtrasView =
    (report.summary_metrics as Record<string, unknown> | undefined)?.extra ?? {};
  const pickNumber = (key: string): number | null => {
    const value = (summaryExtrasView as Record<string, unknown>)[key];
    return typeof value === "number" && Number.isFinite(value) ? value : null;
  };
  const pickString = (key: string): string | null => {
    const value = (summaryExtrasView as Record<string, unknown>)[key];
    return typeof value === "string" ? value : null;
  };
  const klineSection = secondaryDataReady ? (
    <DeferredKlineWithTrades
      symbol={report.symbol}
      symbolName={report.name}
      interval={report.interval}
      datasetStart={report.dataset_start ?? ""}
      datasetEnd={report.dataset_end ?? ""}
      trades={tradeMarkersForView}
      window={activeWindowForView}
      peakReturnPctInWindow={pickNumber("peak_return_pct_in_window")}
      troughReturnPctInWindow={pickNumber("trough_return_pct_in_window")}
      peakBarTimeInWindow={pickString("peak_bar_time_in_window")}
      troughBarTimeInWindow={pickString("trough_bar_time_in_window")}
      peakEquityInWindow={pickNumber("peak_equity_in_window")}
      troughEquityInWindow={pickNumber("trough_equity_in_window")}
    />
  ) : (
    <section id="report-kline-section" className="section-card rd-chart-card" aria-label="K 线与买卖点">
      <div className="rd-section-heading">
        <div>
          <span className="wb-kicker">K line</span>
          <h2>K 线 + 买卖点</h2>
          <p>首屏先展示结论与净值摘要，K 线图和价格条随后加载。</p>
        </div>
        <button
          type="button"
          className="report-summary-button"
          onClick={() => setSecondaryDataReady(true)}
        >
          加载 K 线图
        </button>
      </div>
      <Skeleton active paragraph={{ rows: 4 }} />
    </section>
  );

  const pageNavItems = [
    { key: "verdict", label: "结论", href: "#report-verdict" },
    { key: "windows", label: "逐窗口对比", href: "#report-window-table" },
    { key: "interp", label: "指标解读", href: "#report-interpretation" },
    { key: "equity", label: "净值曲线", href: "#report-equity" },
    { key: "kline", label: "K 线 + 买卖点", href: "#report-kline-section" },
    { key: "config", label: "配置快照", href: "#report-config" },
    { key: "peers", label: "同标的对比", href: "#report-peers" },
    { key: "trades", label: "成交明细", href: "#report-trades" },
    { key: "events", label: "事件背景", href: "#report-events" },
  ] as const;
  const quickActionItems: QuickActionDescriptor[] = [
    {
      key: "pdf",
      icon: <FilePdfOutlined />,
      title: "导出报告 PDF",
      detail: "将报告打包成单文件 PDF（含权益曲线图与成交明细）。",
      disabled: false,
    },
    {
      key: "csv",
      icon: <FileExcelOutlined />,
      title: "导出数据 CSV",
      detail: "分四段导出：meta / equity / trades / events，便于 Excel 复盘。",
      disabled: false,
    },
    {
      key: "share",
      icon: <LinkOutlined />,
      title: "生成分享链接",
      detail: "生成 7 天过期的只读分享 URL，自动写入剪贴板。",
      disabled: false,
    },
    {
      key: "favorite",
      icon: <StarOutlined />,
      title: isFavorited ? "取消收藏报告" : "收藏报告",
      detail: isFavorited ? "已加入收藏；点击可取消。" : "加入收藏后可跨设备保持。",
      disabled: false,
    },
  ];

  return (
    <div className="page-stack">
      {contextHolder}
      {partialError ? (
        <InlineErrorBanner
          message={partialError}
          onRetry={() => void loadPeerReports()}
          retryLabel="重新读取对比列表"
        />
      ) : null}

      <ReportDetailHeader
        report={report}
        lowSampleMode={lowSampleMode}
        deleting={deleting}
        onDelete={handleDeleteReport}
      />

      <ReportDetailLayout
        main={
          <>
            <div id="report-verdict">
              <VerdictBand report={report} templateName={templateName} lowSampleMode={lowSampleMode} />
            </div>
            {/* 子任务 5：多窗口报告时，K 线 + 买卖点 + 侧栏放在
               verdict 之后，让"先看结论、再看分窗口对比、最后看
               单窗口 K 线 + 收益"的阅读流自然。 */}
            {report.windows && report.windows.length > 0 ? (
              <WindowTable
                windows={report.windows}
                selectedWindowLabel={activeWindowLabel || report.windows[0].window_label}
                onSelectWindow={handleSelectWindow}
              />
            ) : null}
            {report.windows && report.windows.length > 0 ? (
              <InterpretationTable windows={report.windows} />
            ) : null}
            <div id="report-equity">
              <DeferredEquitySection
                report={report}
                detailsLoaded={detailsLoaded}
                netReturn={netReturn}
                maxDrawdown={maxDrawdown}
                closedTrades={closedTrades}
                lowSampleMode={lowSampleMode}
              />
            </div>
            {klineSection}
            <div id="report-config">
              <DeferredConfigSection
                report={report}
                templateSnapshot={templateSnapshot}
                peerReports={peerReports}
                netReturn={netReturn}
                maxDrawdown={maxDrawdown}
                closedTrades={closedTrades}
              />
            </div>
            <div className="rd-detail-bottom-grid">
              <div id="report-trades">
                <DeferredTradesSection trades={report.trades} detailsLoaded={detailsLoaded} />
              </div>
              <div id="report-events">
                <DeferredEventsSection events={report.events} detailsLoaded={detailsLoaded} />
              </div>
            </div>
          </>
        }
        rail={
          <>
            <section className="section-card rd-rail-card rd-page-nav-card" aria-label="页面导航">
              <header className="rd-rail-head">
                <h3 className="rd-rail-title">页面导航</h3>
              </header>
              <div className="rd-rail-body rd-page-nav-body">
                {pageNavItems.map((item) => (
                  <a key={item.key} href={item.href} className="rd-page-nav-link">
                    {item.label}
                  </a>
                ))}
              </div>
            </section>
            <section
              className="section-card rd-rail-card"
              aria-label="快速操作"
              onMouseEnter={() => void loadFavoriteState()}
            >
              <header className="rd-rail-head">
                <div className="rd-rail-heading-stack">
                  <span className="rd-rail-kicker">设计稿能力</span>
                  <h3 className="rd-rail-title">快速操作</h3>
                </div>
              </header>
              <div className="rd-rail-body">
                <div className="rd-quick-action-grid">
                  {quickActionItems.map((item) => (
                    <button
                      key={item.key}
                      type="button"
                      className="rd-quick-action-card"
                      disabled={item.disabled || downloading === item.key}
                      aria-busy={downloading === item.key}
                      onClick={() => void handleQuickAction(item, report)}
                    >
                      <span className="rd-quick-action-icon">{item.icon}</span>
                      <span className="rd-quick-action-copy">
                        <strong>{item.title}</strong>
                        <small>{item.detail}</small>
                      </span>
                    </button>
                  ))}
                </div>
              </div>
            </section>
            <DecisionRailGuides
              report={report}
              netReturn={netReturn}
              maxDrawdown={maxDrawdown}
              closedTrades={closedTrades}
              compareHref={compareHref}
            />
            <section className="section-card rd-rail-card rd-notes-card" aria-label="备注">
              <header className="rd-rail-head">
                <div className="rd-rail-heading-stack">
                  <span className="rd-rail-kicker">手动补充</span>
                  <h3 className="rd-rail-title">备注</h3>
                </div>
                <span className="tag-pill">{noteSaving ? "保存中" : noteUpdatedAt ? "已同步" : "本地草稿"}</span>
              </header>
              <div className="rd-rail-body">
                <div className="rd-note-placeholder">
                  <p>备注会按 principal 持久化到后端，可在多设备同步；不会随报告导出。</p>
                  <textarea
                    aria-label="报告备注输入框"
                    placeholder="点此添加备注后保存..."
                    rows={5}
                    value={noteBody}
                    maxLength={32000}
                    onFocus={() => void loadNote()}
                    onChange={(event) => {
                      noteRequests.cancel();
                      setNoteHydrated(true);
                      setNoteBody(event.target.value);
                    }}
                  />
                  <div className="rd-note-actions">
                    <button
                      type="button"
                      className="report-summary-button"
                      disabled={noteSaving}
                      onClick={() => void handleSaveNote()}
                    >
                      保存备注
                    </button>
                    <span className="rd-note-status">
                      {noteUpdatedAt ? `最近更新：${noteUpdatedAt}` : "暂无备注"}
                    </span>
                  </div>
                </div>
              </div>
            </section>
          </>
        }
      />
    </div>
  );
}
