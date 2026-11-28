"use client";

import { QuestionCircleOutlined } from "@ant-design/icons";
import { Tooltip } from "antd";
import { Fragment, useMemo, useState, type ReactNode } from "react";
import React from "react";
import type { CapitalExcludedBucket, SignalSegmentAssetDeltaBucket, SignalSegmentCountByYear, SignalSegmentGroupSummary, SignalSegmentMinimumCapitalBucket, SignalSegmentSummary } from "@/lib/api-types/signals";
import { formatFractionAsPercent } from "@/lib/format-utils";
import { formatProfitFactor, pickValueToneClass } from "./utils";

type KpiCell = {
  value: string;
  caption: string;
  tone: string;
  tip?: ReactNode;
};

function formatCurrencyAmount(value: number | null | undefined, currency: string, signed = false): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  const abs = Math.abs(value);
  const formatted = abs.toLocaleString("zh-CN", {
    minimumFractionDigits: abs >= 100 ? 0 : 2,
    maximumFractionDigits: abs >= 100 ? 0 : 2,
  });
  const prefix = signed && value > 0 ? "+" : value < 0 ? "-" : "";
  return `${prefix}${formatted} ${currency}`;
}

function currencyEntries<T>(buckets: Record<string, T> | null | undefined): Array<[string, T]> {
  return Object.entries(buckets ?? {}).sort(([left], [right]) => left.localeCompare(right));
}

function formatCurrencyBucketHeadline<T>(
  entries: Array<[string, T]>,
  valueOf: (bucket: T) => number,
  signed = false,
): string {
  if (entries.length === 0) return "—";
  if (entries.length > 1) return `${entries.length} 币种`;
  const [currency, bucket] = entries[0];
  return formatCurrencyAmount(valueOf(bucket), currency, signed);
}

function AmountDeltaTip({ entries }: { entries: Array<[string, SignalSegmentAssetDeltaBucket]> }) {
  if (entries.length === 0) return "暂无可计算的买入段金额。";
  return (
    <div className="signal-kpi-tip-list">
      <strong>金额变动计算</strong>
      <span>Σ((当前/卖出复权价 ÷ 买入复权价 − 1) × 10,000 本币研究本金)，按币种分桶，不扣交易成本、不做汇率换算。</span>
      {entries.map(([currency, bucket]) => (
        <span key={currency}>
          {currency}：{formatCurrencyAmount(bucket.delta_amount, currency, true)}
          （{bucket.segment_count} 段，投入 {formatCurrencyAmount(bucket.invested_amount, currency)}，当前/卖出 {formatCurrencyAmount(bucket.exit_or_mark_amount, currency)}）
        </span>
      ))}
    </div>
  );
}

function MinimumCapitalTip({ entries }: { entries: Array<[string, SignalSegmentMinimumCapitalBucket]> }) {
  if (entries.length === 0) return "暂无可计算的买入段资金占用。";
  return (
    <div className="signal-kpi-tip-list">
      <strong>最低资金计算</strong>
      <span>按时间滚动现金流：买入占用现金，闭合卖出回款增加可用本金；同一时间先卖后买。</span>
      {entries.map(([currency, bucket]) => (
        <span key={currency}>
          {currency}：最低 {formatCurrencyAmount(bucket.minimum_capital, currency)}
          （买入 {formatCurrencyAmount(bucket.gross_buy_amount, currency)}，卖出回款 {formatCurrencyAmount(bucket.gross_sell_amount, currency)}，未平仓占用 {formatCurrencyAmount(bucket.open_position_cost, currency)}）
        </span>
      ))}
    </div>
  );
}

