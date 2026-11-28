"use client";

import { Popover } from "antd";
import type { KeyboardEvent, MouseEvent, ReactNode } from "react";
import type { SignalSegmentSymbolSummary } from "@/lib/api-types/signals";
import { formatFractionAsPercent } from "@/lib/format-utils";
import { formatCurrencyAmount, formatDate, formatDays, formatProfitFactor } from "./utils";

type SymbolSummaryMetricKind = "win_rate" | "expectancy" | "profit_factor" | "asset_delta" | "best_return" | "worst_return";

const METRIC_LABELS: Record<SymbolSummaryMetricKind, string> = {
  win_rate: "合约胜率",
  expectancy: "合约期望",
  profit_factor: "合约盈亏比",
  asset_delta: "合约金额变动",
  best_return: "历史最大收益",
  worst_return: "历史最小收益",
};

function formatSignedReturnFormula(value: number | null | undefined): string {
  return formatFractionAsPercent(value, { signed: "always" });
}

function SymbolSummaryPopoverContent({
  summary,
  kind,
}: {
  summary: SignalSegmentSymbolSummary;
  kind: SymbolSummaryMetricKind;
}) {
  const rangeText = `${formatDate(summary.first_segment_start_time)} ~ ${formatDate(summary.latest_segment_start_time)}`;
  const extremum = kind === "best_return" ? summary.best_segment : kind === "worst_return" ? summary.worst_segment : null;

  if (kind === "win_rate") {
    return (
      <div className="signal-metric-popover" role="note" aria-label="合约胜率计算明细">
        <header>
          <strong>{METRIC_LABELS[kind]}计算</strong>
          <span>{summary.symbol} · 当前筛选汇总</span>
        </header>
        <dl>
          <div><dt>统计区间</dt><dd>{rangeText}</dd></div>
          <div><dt>可评估段数</dt><dd>{summary.evaluable_count ?? 0} 段</dd></div>
          <div><dt>盈利段数</dt><dd>{summary.win_count} 段</dd></div>
          <div><dt>当前筛选段数</dt><dd>{summary.segment_count} 段</dd></div>
        </dl>
        <div className="signal-metric-formula">
          <span>盈利段数 ÷ 可评估段数（基于当前筛选条件）</span>
          <code>{`${summary.win_count} ÷ ${summary.evaluable_count ?? 0} = ${summary.win_rate_pct == null ? "—" : `${summary.win_rate_pct.toFixed(2)}%`}`}</code>
        </div>
      </div>
    );
  }

  if (kind === "expectancy") {
    return (
      <div className="signal-metric-popover" role="note" aria-label="合约期望计算明细">
        <header>
          <strong>{METRIC_LABELS[kind]}计算</strong>
          <span>{summary.symbol} · 全历史信号汇总</span>
        </header>
        <dl>
          <div><dt>统计区间</dt><dd>{rangeText}</dd></div>
          <div><dt>正收益累计</dt><dd>{formatFractionAsPercent(summary.sum_positive_return, { signed: "always" })}</dd></div>
          <div><dt>负收益累计</dt><dd>{formatFractionAsPercent(summary.sum_negative_return, { signed: "always" })}</dd></div>
          <div><dt>可评估段数</dt><dd>{summary.evaluable_count ?? 0} 段 · 均持仓 {formatDays(summary.avg_holding_days)}</dd></div>
        </dl>
        <div className="signal-metric-formula">
          <span>(总正收益 + 总负收益) ÷ 可评估段数</span>
          <code>{`(${formatSignedReturnFormula(summary.sum_positive_return)} + ${formatSignedReturnFormula(summary.sum_negative_return)}) ÷ ${summary.evaluable_count ?? 0} = ${formatFractionAsPercent(summary.expectancy, { signed: "always" })}`}</code>
        </div>
      </div>
    );
  }

  if (kind === "best_return" || kind === "worst_return") {
    return (
      <div className="signal-metric-popover" role="note" aria-label={`${METRIC_LABELS[kind]}信号详情`}>
        <header>
          <strong>{METRIC_LABELS[kind]}信号</strong>
          <span>{summary.symbol} · 全历史信号汇总</span>
        </header>
        {extremum ? (
          <>
            <dl>
              <div><dt>信号名称</dt><dd>{extremum.signal_label || "—"}</dd></div>
              <div><dt>方向 / 状态</dt><dd>{extremum.direction_label || "—"} / {extremum.status_label || "—"}</dd></div>
              <div><dt>闭环区间</dt><dd>{formatDate(extremum.start_time)} ~ {formatDate(extremum.end_time)}</dd></div>
              <div><dt>持仓天数</dt><dd>{formatDays(extremum.holding_days)}</dd></div>
              <div><dt>区间收益</dt><dd>{formatFractionAsPercent(extremum.direction_return, { signed: "always" })}</dd></div>
              <div><dt>最大浮盈</dt><dd>{formatFractionAsPercent(extremum.max_gain, { signed: "always" })}</dd></div>
              <div><dt>最大回撤</dt><dd>{formatFractionAsPercent(extremum.max_drawdown, { signed: "always" })}</dd></div>
              <div><dt>触发事件</dt><dd>{extremum.entry_event_type || "—"}</dd></div>
            </dl>
            <div className="signal-metric-formula">
              <span>对应段</span>
              <code>{`${extremum.signal_label || "—"} · ${formatDate(extremum.start_time)} ~ ${formatDate(extremum.end_time)}`}</code>
            </div>
          </>
        ) : (
          <div className="signal-profile-popover is-empty">暂无可评估历史信号。</div>
        )}
      </div>
    );
  }

  if (kind === "asset_delta") {
    return (
      <div className="signal-metric-popover" role="note" aria-label="合约金额变动计算明细">
        <header>
          <strong>{METRIC_LABELS[kind]}计算</strong>
          <span>{summary.symbol} · 当前筛选汇总</span>
        </header>
        <dl>
          <div><dt>统计区间</dt><dd>{rangeText}</dd></div>
          <div><dt>计算规则</dt><dd>仅统计做多信号段，每段固定 10,000 本币研究本金</dd></div>
          <div>
            <dt>{summary.asset_delta_currency || "金额"}</dt>
            <dd>{formatCurrencyAmount(summary.asset_delta_amount, summary.asset_delta_currency || "", true)}</dd>
          </div>
        </dl>
        <div className="signal-metric-formula">
          <span>Σ((当前/卖出复权价 ÷ 买入复权价 − 1) × 10,000 本币研究本金)，使用该合约交易币种</span>
        </div>
      </div>
    );
  }

  return (
    <div className="signal-metric-popover" role="note" aria-label="合约盈亏比计算明细">
      <header>
        <strong>{METRIC_LABELS[kind]}计算</strong>
        <span>{summary.symbol} · 全历史信号汇总</span>
      </header>
      <dl>
        <div><dt>统计区间</dt><dd>{rangeText}</dd></div>
        <div><dt>正收益累计</dt><dd>{formatFractionAsPercent(summary.sum_positive_return, { signed: "always" })}</dd></div>
        <div><dt>负收益累计</dt><dd>{formatFractionAsPercent(summary.sum_negative_return, { signed: "always" })}</dd></div>
        <div><dt>平均盈利段</dt><dd>{formatFractionAsPercent(summary.avg_win_return, { signed: "always" })}</dd></div>
        <div><dt>平均亏损段</dt><dd>{formatFractionAsPercent(summary.avg_loss_return, { signed: "always" })}</dd></div>
      </dl>
      <div className="signal-metric-formula">
        <span>平均盈利段收益 ÷ |平均亏损段收益|</span>
        <code>
          {summary.profit_factor == null
            ? `${formatFractionAsPercent(summary.avg_win_return, { signed: "always" })} ÷ ${summary.avg_loss_return == null ? "—" : formatFractionAsPercent(Math.abs(summary.avg_loss_return), { signed: "always" })} = —`
            : `${formatFractionAsPercent(summary.avg_win_return, { signed: "always" })} ÷ ${formatFractionAsPercent(Math.abs(summary.avg_loss_return ?? 0), { signed: "always" })} = ${formatProfitFactor(summary.profit_factor)}`}
        </code>
      </div>
    </div>
  );
}

export function SymbolSummaryPopover({
  summary,
  kind,
  children,
  className,
}: {
  summary: SignalSegmentSymbolSummary | null | undefined;
  kind: SymbolSummaryMetricKind;
  children: ReactNode;
  className?: string;
}) {
  if (!summary) {
    return <span className={className}>{children}</span>;
  }

  const label = METRIC_LABELS[kind];
  const stopRowNavigation = (event: MouseEvent<HTMLSpanElement>) => {
    event.preventDefault();
    event.stopPropagation();
  };
  const stopKeyboardNavigation = (event: KeyboardEvent<HTMLSpanElement>) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      event.stopPropagation();
    }
  };

  return (
    <Popover
      content={<SymbolSummaryPopoverContent summary={summary} kind={kind} />}
      placement="top"
      mouseEnterDelay={0.2}
      trigger={["hover", "focus"]}
    >
      <span
        className={`signal-metric-trigger${className ? ` ${className}` : ""}`}
        tabIndex={0}
        aria-label={`查看${label}计算过程`}
        onClick={stopRowNavigation}
        onKeyDown={stopKeyboardNavigation}
      >
        {children}
      </span>
    </Popover>
  );
}
