"use client";

import { Popover } from "antd";
import type { KeyboardEvent, MouseEvent, ReactNode } from "react";
import type { RecentSignalSegment, SignalSegmentMetricCalculation } from "@/lib/api-types/signals";
import { formatFractionAsPercent } from "@/lib/format-utils";
import { formatDate, formatPrice } from "./utils";

export type SignalMetricKind = "interval_return" | "max_gain" | "max_drawdown";

const METRIC_LABELS: Record<SignalMetricKind, string> = {
  interval_return: "区间收益",
  max_gain: "最大浮盈",
  max_drawdown: "最大回撤",
};

function resolveObservation(
  kind: SignalMetricKind,
  calculation: SignalSegmentMetricCalculation,
): { label: string; time: string; price: number | null | undefined } {
  if (kind === "interval_return") {
    return {
      label: "期末",
      time: calculation.end_time ?? "",
      price: calculation.end_price,
    };
  }
  return {
    label: kind === "max_gain" ? "有利极值" : "不利极值",
    time: calculation.extreme_time ?? "",
    price: calculation.extreme_price,
  };
}

function formulaText(directionMultiplier: 1 | -1, observationLabel: string): string {
  return directionMultiplier === 1
    ? `(${observationLabel}价 - 入场价) ÷ 入场价`
    : `(入场价 - ${observationLabel}价) ÷ 入场价`;
}

function MetricCalculationContent({
  item,
  kind,
}: {
  item: RecentSignalSegment;
  kind: SignalMetricKind;
}) {
  const details = item.calculation_details;
  const metricLabel = METRIC_LABELS[kind];
  if (!details || !details[kind]) {
    return (
      <div className="signal-metric-popover" role="note" aria-label={`${metricLabel}计算明细`}>
        <header>
          <strong>{metricLabel}计算</strong>
        </header>
        <p>暂无计算明细</p>
      </div>
    );
  }
  const calculation = details[kind];
  const observation = resolveObservation(kind, calculation);
  return (
    <div className="signal-metric-popover" role="note" aria-label={`${metricLabel}计算明细`}>
      <header>
        <strong>{metricLabel}计算</strong>
        <span>{item.direction_label} · {details.price_basis}</span>
      </header>
      <dl>
        <div>
          <dt>入场</dt>
          <dd>{formatDate(calculation.start_time)} · {formatPrice(calculation.start_price)}</dd>
        </div>
        <div>
          <dt>{observation.label}</dt>
          <dd>{formatDate(observation.time)} · {formatPrice(observation.price)}</dd>
        </div>
        {kind === "interval_return" ? null : (
          <div className="is-wide">
            <dt>极值价格口径</dt>
            <dd>{details.intraday_price_basis}</dd>
          </div>
        )}
      </dl>
      <div className="signal-metric-formula">
        <span>{formulaText(details.direction_multiplier, observation.label)}</span>
        <code>
          {"("}
          {details.direction_multiplier === 1
            ? `${formatPrice(observation.price)} - ${formatPrice(calculation.start_price)}`
            : `${formatPrice(calculation.start_price)} - ${formatPrice(observation.price)}`}
          {`) ÷ ${formatPrice(calculation.start_price)} = ${formatFractionAsPercent(calculation.result, { signed: "always" })}`}
        </code>
      </div>
    </div>
  );
}

export function MetricCalculationPopover({
  item,
  kind,
  children,
  className,
}: {
  item: RecentSignalSegment;
  kind: SignalMetricKind;
  children: ReactNode;
  className?: string;
}) {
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
      content={<MetricCalculationContent item={item} kind={kind} />}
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
