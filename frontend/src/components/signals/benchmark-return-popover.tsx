"use client";

import { Popover, Tooltip } from "antd";
import type { ReactNode } from "react";
import type { SegmentBenchmarkReturn } from "./benchmark-period";
import { formatFractionAsPercent } from "@/lib/format-utils";
import { formatDate, formatPrice } from "./utils";

function BenchmarkReturnContent({ benchmark }: { benchmark: SegmentBenchmarkReturn }) {
  const label = benchmark.symbol ?? "510300.SS";
  return (
    <div className="signal-metric-popover" role="note" aria-label={`${label}计算明细`}>
      <header>
        <strong>{label} · 复权持有收益</strong>
        <span>{benchmark.startDate} ~ {benchmark.endDate}</span>
      </header>
      <dl>
        <div>
          <dt>区间起点</dt>
          <dd>{formatDate(benchmark.firstBarDate ?? benchmark.startDate)} · {formatPrice(benchmark.startPrice)}</dd>
        </div>
        <div>
          <dt>区间终点</dt>
          <dd>{formatDate(benchmark.lastBarDate ?? benchmark.endDate)} · {formatPrice(benchmark.endPrice)}</dd>
        </div>
      </dl>
      <div className="signal-metric-formula">
        <span>(期末价 - 期初价) ÷ 期初价</span>
        <code>{`(${formatPrice(benchmark.endPrice)} - ${formatPrice(benchmark.startPrice)}) ÷ ${formatPrice(benchmark.startPrice)} = ${formatFractionAsPercent(benchmark.returnPct, { signed: "always" })}`}</code>
      </div>
    </div>
  );
}

export function BenchmarkReturnPopover({
  benchmark,
  children,
  className,
}: {
  benchmark: SegmentBenchmarkReturn | null | undefined;
  children: ReactNode;
  className?: string;
}) {
  if (!benchmark || benchmark.returnPct == null) {
    return <Tooltip title={benchmark?.reason ?? "缺少同期基准行情。"} trigger={["hover", "focus"]}><span className={className} tabIndex={0}>{children}</span></Tooltip>;
  }
  return (
    <Popover
      content={<BenchmarkReturnContent benchmark={benchmark} />}
      placement="top"
      mouseEnterDelay={0.2}
      trigger={["hover", "focus"]}
    >
      <span className={`signal-metric-trigger${className ? ` ${className}` : ""}`} tabIndex={0} aria-label={`查看${benchmark.symbol ?? "510300.SS"}计算过程`}>
        {children}
      </span>
    </Popover>
  );
}
