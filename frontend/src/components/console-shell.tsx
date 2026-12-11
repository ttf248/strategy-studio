"use client";

// 共用导航与内容容器；K 线和股票池定投将主导航默认收进抽屉。

import {
  AreaChartOutlined,
  AppstoreOutlined,
  BellOutlined,
  BarChartOutlined,
  FundProjectionScreenOutlined,
  ExperimentOutlined,
  HomeOutlined,
  LineChartOutlined,
  MenuOutlined,
  ToolOutlined,
} from "@ant-design/icons";
import { Drawer, Empty, Tooltip, message } from "antd";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { apiFetchSafe } from "@/lib/api";
import type { DashboardSnapshot } from "@/lib/api-types/platform";
import type { StrategyTemplate } from "@/lib/api-types/research";
import { useApiResource } from "@/lib/api-resource";
import { useActivityRefresh } from "@/lib/use-activity-refresh";
import {
  DashboardSnapshotProvider,
  type DashboardSnapshotState,
} from "@/components/dashboard-snapshot-context";
import { ThemeSwitcher } from "@/components/theme-switcher";
import { ModuleScopeBadge } from "@/components/module-scope-badge";
import { RouteCapabilityGuard } from "@/components/module-disabled-state";
import { useRuntimeCapabilities } from "@/components/runtime-capabilities-context";
import { matchesRoute, type NavIconKey } from "@/lib/runtime-capabilities";
import { GlobalSearchBox } from "@/components/global-search-box";

type ConsoleShellProps = {
  children: ReactNode;
};

function WorkspaceNavigation({ children }: { children: ReactNode }) {
  const [open, setOpen] = useState(false);
  const panelRef = useRef<HTMLDivElement>(null);
  const focusSearchRef = useRef(false);

  useEffect(() => {
    const handleShortcut = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
        focusSearchRef.current = true;
        setOpen(true);
      }
    };
    document.addEventListener("keydown", handleShortcut, true);
    return () => document.removeEventListener("keydown", handleShortcut, true);
  }, []);

  return (
    <>
      <button
        type="button"
        className="workspace-navigation-trigger"
        aria-label="展开主导航"
        aria-expanded={open}
        aria-controls="workspace-navigation-panel"
        onClick={() => setOpen(true)}
      >
        <MenuOutlined />
      </button>
      <Drawer
        title="导航与搜索"
        placement="left"
        size={360}
        open={open}
        onClose={() => setOpen(false)}
        afterOpenChange={(visible) => {
          if (visible && focusSearchRef.current) {
            panelRef.current?.querySelector<HTMLInputElement>('input[aria-label="全局搜索"]')?.focus();
          }
          focusSearchRef.current = false;
        }}
      >
        <div id="workspace-navigation-panel" ref={panelRef} onClick={(event) => {
          if ((event.target as HTMLElement).closest('a, button[aria-label="提醒中心"]')) setOpen(false);
        }}>
          {children}
        </div>
      </Drawer>
    </>
  );
}

const navIcons: Record<NavIconKey, ReactNode> = {
  home: <HomeOutlined />,
  signals: <LineChartOutlined />,
  dca: <FundProjectionScreenOutlined />,
  market: <AreaChartOutlined />,
  backtests: <ExperimentOutlined />,
  reports: <BarChartOutlined />,
  templates: <AppstoreOutlined />,
  platform: <ToolOutlined />,
};

const SIGNAL_NAV_TIP = (
  <div className="topbar-v2-nav-tip">
    <strong>信号收益口径</strong>
    <span>当前信号段收益统一按复权收盘价统计，适合研究信号有效性。</span>
    <span>如果信号在收盘后确认，实盘通常无法按同一根 K 线收盘价成交，需要另用次日开盘、VWAP 或滑点模型评估可交易收益。</span>
  </div>
);

