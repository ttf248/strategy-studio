import type { AxisCreateTicksParams, AxisTick } from "klinecharts";

type PriceBar = { open: number; high: number; low: number; close: number };
const priceFormatters = new Map<number, Intl.NumberFormat>();

/**
 * 行情暂无最小报价单位元数据，按收盘报价推断精度，容忍 Float32 尾差。
 * 取 95% 分位以避免少数历史异常值撑宽整条价格轴，最新收盘精度作为下限。
 */
export function resolveKlinePricePrecision(bars: readonly PriceBar[]): number {
  const precisions: number[] = [];
  for (const bar of bars) {
    const value = bar.close;
    if (!Number.isFinite(value)) continue;
    const tolerance = Math.max(Math.abs(value) * 1e-7, 1e-12);
    let digits = 2;
    while (digits < 8 && Math.abs(value - Number(value.toFixed(digits))) > tolerance) digits += 1;
    precisions.push(digits);
  }
  if (!precisions.length) return 2;
  const latestPrecision = precisions[precisions.length - 1];
  precisions.sort((a, b) => a - b);
  return Math.max(latestPrecision, precisions[Math.ceil(precisions.length * .95) - 1]);
}

export function formatKlinePrice(value: number | null | undefined, precision: number): string {
  if (value == null || !Number.isFinite(value)) return "—";
  let formatter = priceFormatters.get(precision);
  if (!formatter) {
    formatter = new Intl.NumberFormat("en-US", { minimumFractionDigits: precision, maximumFractionDigits: precision });
    priceFormatters.set(precision, formatter);
  }
  // 避免四舍五入后的 -0.00。
  return formatter.format(Number(value.toFixed(precision)) || 0);
}

/** 成交量、收益金额使用 K/M/B/T；价格轴始终显示完整价格。 */
export function formatKlineMagnitude(raw: string | number): string {
  const value = typeof raw === "string" && !raw.trim() ? NaN : Number(raw);
  if (!Number.isFinite(value)) return "—";
  const units = ["", "K", "M", "B", "T"];
  let unit = 0;
  let scaled = Math.abs(value);
  while (scaled >= 1000 && unit < units.length - 1) { scaled /= 1000; unit += 1; }
  if (Number(scaled.toFixed(2)) >= 1000 && unit < units.length - 1) { scaled /= 1000; unit += 1; }
  const digits = unit === 0 && scaled > 0 && scaled < .01 ? 8 : 2;
  const rounded = Number((scaled * Math.sign(value)).toFixed(digits)) || 0;
  return `${rounded.toLocaleString("en-US", { maximumFractionDigits: digits })}${units[unit]}`;
}

/** 沿用图表的真实价格刻度，只调整标签密度和最新价标签附近的避让。 */
export function createKlinePriceTicks(
  { defaultTicks, range, bounding }: AxisCreateTicksParams,
  precision: number,
  lastPrice: number | undefined,
): AxisTick[] {
  const lastY = lastPrice != null && Number.isFinite(lastPrice) && range.range > 0
    ? Math.round(Math.max(bounding.height * .05,
      Math.min((range.to - lastPrice) / range.range * bounding.height, bounding.height * .98)))
    : null;
  const ticks: AxisTick[] = [];
  for (const tick of [...defaultTicks].sort((a, b) => a.coord - b.coord)) {
    if (lastY != null && Math.abs(tick.coord - lastY) < 20) continue;
    if (ticks.length && tick.coord - ticks[ticks.length - 1].coord < 48) continue;
    const text = formatKlinePrice(Number(tick.value), precision);
    if (text === "—" || ticks.some((item) => item.text === text)) continue;
    ticks.push({ ...tick, text });
  }
  return ticks;
}
