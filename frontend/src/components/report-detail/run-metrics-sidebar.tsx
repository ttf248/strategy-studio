"use client";

/**
 * 子任务 5：K 线区右侧"收益率侧栏"。8 张 mini-card，按 A 股惯例
 * 涨红跌绿（在 ``cli-report-batch-summary`` / 池级 HTML 报告里
 * 复用同一套 .win-up / .win-down 样式）。
 *
 * 数据来源：优先消费 CLI 报告新增的 6 个 run 级"持仓期峰值"字段；
 * 单次回测场景下 ``window`` 字段为 null，回退到 ``trades`` 自身的
 * 累计极值。
 */

import { formatPercent } from "@/lib/format-utils";
import { memo } from "react";
import type { CliReportWindow } from "@/lib/api-types/research";
import type { BacktestTradeMarker } from "@/hooks/use-trade-markers";

type RunMetricsSidebarProps = {
  window: CliReportWindow | null;
  trades: BacktestTradeMarker[];
  peakReturnPctInWindow?: number | null;
  troughReturnPctInWindow?: number | null;
  peakBarTimeInWindow?: string | null;
  troughBarTimeInWindow?: string | null;
  peakEquityInWindow?: number | null;
  troughEquityInWindow?: number | null;
  stableSignalCount: number;
};

const NUMBER_FORMAT = new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 0 });

function formatNumber(value: number | null | undefined): string {
  if (value == null || Number.isNaN(value)) return "—";
  return NUMBER_FORMAT.format(value);
}

function tradeTone(value: number | null | undefined): "win-up" | "win-down" | "" {
  if (value == null || Number.isNaN(value) || value === 0) return "";
  return value > 0 ? "win-up" : "win-down";
}

function timeOnly(value: string | null | undefined): string {
  if (!value) return "—";
  return value.slice(0, 10);
}

export function RunMetricsSidebarImpl({
  window: windowInfo,
  trades,
  peakReturnPctInWindow,
  troughReturnPctInWindow,
  peakBarTimeInWindow,
  troughBarTimeInWindow,
  peakEquityInWindow,
  troughEquityInWindow,
  stableSignalCount,
}: RunMetricsSidebarProps) {
  return (
    <aside className="run-metrics-sidebar" data-testid="run-metrics-sidebar">
      <h4 className="run-metrics-title">窗口收益与资产</h4>
      <div className="run-metrics-grid">
        <Card
          label="窗口标签"
          value={windowInfo ? windowInfo.window_label : "—"}
          tone=""
        />
        <Card
          label="期末策略收益"
          value={formatPercent(windowInfo?.net_return_pct)}
          tone={tradeTone(windowInfo?.net_return_pct)}
        />
        <Card
          label="期末买入持有"
          value={formatPercent(windowInfo?.buy_hold_return_pct)}
          tone={tradeTone(windowInfo?.buy_hold_return_pct)}
        />
        <Card
          label="期末超额收益"
          value={formatPercent(windowInfo?.excess_return_pct)}
          tone={tradeTone(windowInfo?.excess_return_pct)}
        />
        <Card
          label="期末年化"
          value={formatPercent(windowInfo?.annual_return_pct)}
          tone={tradeTone(windowInfo?.annual_return_pct)}
        />
        <Card
          label="期末胜率"
          value={formatPercent(windowInfo?.win_rate_pct)}
          tone=""
        />
        <Card
          label="窗口期最高浮盈"
          value={formatPercent(peakReturnPctInWindow)}
          tone="win-up"
        />
        <Card
          label="最高浮盈时点"
          value={timeOnly(peakBarTimeInWindow)}
          tone=""
        />
        <Card
          label="窗口期最深浮亏"
          value={formatPercent(troughReturnPctInWindow)}
          tone="win-down"
        />
        <Card
          label="最深浮亏时点"
          value={timeOnly(troughBarTimeInWindow)}
          tone=""
        />
        <Card
          label="窗口期最高权益"
          value={formatNumber(peakEquityInWindow)}
          tone=""
        />
        <Card
          label="窗口期最低权益"
          value={formatNumber(troughEquityInWindow)}
          tone=""
        />
        <Card
          label="本窗口成交笔数"
          value={String(trades.length || windowInfo?.trade_count || 0)}
          tone=""
        />
        <Card
          label="K 线 marker 数"
          value={String(stableSignalCount)}
          tone=""
        />
      </div>
    </aside>
  );
}

type CardProps = {
  label: string;
  value: string;
  tone: "win-up" | "win-down" | "";
};

function Card({ label, value, tone }: CardProps) {
  return (
    <div className={`run-metrics-card${tone ? ` tone-${tone}` : ""}`}>
      <span className="run-metrics-label">{label}</span>
      <strong className="run-metrics-value">{value}</strong>
    </div>
  );
}

// React.memo：父容器 kline-with-trades 在 8 张 mini-card 数据变化时
// 会 re-render 本组件；其它 state 变化 (zoom / pan / 切换周期) 时
// 不该重算这里的 formatPercent / 数字格式化 / 8 张 card 构建。
// 9 个 props 都是稳定引用。
export const RunMetricsSidebar = memo(RunMetricsSidebarImpl);