function hasActiveShellSnapshot(snapshot: DashboardSnapshot | null): boolean {
  if (!snapshot) return true;
  const activeBacktestStatuses = new Set(["queued", "running", "cancel_requested"]);
  const activeIngestionStatuses = new Set(["queued", "running", "cancel_requested"]);
  return Boolean(
    snapshot.jobs?.some((job) => activeBacktestStatuses.has(String(job.status))) ||
      snapshot.ingestion_jobs?.some((job) => activeIngestionStatuses.has(String(job.status))),
  );
}

type PortfolioSnapshot = {
  principal_key: string;
  source: "focus_report" | "default";
  has_data?: boolean;
  focus_report_id: number | null;
  symbol: string;
  currency: string;
  total_capital: number | null;
  final_equity: number | null;
  today_pnl: number | null;
  today_pnl_pct: number | null;
  holding_pnl: number | null;
  holding_pnl_pct: number | null;
  reason?: string;
  display_message?: string;
  generated_at: string;
};

type ConsoleShellFrameProps = {
  children: ReactNode;
  snapshotState: DashboardSnapshotState;
  refreshSnapshot: () => Promise<DashboardSnapshot | null>;
  searchTemplates: StrategyTemplate[];
  onTemplatesLoaded: (items: StrategyTemplate[]) => void;
  notificationOpen: boolean;
  onNotificationOpenChange: (open: boolean) => void;
  portfolioHistory: Array<{
    at: string;
    total_capital: number;
    today_pnl: number | null;
    holding_pnl: number | null;
  }>;
};

