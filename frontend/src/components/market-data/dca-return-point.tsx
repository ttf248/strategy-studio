import type { DcaPerformancePoint } from "@/lib/api-types/dca";
import { formatNumber, formatPercent, returnClass } from "./dca-format";

export type ReturnPoint = { [K in "date" | "return_pct" | "profit" | "invested_amount"]?: DcaPerformancePoint[K] | null };

/** 收益率极值与同一天的盈亏绑定展示，不能替换成金额极值。 */
export function DcaReturnPoint({ point, currency, label, showPrincipal = false }: {
  point?: ReturnPoint | null; currency: string; label?: string; showPrincipal?: boolean;
}) {
  return <div className="dca-return-point" title={!point ? "该结果未保存收益极值" : undefined}>
    <div className="dca-performance-point-rate">{label && <span>{label}</span>}<b className={returnClass(point?.return_pct)}>{formatPercent(point?.return_pct)}</b></div>
    <div className="dca-performance-point-profit"><span>当时盈亏</span>{" "}<strong className={returnClass(point?.profit)}>{formatNumber(point?.profit)} <small>{currency}</small></strong></div>
    <small>{point?.date ? <time dateTime={point.date}>{point.date}</time> : "日期 —"}</small>
    {showPrincipal && <small>当时本金 {formatNumber(point?.invested_amount)} {currency}</small>}
  </div>;
}
