import type { DcaComparisonRequest } from "./api-types/dca";

export type DcaInvestmentMode = DcaComparisonRequest["investment_mode"];
export const DCA_INVESTMENT_MODES: { value: DcaInvestmentMode; label: string }[] = [
  { value: "amount", label: "定额金额 · 自动补资" },
  { value: "ideal_amount", label: "理想金额 · 小数份额" },
  { value: "quantity", label: "定额股数" },
];
export function investmentModeLabel(mode: DcaInvestmentMode) {
  return DCA_INVESTMENT_MODES.find(item => item.value === mode)!.label;
}