function ConsoleShellFrame({
  children,
  snapshotState,
  refreshSnapshot,
  searchTemplates,
  onTemplatesLoaded,
  notificationOpen,
  onNotificationOpenChange,
  portfolioHistory,
}: ConsoleShellFrameProps) {
  const pathname = usePathname();
  const { defaultRoute, evaluateRoute, isModuleEnabled, topbarNavItems } = useRuntimeCapabilities();
  const accessible = evaluateRoute(pathname).status === "allow";
  const cta = isModuleEnabled("backtests") ? { label: "发起实验", href: "/backtests", icon: navIcons.backtests }
    : isModuleEnabled("dca") && !matchesRoute(pathname, "/dca-pools") ? { label: "股票池定投", href: "/dca-pools", icon: navIcons.dca }
    : isModuleEnabled("signals") && !isModuleEnabled("dca") ? { label: "信号筛选", href: "/signals", icon: navIcons.signals }
    : null;
  const isKlinePage = accessible && pathname.startsWith("/market-data/kline");
  const isDcaPoolsPage = accessible && pathname.startsWith("/dca-pools");
  const collapsedNavigation = isKlinePage || isDcaPoolsPage;
  const isKlineWorkspace = collapsedNavigation || (accessible && pathname.startsWith("/signals"));

  const snapshotContextValue = useMemo(
    () => ({
      ...snapshotState,
      refresh: async () => {
        await refreshSnapshot();
      },
    }),
    [refreshSnapshot, snapshotState],
  );

  const snapshot = snapshotState.snapshot;

  // 顶栏资金条派生：当前仅由通知抽屉里的 portfolioHistory 序列消费，资金快照
  // 不再额外缓存为 React state。历史曾走 extractFocusValidationMetrics(snapshot)
  // 派生过 focusMetrics / portfolioStatusTitle / portfolioReady 等局部变量，
  // 焦点报告 validation 链路被弃用。

  const topbar = (
      <header className={collapsedNavigation ? "workspace-navigation-content" : "topbar-v2"} aria-label="主导航与工作区状态">
        <div className="topbar-v2-primary">
          <Link href={defaultRoute} className="studio-brand-v2" aria-label="Strategy Studio 首页">
            <span className="studio-brand-mark-v2">
              <AreaChartOutlined />
            </span>
            <span className="studio-brand-wordmark-v2">Strategy Studio</span>
          </Link>

          <nav className="topbar-v2-nav" aria-label="主导航">
            {topbarNavItems.map((item) => {
              const isActive = item.route_prefixes.some((prefix) => matchesRoute(pathname, prefix));
              const link = (
                <Link
                  key={item.key}
                  href={item.key}
                  className={`topbar-v2-nav-link${isActive ? " is-active" : ""}`}
                >
                  <span className="topbar-v2-nav-icon">{navIcons[item.icon]}</span>
                  <span>{item.label}</span>
                  {item.load_mode === "dependency" && (
                    <Tooltip title="基础依赖模块"><span className="topbar-v2-nav-dep-dot" aria-label="基础依赖模块" /></Tooltip>
                  )}
                </Link>
              );
              if (item.key !== "/signals" || !isActive) return link;
              return (
                <Tooltip
                  key={item.key}
                  title={SIGNAL_NAV_TIP}
                  placement="bottom"
                  mouseEnterDelay={0.1}
                >
                  {link}
                </Tooltip>
              );
            })}
          </nav>
        </div>

        <div className="topbar-v2-workspace">
          <div className="topbar-v2-search-slot">
            <GlobalSearchBox snapshot={snapshot} templates={searchTemplates} onTemplatesLoaded={onTemplatesLoaded} />
          </div>

          <div className="topbar-v2-actions">
            <ModuleScopeBadge />
            <ThemeSwitcher />
            {cta && <Link href={cta.href} aria-label={cta.label} className="topbar-v2-cta">
              {cta.icon}<span>{cta.label}</span>
            </Link>}
            {isModuleEnabled("reports") && <button
              type="button"
              className="topbar-v2-icon-btn"
              aria-label="提醒中心"
              onClick={() => onNotificationOpenChange(true)}
            >
              <BellOutlined />
              <span className="topbar-v2-icon-dot" />
            </button>}
            <span className="topbar-v2-avatar" aria-label="个人中心">Z</span>
          </div>
        </div>
      </header>
  );

  return (
    <div className={`app-shell-v2${isKlinePage ? " is-kline-page" : ""}${isDcaPoolsPage ? " is-dca-pools-page" : ""}${collapsedNavigation ? " has-collapsed-navigation" : ""}`}>
      {collapsedNavigation ? <WorkspaceNavigation key={pathname}>{topbar}</WorkspaceNavigation> : topbar}

      <main className="app-main-v2">
        <div className={`app-content-v2${isKlineWorkspace ? " is-kline-workspace" : ""}`}>
          <DashboardSnapshotProvider value={snapshotContextValue}>
            <div className="content-frame-v2"><RouteCapabilityGuard>{children}</RouteCapabilityGuard></div>
          </DashboardSnapshotProvider>
        </div>
      </main>

      {/* 通知抽屉：当前只展示资金历史（前端累积），不接 SSE/WS。
          累积 16 条，每 8s 推一次；时间倒序展示。 */}
      <Drawer
        title="提醒中心"
        open={isModuleEnabled("reports") && notificationOpen}
        onClose={() => onNotificationOpenChange(false)}
        size="small"
      >
        {portfolioHistory.length === 0 ? (
          <Empty
            image={Empty.PRESENTED_IMAGE_SIMPLE}
            description="暂无新提醒，资金条首次刷新后会出现在这里。"
          />
        ) : (
          <ul className="topbar-notification-list">
            {portfolioHistory.map((entry, index) => {
              const prev = portfolioHistory[index + 1];
              const delta =
                prev && prev.total_capital > 0
                  ? entry.total_capital - prev.total_capital
                  : 0;
              return (
                <li key={entry.at} className="topbar-notification-item">
                  <div className="topbar-notification-time">
                    {new Date(entry.at).toLocaleTimeString("zh-CN", { hour12: false })}
                  </div>
                  <div className="topbar-notification-line">
                    资金 {entry.total_capital.toLocaleString()}
                    {delta !== 0 ? (
                      <span className={delta > 0 ? "value-up" : "value-down"}>
                        {" "}
                        ({delta > 0 ? "+" : ""}
                        {delta.toFixed(2)})
                      </span>
                    ) : null}
                  </div>
                  <div className="topbar-notification-meta">
                    {entry.today_pnl !== null ? `今日 ${entry.today_pnl.toFixed(2)}` : "今日 —"}
                    {" · "}
                    {entry.holding_pnl !== null ? `持仓 ${entry.holding_pnl.toFixed(2)}` : "持仓 —"}
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </Drawer>
    </div>
  );
}

export function ConsoleShell({ children }: ConsoleShellProps) {
  const { isModuleEnabled } = useRuntimeCapabilities();
  const dashboardEnabled = isModuleEnabled("dashboard");
  const reportsEnabled = isModuleEnabled("reports");
  const [searchTemplates, setSearchTemplates] = useState<StrategyTemplate[]>([]);
  const pathname = usePathname();
  const [dashboardShellReady, setDashboardShellReady] = useState(false);
  useEffect(() => {
    if (pathname === "/" || pathname.startsWith("/dashboard")) {
      const resetTimer = window.setTimeout(() => setDashboardShellReady(false), 0);
      const timer = window.setTimeout(() => setDashboardShellReady(true), 1500);
      return () => {
        window.clearTimeout(resetTimer);
        window.clearTimeout(timer);
      };
    }
    const resetTimer = window.setTimeout(() => setDashboardShellReady(false), 0);
    return () => window.clearTimeout(resetTimer);
  }, [pathname]);
  // 顶栏轮询策略：只有真正使用 dashboard snapshot 的路由才启用高频刷新，
  // 其他路由（如行情数据、K 线工作台、平台页）不自动读取顶栏快照，
  // 4s 轮询在这些页面纯属浪费后端 + 重渲染开销。
  const snapshotPollInterval = useMemo(() => {
    if (dashboardEnabled && (pathname === "/" || pathname.startsWith("/dashboard"))) {
      // 首页 / dashboard 正文已改走更轻的 workbench 聚合；顶栏 dashboard 快照
      // 只在首屏稳定后补拉，避免与正文并发争抢首开预算。
      return dashboardShellReady ? 4000 : 0;
    }
    if (
      pathname.startsWith("/backtests") ||
      pathname.startsWith("/experiments") ||
      pathname.startsWith("/reports") ||
      pathname.startsWith("/signals")
    ) {
      // 这些页面已有自己的聚合接口；顶栏不再首屏自动拉 dashboard snapshot。
      return 0;
    }
    // 其余页面不自动读取顶栏快照。
    return 0;
  }, [dashboardEnabled, dashboardShellReady, pathname]);
  const shellSnapshot = useApiResource<DashboardSnapshot>(
    "dashboard:snapshot:topbar",
    "/api/dashboard/snapshot?job_limit=12&report_limit=12",
    {
      enabled: snapshotPollInterval > 0,
      staleTimeMs: 10_000,
    },
  );
  useActivityRefresh({ enabled: snapshotPollInterval > 0, active: hasActiveShellSnapshot(shellSnapshot.data), intervalMs: snapshotPollInterval,
    resources: () => [{ key: "topbar", refresh: shellSnapshot.refresh, refreshOnStop: false }],
  });
  // 资金历史：累积最近 16 次快照，供通知抽屉"资金变化时间序列"使用。
  // 数据全为前端 state，不依赖后端持久化；切页不重置。
  // 历史不再额外缓存 portfolioSnapshot 实体，useEffect 直接用 result.data
  // 写入 history，避免每 8s setState 触发一次无消费方的 re-render。
  const [portfolioHistory, setPortfolioHistory] = useState<
    Array<{ at: string; total_capital: number; today_pnl: number | null; holding_pnl: number | null }>
  >([]);
  const [notificationOpen, setNotificationOpen] = useState(false);
  const [messageApi, messageContextHolder] = message.useMessage();
  // 缓存最新 focus_report_id 与资金历史 ref，避免 4s snapshot 刷新时
  // 8s 资金条 setInterval 被重置；同时让 tick 能读到最新焦点报告 id。
  const latestFocusReportIdRef = useRef<number | null>(null);
  const portfolioWarningShownRef = useRef(false);
  useEffect(() => {
    if (!dashboardShellReady && (pathname === "/" || pathname.startsWith("/dashboard"))) {
      latestFocusReportIdRef.current = null;
    }
  }, [dashboardShellReady, pathname]);
  useEffect(() => {
    latestFocusReportIdRef.current = shellSnapshot.data?.reports?.[0]?.id ?? null;
  }, [shellSnapshot.data]);
  useEffect(() => {
    if (!reportsEnabled) return;
    let cancelled = false;
    const tick = async () => {
      if (document.visibilityState !== "visible") return;
      const shouldFetchPortfolio =
        pathname === "/" ||
        pathname.startsWith("/dashboard") ||
        notificationOpen;
      if (!shouldFetchPortfolio) return;
      const focusId = latestFocusReportIdRef.current;
      const result = await apiFetchSafe<PortfolioSnapshot>(
        "/api/principal/portfolio/snapshot",
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ focus_report_id: focusId }),
        },
      );
      if (cancelled) return;
      if (result.ok) {
        // 恢复成功时重置警告标记，下次失败会再次提示
        if (portfolioWarningShownRef.current) {
          portfolioWarningShownRef.current = false;
        }
        if (result.data.has_data !== false && result.data.total_capital !== null) {
          setPortfolioHistory((current) => {
            const next = [
              {
                at: new Date().toISOString(),
                total_capital: result.data.total_capital ?? 0,
                today_pnl: result.data.today_pnl,
                holding_pnl: result.data.holding_pnl,
              },
              ...current,
            ];
            return next.slice(0, 16);
          });
        }
      } else {
        // 失败时保留旧 snapshot，避免 UI 闪烁；仅首次失败提示，避免 8 秒轮询刷屏。
        if (!portfolioWarningShownRef.current) {
          portfolioWarningShownRef.current = true;
          messageApi.warning(`资金快照刷新失败：${result.error.message}`);
        }
      }
    };
    const firstTick = window.setTimeout(tick, 2000);
    const interval = window.setInterval(tick, 8000);
    const handleVisibilityChange = () => {
      if (document.visibilityState === "visible") void tick();
    };
    document.addEventListener("visibilitychange", handleVisibilityChange);
    return () => {
      cancelled = true;
      window.clearTimeout(firstTick);
      window.clearInterval(interval);
      document.removeEventListener("visibilitychange", handleVisibilityChange);
    };
  }, [messageApi, notificationOpen, pathname, reportsEnabled]);
  const snapshotState: DashboardSnapshotState = useMemo(
    () => ({
      snapshot: shellSnapshot.data,
      ready: shellSnapshot.ready,
      error: shellSnapshot.error,
    }),
    [shellSnapshot.data, shellSnapshot.error, shellSnapshot.ready],
  );

  const handleSearchTemplatesLoaded = useCallback((items: StrategyTemplate[]) => {
    setSearchTemplates(items);
  }, []);

  return (
    <>
      {messageContextHolder}
      <ConsoleShellFrame
        snapshotState={snapshotState}
        refreshSnapshot={shellSnapshot.refresh}
        searchTemplates={searchTemplates}
        onTemplatesLoaded={handleSearchTemplatesLoaded}
        notificationOpen={notificationOpen}
        onNotificationOpenChange={setNotificationOpen}
        portfolioHistory={portfolioHistory}
      >
        {children}
      </ConsoleShellFrame>
    </>
  );
}