function AnnualizedReturnTip({
  currency,
  deltaAmount,
  bucket,
}: {
  currency: string;
  deltaAmount: number | null | undefined;
  bucket: SignalSegmentMinimumCapitalBucket;
}) {
  const yearly = bucket.annualized_by_year ?? [];
  return (
    <div className="signal-kpi-tip-list">
      <strong>平均年化收益（按筛选时间窗）</strong>
      <span>公式：金额变动 ÷ 最低资金 ÷ 筛选天数 × 365。</span>
      <span>
        {currency}：{formatCurrencyAmount(deltaAmount, currency, true)} ÷ {formatCurrencyAmount(bucket.minimum_capital, currency)}
        ÷ {bucket.annualization_days ?? 0} 天 × 365
        = {formatFractionAsPercent(bucket.annualized_return_pct, { signed: "always" })}。
      </span>
      {yearly.length > 1 ? (
        <>
          <strong>逐年年化明细</strong>
          <span>按信号开始日归入对应年份，每年只使用筛选时间线在该年覆盖的天数。</span>
          {yearly.map((item) => item.annualized_return_pct == null ? (
            <span key={`${currency}-${item.year}`}>
              {item.year}：筛选覆盖 {item.days} 天，无可计算信号段。
            </span>
          ) : (
            <span key={`${currency}-${item.year}`}>
              {item.year}：{formatCurrencyAmount(item.delta_amount, currency, true)} ÷ {formatCurrencyAmount(item.minimum_capital, currency)}
              ÷ {item.days} 天 × 365
              = {formatFractionAsPercent(item.annualized_return_pct, { signed: "always" })}（{item.segment_count} 段）
            </span>
          ))}
        </>
      ) : null}
    </div>
  );
}

function buildKpiCells(
  groupSummary: SignalSegmentGroupSummary,
  signalCountByYear: SignalSegmentCountByYear[] = [],
): KpiCell[] {
  const {
    segment_count,
    closed_count,
    open_count,
    win_count,
    win_rate_pct,
    expectancy,
    profit_factor,
    evaluable_count,
    asset_delta_by_currency,
    minimum_capital_by_currency,
  } = groupSummary;
  const assetDeltaEntries = currencyEntries(asset_delta_by_currency);
  const minimumCapitalEntries = currencyEntries(minimum_capital_by_currency);

  const perCurrencyReturnCards: KpiCell[] = [];
  const perCurrencyAnnualizedCards: KpiCell[] = [];
  for (const [currency, cap] of minimumCapitalEntries) {
    if (cap.return_pct != null) {
      const delta = asset_delta_by_currency?.[currency]?.delta_amount;
      perCurrencyReturnCards.push({
        value: formatFractionAsPercent(cap.return_pct, { signed: "always" }),
        caption: `研究收益 (${currency})`,
        tone: pickValueToneClass(cap.return_pct, "signedPct"),
        tip: (
          <div className="signal-kpi-tip-list">
            <strong>累计收益（按研究模拟盈亏）</strong>
            <span>基于做多信号段固定本金研究金额计算：金额变动（{delta != null ? formatCurrencyAmount(delta, currency, true) : "—"}）÷ 最低资金（{formatCurrencyAmount(cap.minimum_capital, currency)}）。</span>
            <span>不做复利、不扣交易成本、不做汇率换算。</span>
          </div>
        ),
      });
    }
    if (cap.annualized_return_pct != null) {
      perCurrencyAnnualizedCards.push({
        value: formatFractionAsPercent(cap.annualized_return_pct, { signed: "always" }),
        caption: `平均年化收益 (${currency})`,
        tone: pickValueToneClass(cap.annualized_return_pct, "signedPct"),
        tip: <AnnualizedReturnTip currency={currency} deltaAmount={asset_delta_by_currency?.[currency]?.delta_amount} bucket={cap} />,
      });
    }
  }

  return [
    {
      value: String(segment_count),
      caption: "信号段",
      tone: "",
      tip: signalCountByYear.length > 0 ? (
        <div className="signal-kpi-tip-list">
          <strong>按年统计信号出现次数</strong>
          <span>按信号段开始日期归入年份，同一信号段只计 1 次。</span>
          {signalCountByYear.map((item) => (
            <span key={item.year}>{item.year}：{item.count} 次</span>
          ))}
        </div>
      ) : undefined,
    },
    { value: String(closed_count), caption: "已闭合", tone: "" },
    { value: String(open_count), caption: "进行中", tone: "" },
    {
      value: win_rate_pct == null ? "—" : `${win_rate_pct.toFixed(1)}%`,
      caption: `胜率 ${win_count}/${segment_count}`,
      tone: pickValueToneClass(win_rate_pct, "winRate"),
    },
    ...perCurrencyReturnCards,
    {
      value: formatCurrencyBucketHeadline(assetDeltaEntries, (bucket) => bucket.delta_amount, true),
      caption: "研究模拟盈亏",
      tone: assetDeltaEntries.length === 1
        ? pickValueToneClass(assetDeltaEntries[0][1].delta_amount, "signedPct")
        : "",
      tip: <AmountDeltaTip entries={assetDeltaEntries} />,
    },
    {
      value: formatCurrencyBucketHeadline(minimumCapitalEntries, (bucket) => bucket.minimum_capital),
      caption: "最低资金",
      tone: "",
      tip: <MinimumCapitalTip entries={minimumCapitalEntries} />,
    },
    ...perCurrencyAnnualizedCards,
    {
      value: formatFractionAsPercent(expectancy, { signed: "always" }),
      caption: "期望",
      tone: pickValueToneClass(expectancy, "signedPct"),
      tip: `单段期望收益 = (正收益累计 + 负收益累计) ÷ 可评估段数；当前可评估 ${evaluable_count ?? 0} 段。`,
    },
    {
      value: formatProfitFactor(profit_factor),
      caption: "盈亏比",
      tone: pickValueToneClass(profit_factor, "profitFactor"),
    },
  ];
}

