"use client";
import { Tooltip } from "antd";
import { formatPercent, returnClass } from "./dca-format";

export function DcaAnnualizedReturn({ value, reason, loading = false, label, ariaLabel }: {
  value?: number | null; reason?: string | null; loading?: boolean; label?: string; ariaLabel?: string;
}) {
  const hint = loading ? "正在计算资金加权年化收益率。" : value == null
    ? reason || "暂无可计算的年化收益率。"
    : "XIRR：按每笔实际注资日期与金额、期末持仓及现金总资产计算，以 365 天为一年。";
  return <Tooltip title={hint} trigger={["hover", "focus"]}>
    <span className="kline-dca-return-metric" role="group" aria-label={ariaLabel ?? "年化 IRR"} tabIndex={0}>
      {label && <span className="kline-dca-return-label">{label}</span>}
      <span className={`kline-dca-metric-value ${returnClass(value)}`}>{loading ? "计算中…" : formatPercent(value)}</span>
    </span>
  </Tooltip>;
}
