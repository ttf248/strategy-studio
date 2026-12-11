"use client";

import { ArrowRightOutlined } from "@ant-design/icons";
import { Button, Empty, Select, Skeleton } from "antd";
import { IntentLink } from "@/components/intent-link";
import { useEffect, useMemo, useState } from "react";
import { useApiResource } from "@/lib/api-resource";
import { marketCodeLabel } from "@/lib/platform-meta";
import { formatPercent } from "@/lib/format-utils";
import type { RecentSignalEvent } from "@/lib/api-types/signals";

type RecentSignalResponse = {
  days: number;
  count: number;
  event_count?: number;
  items: RecentSignalEvent[];
  summary?: {
    buy_count: number;
    buy_win_count: number;
    buy_win_rate_pct: number | null;
    sell_count: number;
    sell_win_count: number;
    sell_win_rate_pct: number | null;
    contract_count?: number;
    event_count?: number;
    trade_count?: number;
    win_count?: number;
    win_rate_pct?: number | null;
  };
  sort_by?: "direction_return_pct" | "signal_date" | string;
  sort_order?: "asc" | "desc" | string;
  signal_options: { key: string; label: string }[];
  market_options: { key: string; label: string }[];
};

const DEFAULT_SIGNAL_KEY = "ema_cross_20_100";
const DEFAULT_RECENT_SIGNAL_DAYS = 20;
const DEFAULT_RECENT_SIGNAL_SORT = "direction_return_pct:desc";
const SUPPORTED_MARKET_CODES = ["US", "HK", "CN", "JP"] as const;
const STABLE_MARKET_OPTIONS = SUPPORTED_MARKET_CODES.map((key) => ({
  key,
  label: marketCodeLabel(key),
}));
const RECENT_SIGNAL_DAY_OPTIONS = [
  { value: 20, label: "20天" },
  { value: 60, label: "60天" },
  { value: 120, label: "120天" },
];
const RECENT_SIGNAL_SORT_OPTIONS = [
  { value: DEFAULT_RECENT_SIGNAL_SORT, label: "聚合收益优先" },
  { value: "signal_date:desc", label: "最新在前" },
  { value: "signal_date:asc", label: "最早在前" },
];

function buildSignalKlineHref(item: RecentSignalEvent): string {
  const params = new URLSearchParams({
    symbol: item.symbol,
    interval: "1d",
    signal_key: item.signal_key,
    event_date: item.signal_date,
  });
  return `/market-data/kline?${params.toString()}`;
}

function normalizeMarketCode(value: string): string {
  const normalized = value.trim().toUpperCase();
  if (["SH", "SZ", "BJ"].includes(normalized)) return "CN";
  if (normalized === "T") return "JP";
  return normalized;
}

function buildMarketFilterOptions(payload: RecentSignalResponse | null | undefined) {
  const byMarket = new Map<string, { key: string; label: string }>();
  for (const option of STABLE_MARKET_OPTIONS) {
    byMarket.set(option.key, option);
  }
  for (const option of payload?.market_options ?? []) {
    const key = normalizeMarketCode(String(option.key || ""));
    if (!key) continue;
    byMarket.set(key, { key, label: option.label || marketCodeLabel(key) });
  }
  for (const item of payload?.items ?? []) {
    const key = normalizeMarketCode(String(item.market || ""));
    if (!key) continue;
    byMarket.set(key, { key, label: item.market_label || marketCodeLabel(key) });
  }
  return [{ key: "", label: "全部市场" }, ...Array.from(byMarket.values())];
}

function parseRecentSignalSort(value: string): { sortBy: string; sortOrder: string } {
  const [sortBy, sortOrder] = value.split(":");
  return {
    sortBy: sortBy || "direction_return_pct",
    sortOrder: sortOrder === "asc" ? "asc" : "desc",
  };
}

function formatWinRate(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return `${value.toFixed(1)}%`;
}

