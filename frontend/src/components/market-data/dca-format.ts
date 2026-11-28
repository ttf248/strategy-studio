import type { DcaStrategyResult } from "@/lib/api-types/dca";

export const DCA_LABELS: Record<DcaStrategyResult["strategy"], string> = {
  alipay: "支付宝均线",
  alipay_change: "支付宝涨跌幅",
  danjuan: "蛋卷智能定投",
  fixed: "常规定投",
};
export const DCA_STRATEGIES: DcaStrategyResult["strategy"][] = ["fixed", "alipay", "alipay_change", "danjuan"];
export function strategyLabel(strategy: DcaStrategyResult["strategy"], referenceSymbol = "510300.SS") {
  return strategy === "alipay" && referenceSymbol !== "510300.SS" ? "自定义均线" : DCA_LABELS[strategy];
}
export function signedNumber(value: number | null | undefined) {
  return value == null ? "—" : `${value > 0 ? "+" : ""}${formatNumber(value)}`;
}
export const DCA_DESCRIPTIONS: Record<DcaStrategyResult["strategy"], string> = {
  alipay: "均线偏离 · 支付宝分档规则（ETF 参考）",
  alipay_change: "持仓成本涨跌幅 · 支付宝分档规则",
  danjuan: "价值平均 · 场内交易适配",
  fixed: "每期固定所选基准",
};
const numberFormat = new Intl.NumberFormat("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
export function formatNumber(value: number | null | undefined) {
  return value == null || !Number.isFinite(value) ? "—" : numberFormat.format(value);
}
export function formatPercent(value: number | null | undefined) {
  return value == null || !Number.isFinite(value) ? "—" : `${formatNumber(value)}%`;
}
export function returnClass(value: number | null | undefined) {
  return value == null || value === 0 ? "" : value > 0 ? "is-profit" : "is-loss";
}

const quantityFormat = new Intl.NumberFormat("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 6 });
export function formatQuantity(value: number | null | undefined) {
  return value == null || !Number.isFinite(value) ? "—" : quantityFormat.format(value);
}
