/** Keep research candles and signal markers on the same adjusted price basis. */
export function adjustedPriceBar<T extends {
  open: number; high: number; low: number; close: number; adj_close?: number | null;
}>(bar: T): T {
  const close = bar.adj_close ?? bar.close;
  const factor = bar.close > 0 ? close / bar.close : 1;
  return { ...bar, open: bar.open * factor, high: bar.high * factor, low: bar.low * factor, close };
}
