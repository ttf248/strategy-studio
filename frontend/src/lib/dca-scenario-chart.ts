import type { DcaDetailsResponse, DcaEquityPoint } from "./api-types/dca";
import type { MarketDataPriceBar } from "./api-types/market-data";
import type { ScenarioDetails } from "./dca-scenarios";
import { adjustedPriceBar } from "./research-prices";

/** 使用主图同一复权口径核对接缝，不能把首日收盘涨跌误当成起始价跳空。 */
export function scenarioPriceConnection(bars: MarketDataPriceBar[], valuationDate: string) {
  const index = bars.findIndex((bar) => bar.bar_time.slice(0, 10) > valuationDate);
  const previous = bars[index - 1];
  const next = bars[index];
  if (!previous || !next || previous.bar_time.slice(0, 10) !== valuationDate) return null;
  const close = adjustedPriceBar(previous).close;
  const open = adjustedPriceBar(next).open;
  return { index, close, open, nextDate: next.bar_time.slice(0, 10),
    connected: Number.isFinite(close) && Number.isFinite(open) && Math.abs(close - open) <= Math.max(1, Math.abs(close)) * 1e-8 };
}

/** 主图只拼接当前快照之后的完整模拟日线，不修改行情缓存或历史请求范围。 */
export function joinScenarioBars(history: MarketDataPriceBar[], detail: ScenarioDetails | null): MarketDataPriceBar[] {
  if (!detail) return history;
  const { valuation_date: date, price, symbol } = detail.context;
  const past = history.filter((bar) => bar.bar_time.slice(0, 10) <= date);
  const anchor = past.find((bar) => bar.bar_time.slice(0, 10) === date);
  // 延续主图的复权尺度；交易明细继续使用模拟的实际委托价格。
  const factor = anchor && price > 0 ? (anchor.adj_close ?? anchor.close) / price : 1;
  if (!anchor) past.push({ symbol, interval: "1d", bar_time: `${date} 00:00:00`, open: price,
    high: price, low: price, close: price, adj_close: price, volume: 0, source: "dca-valuation" });
  return [...past, ...detail.price_bars.filter((bar) => bar.bar_time.slice(0, 10) > date)
    .map((bar) => ({ ...bar, adj_close: bar.close * factor }))];
}

export function scenarioChartDetails(detail: ScenarioDetails | null, basis: "future" | "total"): DcaDetailsResponse | null {
  if (!detail) return null;
  const data = detail.details;
  const opening = data.opening_position!;
  const initialAssets = opening.market_value;
  const total = basis === "total";
  const openingPoint: DcaEquityPoint = {
    exit_estimate: null,
    date: opening.valuation_date, price: opening.price, contribution: 0, invested_amount: initialAssets,
    units: opening.units, market_value: opening.market_value, cash_balance: 0, total_assets: initialAssets,
    purchase_amount: 0, fee: 0, dividend_income: 0, daily_profit: 0, daily_return_pct: null,
    profit: total ? opening.profit : 0, return_pct: total ? opening.profit / (opening.cost) * 100 : 0,
    unit_nav: 1, drawdown_pct: 0, position_pct: initialAssets ? opening.market_value / initialAssets * 100 : 0,
  };
  return { ...data, equity_curve: [openingPoint, ...data.equity_curve.map((point) => total
    ? { ...point, profit: point.total_profit, return_pct: point.total_return_pct } : point)] };
}