// 渲染单段 KPI 卡片，统一塞进父级 4 列网格。
// 拆成"取 cells"+"画 cells"两步：cells 在父组件里 useMemo 算好，
// renderKpiCardList 单纯做展示；避免按信号/按市场子分组每次 render
// 重新跑 buildKpiCells（2 次 Object.entries + sort + 5+ 个 formatter）。
function renderKpiCardList(cells: KpiCell[], keyPrefix: string): ReactNode {
  return (
    <>
      {cells.map((cell) => {
        const card = (
          <article
            key={`${keyPrefix}-${cell.caption}`}
            className={`signal-kpi-card ${cell.tone}${cell.tip ? " is-explainable" : ""}`}
            tabIndex={cell.tip ? 0 : undefined}
            aria-label={`${cell.caption}: ${cell.value}${cell.tip ? `。${cell.tip}` : ""}`}
          >
            <strong>{cell.value}</strong>
            <small>{cell.caption}</small>
          </article>
        );
        return cell.tip ? (
          <Tooltip
            key={`${keyPrefix}-${cell.caption}`}
            title={cell.tip}
            placement="top"
            mouseEnterDelay={0.1}
          >
            {card}
          </Tooltip>
        ) : card;
      })}
    </>
  );
}

export type KpiRowEntry = {
  label: string;
  summary: SignalSegmentGroupSummary;
};

export type SignalKpiTableProps = {
  summary: SignalSegmentSummary | null | undefined;
  windowDescriptor: string;
  totalCount: number;
  signalEntries: KpiRowEntry[];
  marketEntries: KpiRowEntry[];
  capitalExcludedCount?: number;
  capitalExcludedByCurrency?: Record<string, CapitalExcludedBucket>;
};