export function RecentSignalPreviewPanel({
  maxRows,
  viewAllHref,
  compactFilters = false,
  deferLoading = true,
}: {
  // 不传或 <=0：保持原"渲染全部"行为；
  // >0：只渲染前 N 行，并配合 viewAllHref 显示"查看全部"按钮。
  maxRows?: number;
  viewAllHref?: string;
  // 仪表盘上嵌入时，隐藏信号/市场/排序 3 个 filter，仅留"范围"。
  // 信号页用全量筛选；切两个上下文互不打扰。
  compactFilters?: boolean;
  deferLoading?: boolean;
} = {}) {
  const [deferredEnabled, setDeferredEnabled] = useState(false);
  const [selectedSignalKey, setSelectedSignalKey] = useState<string>(DEFAULT_SIGNAL_KEY);
  const [selectedMarket, setSelectedMarket] = useState<string>("");
  const [recentSignalDays, setRecentSignalDays] = useState<number>(DEFAULT_RECENT_SIGNAL_DAYS);
  const [recentSignalSort, setRecentSignalSort] = useState<string>(DEFAULT_RECENT_SIGNAL_SORT);
  const recentSignalsPath = useMemo(() => {
    const { sortBy, sortOrder } = parseRecentSignalSort(recentSignalSort);
    const params = new URLSearchParams({
      days: String(recentSignalDays),
      sort_by: sortBy,
      sort_order: sortOrder,
    });
    if (selectedSignalKey) {
      params.set("signal_key", selectedSignalKey);
    }
    if (selectedMarket) {
      params.set("market", selectedMarket);
    }
    return `/api/signals/recent-buys?${params.toString()}`;
  }, [recentSignalDays, recentSignalSort, selectedMarket, selectedSignalKey]);
  const recentSignals = useApiResource<RecentSignalResponse>(
    `recent-signals-${selectedSignalKey || "all"}-${selectedMarket || "all"}-${recentSignalDays}-${recentSignalSort}`,
    recentSignalsPath,
    { enabled: !deferLoading || deferredEnabled, staleTimeMs: 60_000 },
  );
  useEffect(() => {
    if (!deferLoading) return;
    const timer = window.setTimeout(() => setDeferredEnabled(true), 1200);
    return () => window.clearTimeout(timer);
  }, [deferLoading]);
  // 把"派生 {key,label} 中间数组 + 转 {value,label} 终态"两步合并为 1 个 useMemo。
  // 原写法 4 个 useMemo：signalOptions / marketFilterOptions / signalSelectOptions / marketSelectOptions
  // 各跑 1 遍 .some() 或 .map() + 4 次 React 调度对比；现在 2 个 useMemo 一次产终态。
  const signalSelectOptions = useMemo(() => {
    const options = recentSignals.data?.signal_options ?? [];
    const hasDefault = options.some((item) => item.key === DEFAULT_SIGNAL_KEY);
    const mapped = options.map((item) => ({ value: item.key, label: item.label }));
    return hasDefault
      ? mapped
      : [{ value: DEFAULT_SIGNAL_KEY, label: "EMA20/EMA100 金叉死叉" }, ...mapped];
  }, [recentSignals.data?.signal_options]);
  const marketSelectOptions = useMemo(
    () => buildMarketFilterOptions(recentSignals.data).map((item) => ({ value: item.key, label: item.label })),
    [recentSignals.data],
  );
  const signalSummary = recentSignals.data?.summary;
  const signalEventCount = recentSignals.data?.event_count ?? signalSummary?.event_count ?? 0;
  const signalTradeCount = signalSummary?.trade_count ?? 0;
  const sortLabel = RECENT_SIGNAL_SORT_OPTIONS.find((item) => item.value === recentSignalSort)?.label ?? "聚合收益优先";

  // 切片：仅在仪表盘嵌入时限制最大行数，避免单卡渲染 300+ 行把核心态势推到折叠以下。
  const visibleItems = useMemo(() => {
    if (!maxRows || maxRows <= 0) return recentSignals.data?.items ?? [];
    return (recentSignals.data?.items ?? []).slice(0, maxRows);
  }, [maxRows, recentSignals.data?.items]);
  const hasHiddenItems =
    typeof maxRows === "number" && maxRows > 0 && (recentSignals.data?.items.length ?? 0) > maxRows;

  return (
    <div className="daily-signal-table-wrap">
      <div className="daily-signal-title">
        <div className="daily-signal-title-row">
          <strong>最近 {recentSignalDays} 个自然日信号</strong>
          {viewAllHref ? (
            <IntentLink href={viewAllHref} className="daily-signal-view-all" aria-label="查看全部信号">
              <Button type="link" size="small" icon={<ArrowRightOutlined />} iconPlacement="end">
                查看全部
              </Button>
            </IntentLink>
          ) : null}
        </div>
        <span>{recentSignals.data?.count ?? 0} 个合约，合计 {signalEventCount} 个信号事件，按窗口内轻量回测收益评估 · {sortLabel}</span>
        <div className="daily-signal-summary" aria-label="信号方向胜率摘要">
          <span><strong>{recentSignals.data?.count ?? 0}</strong><small>合约数</small></span>
          <span><strong>{signalEventCount}</strong><small>信号事件</small></span>
          <span><strong>{signalTradeCount}</strong><small>模拟交易</small></span>
          <span><strong>{formatWinRate(signalSummary?.win_rate_pct)}</strong><small>正收益合约 {signalSummary?.win_count ?? 0}/{signalSummary?.contract_count ?? 0}</small></span>
        </div>
      </div>
      <div className={`daily-signal-filters${compactFilters ? " is-compact-mode" : ""}`}>
        <label className="daily-signal-filter is-compact">
          <span>范围</span>
          <Select
            aria-label="选择最近信号时间范围"
            value={recentSignalDays}
            options={RECENT_SIGNAL_DAY_OPTIONS}
            onChange={(value) => setRecentSignalDays(value)}
            size="middle"
            popupMatchSelectWidth={false}
          />
        </label>
        {compactFilters ? null : (
          <>
            <label className="daily-signal-filter">
              <span>信号筛选</span>
              <Select
                aria-label="按信号筛选最近事件"
                value={selectedSignalKey}
                options={signalSelectOptions}
                onChange={(value) => {
                  setSelectedSignalKey(value);
                  setSelectedMarket("");
                }}
                size="middle"
                popupMatchSelectWidth={false}
              />
            </label>
            <label className="daily-signal-filter">
              <span>市场筛选</span>
              <Select
                aria-label="按市场筛选最近事件"
                value={selectedMarket}
                options={marketSelectOptions}
                onChange={(value) => setSelectedMarket(value)}
                size="middle"
                popupMatchSelectWidth={false}
              />
            </label>
            <label className="daily-signal-filter is-sort">
              <span>排序</span>
              <Select
                aria-label="选择最近信号排序方式"
                value={recentSignalSort}
                options={RECENT_SIGNAL_SORT_OPTIONS}
                onChange={(value) => setRecentSignalSort(value)}
                size="middle"
                popupMatchSelectWidth={false}
              />
            </label>
          </>
        )}
      </div>
      {recentSignals.loading ? <Skeleton active paragraph={{ rows: 4 }} /> : visibleItems.length ? (
        <div className="daily-signal-table" role="table" aria-label="最近信号合约级回测收益">
          <div className="daily-signal-row is-header" role="row"><span>合约</span><span>信号 / 最新方向</span><span>信号区间</span><span>最新信号价</span><span>最新价</span><span>聚合收益</span><span>报告</span></div>
          {visibleItems.map((item) => (
            <IntentLink
              href={buildSignalKlineHref(item)}
              className="daily-signal-row is-link-row"
              key={item.event_id}
              aria-label={`查看 ${item.symbol} ${item.signal_label} 的 K 线`}
            >
              <span><strong>{item.symbol}</strong><small>{item.name} · {item.market_label}</small></span>
              <span>
                <strong>{item.signal_label}</strong>
                <small>{item.direction_label} · {item.event_type} · {item.event_count ?? 1} 信号 / {item.trade_count ?? 0} 交易</small>
              </span>
              <span>{item.first_signal_date && item.first_signal_date !== item.last_signal_date ? `${item.first_signal_date} ~ ${item.last_signal_date}` : item.signal_date}</span>
              <span>{item.event_price?.toFixed(2) ?? "—"}</span>
              <span>{item.latest_close?.toFixed(2) ?? "—"}<small>{item.latest_date}</small></span>
              <span className={(item.direction_return_pct ?? item.return_pct ?? 0) >= 0 ? "value-up" : "value-down"}>{formatPercent(item.direction_return_pct ?? item.return_pct, { signed: "always" })}</span>
              <span>{item.report_id ? `已关联 #${item.report_id}` : "未关联"}</span>
            </IntentLink>
          ))}
        </div>
      ) : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={`最近 ${recentSignalDays} 天没有符合筛选条件的合约信号`} />}
      {hasHiddenItems && viewAllHref ? (
        <div className="daily-signal-footer">
          <span>仅展示前 {maxRows} 条；剩余 {(recentSignals.data?.items.length ?? 0) - maxRows} 条进入信号页查看</span>
          <IntentLink href={viewAllHref} aria-label="查看更多信号">
            <Button type="link" size="small" icon={<ArrowRightOutlined />} iconPlacement="end">
              查看更多
            </Button>
          </IntentLink>
        </div>
      ) : null}
    </div>
  );
}
