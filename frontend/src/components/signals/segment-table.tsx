"use client";

import { Button, Pagination, Skeleton, Tooltip } from "antd";
import { IntentLink } from "@/components/intent-link";
import React, { Fragment } from "react";
import type { ReactNode } from "react";
import type { RecentSignalSegment, SignalSegmentSymbolSummary } from "@/lib/api-types/signals";
import { InlineErrorBanner } from "@/components/platform-ui";
import {
  buildSegmentKlineHref,
  formatCurrencyAmount,
  formatDate,
  formatDays,
  pickValueToneClass,
} from "./utils";
import { formatFractionAsPercent } from "@/lib/format-utils";
import { MetricCalculationPopover } from "./metric-calculation-popover";
import { SEGMENT_BENCHMARK_LABEL } from "./benchmark-period";
import { BenchmarkReturnPopover } from "./benchmark-return-popover";
import { SymbolSummaryPopover } from "./symbol-summary-popover";

type SignalSegmentTableProps = {
  items: RecentSignalSegment[];
  symbolSummaries?: Record<string, SignalSegmentSymbolSummary> | null;
  loading: boolean;
  error: string | null;
  useDateWindow: boolean;
  useYearWindow: boolean;
  startDate: string | null;
  endDate: string | null;
  startYear: number | null;
  endYear: number | null;
  days: number;
  onRefresh: () => Promise<void>;
  page: number;
  pageSize: number;
  total: number;
  sort: string;
  onPageChange: (page: number) => void;
  onSortChange: (sort: string) => void;
};

type SignalTableSortKey =
  | "direction_return"
  | "max_gain"
  | "max_drawdown"
  | "benchmark_return"
  | "best_return"
  | "worst_return"
  | "win_rate"
  | "expectancy"
  | "profit_factor"
  | "asset_delta";

type SignalTableSortDirection = "asc" | "desc";

type SignalTableSortState = {
  key: SignalTableSortKey;
  direction: SignalTableSortDirection;
};

function buildDurationCaption(holdingDays: number | null | undefined): string {
  if (holdingDays == null) return "—";
  return `持仓期 ${holdingDays} 天`;
}

// 历史最大/最小收益 caption：信号开始时间 + 持续天数
// 数据源：SymbolSummary.best_segment / worst_segment（SignalSegmentSymbolExtremumDetail）
// 格式：`yyyy/mm/dd · N 天`；回退：无 segment 时显示 "—"
function buildExtremumCaption(extremum: {
  start_time: string | null;
  end_time: string | null;
  holding_days: number | null;
} | null | undefined): string {
  if (!extremum || extremum.start_time == null) return "—";
  const startText = extremum.start_time.slice(0, 10).replaceAll("-", "/");
  const daysText = extremum.holding_days == null ? "" : ` · ${extremum.holding_days} 天`;
  return `${startText}${daysText}`;
}