export const SignalKpiTable = React.memo(function SignalKpiTable({
  summary,
  windowDescriptor,
  totalCount,
  signalEntries,
  marketEntries,
  capitalExcludedCount = 0,
  capitalExcludedByCurrency,
}: SignalKpiTableProps) {
  const overallSummary = summary as unknown as SignalSegmentGroupSummary | null;
  const hasAny = overallSummary || signalEntries.length > 0 || marketEntries.length > 0;
  const [showSignals, setShowSignals] = useState(false);
  const [showMarkets, setShowMarkets] = useState(false);

  const tipContent = `${totalCount} 段信号交易，胜率按信号方向收益统计，进行中区间使用最新价标记。`;

  const hasToggleable = signalEntries.length > 0 || marketEntries.length > 0;
  // cells 在父层 useMemo 里算好：避免按信号/按市场子分组每次 render 重算
  // buildKpiCells（其内部会对 minimum_capital_by_currency / asset_delta_by_currency
  // 各跑一次 Object.entries + sort，再加上 5+ 个 formatter 计算）。
  const overallCells = useMemo(
    () => (overallSummary ? buildKpiCells(overallSummary, summary?.segment_count_by_year) : []),
    [overallSummary, summary?.segment_count_by_year],
  );
  const signalEntryCells = useMemo(
    () => signalEntries.map((entry) => ({ entry, cells: buildKpiCells(entry.summary) })),
    [signalEntries],
  );
  const marketEntryCells = useMemo(
    () => marketEntries.map((entry) => ({ entry, cells: buildKpiCells(entry.summary) })),
    [marketEntries],
  );
  const excludedEntries = useMemo(
    () => currencyEntries(capitalExcludedByCurrency),
    [capitalExcludedByCurrency],
  );
  const hasExcluded = capitalExcludedCount > 0 && excludedEntries.length > 0;

  return (
    <section className="signal-kpi-section is-overall" aria-label="闭环信号 KPI 摘要">
      <header className="signal-kpi-header">
        <div className="signal-kpi-headline">
          <Tooltip
            title={tipContent}
            placement="bottomLeft"
            mouseEnterDelay={0.1}
          >
            <strong
              className="signal-kpi-headline-trigger"
              tabIndex={0}
              aria-label={`${windowDescriptor}，鼠标悬停查看口径说明`}
            >
              {windowDescriptor}
              <QuestionCircleOutlined className="signal-kpi-headline-icon" aria-hidden />
            </strong>
          </Tooltip>
        </div>
      </header>

      {hasAny && overallSummary ? (
        <div className="signal-kpi-card-grid is-unified">
          {/* 主网格指标卡 */}
          {renderKpiCardList(overallCells, "all")}

          {/* 资金不足排除指标卡 */}
          {hasExcluded ? (
            <>
              <div className="signal-kpi-divider is-excluded">
                <span className="signal-kpi-divider-label">资金不足跳过</span>
                <span className="signal-kpi-divider-value">{capitalExcludedCount} 段</span>
              </div>
              <article
                className="signal-kpi-card is-excluded-summary"
                aria-label={`资金不足跳过 ${capitalExcludedCount} 段`}
              >
                <strong>{capitalExcludedCount}</strong>
                <small>跳过段数</small>
              </article>
              {excludedEntries.map(([currency, bucket]) => (
                <article
                  key={`exc-${currency}`}
                  className="signal-kpi-card is-excluded-delta"
                  aria-label={`${currency} 跳过金额变动`}
                >
                  <strong>{formatCurrencyAmount(bucket.excluded_delta_amount, currency, true)}</strong>
                  <small>跳过金额变动 ({currency})</small>
                </article>
              ))}
            </>
          ) : null}

          {/* chip bar 跨列，作为主网格与子分组之间的"分隔+控件" */}
          {hasToggleable ? (
            <div className="signal-kpi-toggle-bar" role="group" aria-label="展开分组维度">
              {signalEntries.length > 0 ? (
                <button
                  type="button"
                  className={`signal-kpi-chip${showSignals ? " is-active" : ""}`}
                  onClick={() => setShowSignals((current) => !current)}
                  aria-expanded={showSignals}
                >
                  <span className="signal-kpi-chip-caret" aria-hidden>
                    {showSignals ? "▾" : "▸"}
                  </span>
                  <span>按信号</span>
                  <span className="signal-kpi-chip-count">{signalEntries.length}</span>
                </button>
              ) : null}
              {marketEntries.length > 0 ? (
                <button
                  type="button"
                  className={`signal-kpi-chip${showMarkets ? " is-active" : ""}`}
                  onClick={() => setShowMarkets((current) => !current)}
                  aria-expanded={showMarkets}
                >
                  <span className="signal-kpi-chip-caret" aria-hidden>
                    {showMarkets ? "▾" : "▸"}
                  </span>
                  <span>按市场</span>
                  <span className="signal-kpi-chip-count">{marketEntries.length}</span>
                </button>
              ) : null}
            </div>
          ) : null}

          {/* 按信号子分组：标题跨列 + 7 卡片 + placeholder */}
          {showSignals && signalEntryCells.length > 0
            ? signalEntryCells.map(({ entry, cells }) => (
                <Fragment key={`sig-${entry.label}`}>
                  <div className="signal-kpi-divider">
                    <span className="signal-kpi-divider-label">按信号</span>
                    <span className="signal-kpi-divider-value">{entry.label}</span>
                  </div>
                  {renderKpiCardList(cells, `sig-${entry.label}`)}
                </Fragment>
              ))
            : null}

          {/* 按市场子分组：标题跨列 + 7 卡片 + placeholder */}
          {showMarkets && marketEntryCells.length > 0
            ? marketEntryCells.map(({ entry, cells }) => (
                <Fragment key={`mkt-${entry.label}`}>
                  <div className="signal-kpi-divider">
                    <span className="signal-kpi-divider-label">按市场</span>
                    <span className="signal-kpi-divider-value">{entry.label}</span>
                  </div>
                  {renderKpiCardList(cells, `mkt-${entry.label}`)}
                </Fragment>
              ))
            : null}
        </div>
      ) : (
        <div className="signal-kpi-empty">当前筛选条件下没有可分组的信号段。</div>
      )}
    </section>
  );
});