export const SignalSegmentTable = React.memo(function SignalSegmentTable({
  items,
  symbolSummaries,
  loading,
  error,
  useDateWindow,
  useYearWindow,
  startDate,
  endDate,
  startYear,
  endYear,
  days,
  onRefresh,
  page, pageSize, total, sort, onPageChange, onSortChange,
}: SignalSegmentTableProps) {
  const shouldPaginate = total > pageSize;
  const [sortKey, sortDirection] = sort.split(":") as [SignalTableSortKey, SignalTableSortDirection];
  const sortState: SignalTableSortState = { key: sortKey, direction: sortDirection };

  function toggleSort(key: SignalTableSortKey) {
    if (sortState.key !== key) onSortChange(`${key}:asc`);
    else if (sortState.direction === "asc") onSortChange(`${key}:desc`);
    else onSortChange("direction_return:desc");
  }

  if (error) {
    return (
      <div className="signal-table-wrap signal-table-error">
        <InlineErrorBanner
          message={`信号闭环加载失败：${error}`}
          onRetry={() => void onRefresh()}
        />
      </div>
    );
  }

  if (loading) {
    return (
      <div className="signal-table-wrap signal-table-loading">
        <Skeleton active paragraph={{ rows: 5 }} />
      </div>
    );
  }

  if (items.length === 0) {
    return (
      <div className="signal-table-wrap signal-table-empty">
        <div className="empty-state">
          <div className="empty-state-icon">📉</div>
          <strong>当前筛选条件下没有闭环信号</strong>
          <span>
            {useDateWindow
              ? `所选日期 ${startDate ?? "—"} ~ ${endDate ?? "—"} 没有符合筛选条件的闭环信号`
              : useYearWindow
                ? `所选年份 ${startYear ?? "—"}~${endYear ?? "—"} 没有符合筛选条件的闭环信号`
                : `最近 ${days} 天没有符合筛选条件的闭环信号`}
          </span>
          <div className="empty-state-actions">
            <Button size="small" onClick={() => void onRefresh()}>
              重新查询
            </Button>
          </div>
        </div>
      </div>
    );
  }

  // 表头列定义：每列用 sections 结构描述 tip，渲染为分段 popover
  // 解读标准参考各 MetricCalculationPopover / SymbolSummaryPopover 的实际口径
  type TipSection = { heading?: string; body?: string; bullets?: string[] };
  const headerColumns: Array<{ label: string; sections: TipSection[]; sortKey?: SignalTableSortKey }> = [
    {
      label: "合约",
      sections: [
        { body: "合约代码（symbol）。点击行内任意位置可跳转 K 线页。" },
      ],
    },
    {
      label: "信号 / 状态",
      sections: [
        { body: "信号策略名称 + 当前段状态（进行中 / 已闭合）+ 方向（做多 / 做空 / 避险）。" },
        {
          heading: "状态点含义",
          bullets: [
            "绿色 = 盈利（已闭合且方向收益 > 0）",
            "红色 = 亏损（已闭合且方向收益 < 0）",
            "蓝色脉冲 = 持仓中（出场事件尚未触发）",
          ],
        },
      ],
    },
    {
      label: "闭环区间",
      sections: [
        { body: "入场事件触发时间 ~ 出场事件触发时间。" },
        {
          heading: "状态标识",
          bullets: [
            "段已闭合：显示具体结束日期",
            "段进行中：右端显示『进行中』",
            "下方 caption：『持仓期 N 天』",
          ],
        },
      ],
    },
    {
      label: "持仓",
      sections: [
        { body: "持仓天数。" },
        {
          heading: "下方 caption",
          bullets: [
            "持仓中：蓝色『持仓中』标记",
            "已闭合：留白占位（保持行高一致）",
          ],
        },
      ],
    },
    {
      label: "区间收益",
      sortKey: "direction_return",
      sections: [
        { body: "该信号段方向收益 = (期末价 - 入场价) ÷ 入场价（做空反向：(入场价 - 期末价) ÷ 入场价）。" },
        {
          heading: "解读",
          bullets: [
            "> 0：绿色",
            "< 0：红色",
            "= 0：不染色",
          ],
        },
        {
          heading: "caption 含义",
          body: "下方 caption『期末价与入场价』标注口径来源。悬停可查看入场/出场价格与完整计算公式。",
        },
      ],
    },
    {
      label: "最大浮盈",
      sortKey: "max_gain",
      sections: [
        { body: "段内出现过的最大有利方向收益。" },
        {
          heading: "解读",
          bullets: [
            "> 0：绿色",
            "< 0：红色（做空场景下最大浮盈为负）",
          ],
        },
        {
          heading: "caption 含义",
          body: "下方 caption『浮盈 · 日期』标注极值发生时间。悬停可查看极值价格与口径。",
        },
      ],
    },
    {
      label: "最大回撤",
      sortKey: "max_drawdown",
      sections: [
        { body: "段内出现过的最大不利方向回撤。" },
        {
          heading: "解读",
          bullets: [
            "> 0：绿色",
            "< 0：红色",
          ],
        },
        {
          heading: "caption 含义",
          body: "下方 caption『回撤 · 日期』标注极值发生时间。悬停可查看极值价格与口径。",
        },
      ],
    },
    {
      label: SEGMENT_BENCHMARK_LABEL,
      sortKey: "benchmark_return",
      sections: [
        { body: `同期 ${SEGMENT_BENCHMARK_LABEL} 指数在该信号段闭环区间内的涨跌幅（benchmark return）。` },
        { heading: "公式", body: "(期末价 - 期初价) ÷ 期初价" },
        {
          heading: "解读",
          bullets: [
            "> 0：基准同向或跑赢（绿色）",
            "< 0：基准反向或跑输（红色）",
          ],
        },
        { heading: "悬停明细", body: "悬停可查看起止价、起止日期与完整计算公式。" },
      ],
    },
    {
      label: "历史最大收益",
      sortKey: "best_return",
      sections: [
        { body: "该 symbol 历史所有可评估段中的最大方向收益。" },
        {
          heading: "用途",
          body: "作为该 symbol 历史上的『最佳表现』参考；数值越大说明该 symbol 在策略历史上曾出现过的最高收益。",
        },
        {
          heading: "caption 含义",
          body: "下方 caption『同标的历史最高』标注口径来源。悬停可查看对应段详情（信号 / 起止时间 / 区间收益等）。",
        },
      ],
    },
    {
      label: "历史最小收益",
      sortKey: "worst_return",
      sections: [
        { body: "该 symbol 历史所有可评估段中的最小方向收益（可为负）。" },
        {
          heading: "用途",
          body: "作为该 symbol 历史上的『最差表现』参考；用于评估该 symbol 在策略下的下行风险边界。",
        },
        {
          heading: "caption 含义",
          body: "下方 caption『同标的历史最低』标注口径来源。悬停可查看对应段详情。",
        },
      ],
    },
    {
      label: "合约胜率",
      sortKey: "win_rate",
      sections: [
        { body: "该 symbol 在当前筛选条件（信号 / 时间窗口 / 方向 / 事件类型等）下，所有可评估段的方向胜率。" },
        { heading: "公式", body: "方向收益 > 0 的段数 ÷ 可评估段数" },
        {
          heading: "解读标准",
          bullets: [
            "≥ 50%：策略偏好（绿色）",
            "< 30%：策略劣后（红色）",
            "介于二者之间：不染色（默认黑）",
          ],
        },
        {
          heading: "统计范围",
          body: "分子是当前筛选下的盈利段数 win_count，分母是当前筛选下的可评估段数 evaluable_count（包含已闭合与进行中）。下方 caption『win_count/segment_count』均为当前筛选后的数值。",
        },
      ],
    },
    {
      label: "合约期望",
      sortKey: "expectancy",
      sections: [
        { body: "该 symbol 在统计区间内的『期望净值』= Σmax(r,0) + Σmin(r,0) = Σr，表示按本规则完成所有段后净值累计的预期变化。" },
        {
          heading: "解读",
          bullets: [
            "> 0：整体正期望（绿色）",
            "< 0：整体负期望（红色）",
          ],
        },
        {
          heading: "口径",
          body: "分子是 Σr（保留正负号），分母是可评估段数。下方 caption『N 段汇总』展示样本量。",
        },
      ],
    },
    {
      label: "合约金额变动",
      sortKey: "asset_delta",
      sections: [
        { body: "该 symbol 在统计区间内，按 KPI 卡片口径汇总做多信号段金额变动：『金额变动』= Σ((当前/卖出复权价 ÷ 买入复权价 − 1) × 10,000 本币研究本金)，按该合约交易币种展示，不做汇率换算。" },
        {
          heading: "解读",
          bullets: [
            "> 0：累计盈利金额（绿色）",
            "< 0：累计亏损金额（红色）",
          ],
        },
        {
          heading: "口径",
          body: "仅做多信号段，每段固定 10,000 本币研究本金；下方 caption『当前筛选汇总』展示口径来源，悬停可查看逐段计算明细。",
        },
      ],
    },
  ];

  // 将 sections 数组渲染为分段 ReactNode；空数组兜底返回 null
  function renderHeaderTip(sections: TipSection[]): ReactNode {
    if (sections.length === 0) return null;
    return (
      <div className="signal-table-header-tip">
        {sections.map((section, idx) => (
          <div key={`hdr-tip-${idx}`} className="signal-table-header-tip-section">
            {section.heading ? (
              <strong className="signal-table-header-tip-heading">{section.heading}</strong>
            ) : null}
            {section.body ? <span className="signal-table-header-tip-body">{section.body}</span> : null}
            {section.bullets && section.bullets.length > 0 ? (
              <ul className="signal-table-header-tip-bullets">
                {section.bullets.map((bullet, bIdx) => (
                  <li key={`hdr-bullet-${idx}-${bIdx}`}>{bullet}</li>
                ))}
              </ul>
            ) : null}
          </div>
        ))}
      </div>
    );
  }

  return (
    <div className="signal-table-wrap">
      <div className="signal-table" role="table" aria-label="闭环信号交易列表">
        <div className="signal-table-row is-header" role="row">
          {headerColumns.map((col, idx) => {
            // 组间空白列：与数据行保持一致，在前置信息/第一组/第二组结束后插入 spacer。
            const insertSeparator = idx === 3 || idx === 7 || idx === 9;
            const sortKey = col.sortKey;
            const isSortActive = sortKey != null && sortState?.key === sortKey;
            const sortIndicator = isSortActive ? (sortState.direction === "asc" ? "↑" : "↓") : "↕";
            const headerAriaLabel = sortKey
              ? `${col.label}，点击${!isSortActive ? "按正序排序" : sortState.direction === "asc" ? "按逆序排序" : "取消排序"}，悬停查看口径说明`
              : `${col.label}，鼠标悬停查看口径说明`;
            return (
              <Fragment key={`hdr-frag-${idx}`}>
                <span>
                  <Tooltip title={renderHeaderTip(col.sections)} placement="topLeft" mouseEnterDelay={0.15} classNames={{ root: "signal-table-header-tip-popup" }}>
                    {sortKey ? (
                      <button
                        type="button"
                        className={`signal-table-header-trigger is-sortable${isSortActive ? " is-active" : ""}`}
                        aria-label={headerAriaLabel}
                        aria-pressed={isSortActive}
                        onClick={() => toggleSort(sortKey)}
                      >
                        <span>{col.label}</span>
                        <span className="signal-table-sort-indicator" aria-hidden>{sortIndicator}</span>
                      </button>
                    ) : (
                      <span className="signal-table-header-trigger" tabIndex={0} aria-label={headerAriaLabel}>
                        {col.label}
                      </span>
                    )}
                  </Tooltip>
                </span>
                {insertSeparator ? <span className="signal-table-group-separator" aria-hidden /> : null}
              </Fragment>
            );
          })}
        </div>
        {items.map((item) => {
          const isOpen = item.signal_status === 1;
          const maxGainLabel = item.signal === 1 ? "浮盈" : "做空浮盈";
          const maxDrawdownLabel = item.signal === 1 ? "回撤" : "逆向回撤";
          const symbolSummary = symbolSummaries?.[item.symbol];
          const symbolWinRate = symbolSummary?.win_rate_pct ?? null;
          const symbolExpectancy = symbolSummary?.expectancy ?? null;
          const symbolAssetDelta = symbolSummary?.asset_delta_amount ?? null;
          const symbolBestReturn = symbolSummary?.best_direction_return ?? null;
          const symbolWorstReturn = symbolSummary?.worst_direction_return ?? null;
          const symbolWinRateTone = pickValueToneClass(symbolWinRate, "winRate");
          const symbolExpectancyTone = pickValueToneClass(symbolExpectancy, "signedPct");
          const symbolAssetDeltaTone = pickValueToneClass(symbolAssetDelta, "signedPct");
          const symbolBestReturnTone = pickValueToneClass(symbolBestReturn, "signedPct");
          const symbolWorstReturnTone = pickValueToneClass(symbolWorstReturn, "signedPct");
          const benchmark = item.benchmark;
          const benchmarkReturn = benchmark?.returnPct ?? null;
          const benchmarkTone =
            benchmarkReturn != null ? (benchmarkReturn >= 0 ? "value-up" : "value-down") : "";
          const intervalTone = (item.direction_return ?? 0) >= 0 ? "value-up" : "value-down";
          const maxGainTone = (item.max_gain ?? 0) >= 0 ? "value-up" : "value-down";
          const maxDrawdownTone = (item.max_drawdown ?? 0) >= 0 ? "value-up" : "value-down";
          return (
            <IntentLink
              href={buildSegmentKlineHref(item)}
              className={`signal-table-row is-link-row${isOpen ? " is-open-segment" : ""}`}
              key={item.segment_id}
              aria-label={`查看 ${item.symbol} ${item.signal_label} 闭环信号 K 线`}
            >
              <span>
                <strong>{item.symbol}</strong>
                <small>{item.name || item.symbol} · {item.market_label}</small>
              </span>
              <span>
                <strong>{item.signal_label}</strong>
                <small>
                  <span className="signal-row-state">
                    <span
                      className={`dot ${isOpen ? "tone-brand is-pulse" : item.is_win ? "tone-success" : "tone-danger"}`}
                    />
                    {item.status_label}
                    {" · "}
                    {item.direction_label}
                  </span>
                </small>
              </span>
              <span>
                <strong>{formatDate(item.start_time)} ~ {formatDate(item.end_time)}</strong>
                <small>{buildDurationCaption(item.holding_days)}</small>
              </span>
              <span>
                <strong>{formatDays(item.holding_days)}</strong>
                {isOpen ? (
                  <small className="signal-row-open-indicator">持仓中</small>
                ) : (
                  <small className="signal-row-caption-spacer">&nbsp;</small>
                )}
              </span>
              {/* 组间隔 0：持仓 与 第一组指标之间 */}
              <span className="signal-table-group-separator" aria-hidden />
              <span className={intervalTone}>
                <MetricCalculationPopover item={item} kind="interval_return">
                  <strong>{formatFractionAsPercent(item.direction_return, { signed: "always" })}</strong>
                </MetricCalculationPopover>
                <small>期末价与入场价</small>
              </span>
              <span className={maxGainTone}>
                <MetricCalculationPopover item={item} kind="max_gain">
                  <strong>{formatFractionAsPercent(item.max_gain, { signed: "always" })}</strong>
                </MetricCalculationPopover>
                <small>{maxGainLabel} · {formatDate(item.max_time)}</small>
              </span>
              <span className={maxDrawdownTone}>
                <MetricCalculationPopover item={item} kind="max_drawdown">
                  <strong>{formatFractionAsPercent(item.max_drawdown, { signed: "always" })}</strong>
                </MetricCalculationPopover>
                <small>{maxDrawdownLabel} · {formatDate(item.max_drawdown_time)}</small>
              </span>
              <span className={benchmarkTone}>
                <BenchmarkReturnPopover benchmark={benchmark} className={benchmarkTone}>
                  <strong>{formatFractionAsPercent(benchmarkReturn, { signed: "always" })}</strong>
                </BenchmarkReturnPopover>
                <small>持仓期收益</small>
              </span>
              {/* 组间隔 1：沪深300 与 历史最大收益 之间 */}
              <span className="signal-table-group-separator" aria-hidden />
              <span className={symbolBestReturnTone}>
                <SymbolSummaryPopover summary={symbolSummary} kind="best_return" className={symbolBestReturnTone}>
                  <strong>{formatFractionAsPercent(symbolBestReturn, { signed: "always" })}</strong>
                </SymbolSummaryPopover>
                <small>{buildExtremumCaption(symbolSummary?.best_segment)}</small>
              </span>
              <span className={symbolWorstReturnTone}>
                <SymbolSummaryPopover summary={symbolSummary} kind="worst_return" className={symbolWorstReturnTone}>
                  <strong>{formatFractionAsPercent(symbolWorstReturn, { signed: "always" })}</strong>
                </SymbolSummaryPopover>
                <small>{buildExtremumCaption(symbolSummary?.worst_segment)}</small>
              </span>
              {/* 组间隔 2：历史最小收益 与 合约胜率 之间 */}
              <span className="signal-table-group-separator" aria-hidden />
              <span className={symbolWinRateTone}>
                <SymbolSummaryPopover summary={symbolSummary} kind="win_rate" className={symbolWinRateTone}>
                  <strong>{symbolWinRate == null ? "—" : `${symbolWinRate.toFixed(1)}%`}</strong>
                </SymbolSummaryPopover>
                <small>{symbolSummary ? `${symbolSummary.win_count}/${symbolSummary.evaluable_count ?? symbolSummary.segment_count}` : "全历史汇总"}</small>
              </span>
              <span className={symbolExpectancyTone}>
                <SymbolSummaryPopover summary={symbolSummary} kind="expectancy" className={symbolExpectancyTone}>
                  <strong>{formatFractionAsPercent(symbolExpectancy, { signed: "always" })}</strong>
                </SymbolSummaryPopover>
                <small>{symbolSummary ? `${symbolSummary.segment_count} 段汇总` : "全历史汇总"}</small>
              </span>
              <span className={symbolAssetDeltaTone}>
                <SymbolSummaryPopover summary={symbolSummary} kind="asset_delta" className={symbolAssetDeltaTone}>
                  <strong>{formatCurrencyAmount(symbolAssetDelta, symbolSummary?.asset_delta_currency || "", true)}</strong>
                </SymbolSummaryPopover>
                <small>当前筛选汇总</small>
              </span>
            </IntentLink>
          );
        })}
      </div>
      {shouldPaginate ? (
        <div className="signal-table-pagination">
          <Pagination
            current={page}
            pageSize={pageSize}
            total={total}
            size="small"
            showSizeChanger={false}
            onChange={onPageChange}
          />
        </div>
      ) : null}
    </div>
  );
});
