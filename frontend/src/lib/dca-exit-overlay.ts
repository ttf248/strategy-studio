import type { DcaDetailsResponse, DcaEquityPoint, DcaExitWindow } from "./api-types/dca";
import type { MarketDataPriceBar } from "./api-types/market-data";

export type ExitOverlayPoint = { dataIndex: number; date: string; quote: NonNullable<DcaEquityPoint["exit_estimate"]>;
  close: number; breakEven: number | null; state: "profit" | "flat" | "loss"; window: DcaExitWindow | null };

/** 卖出后须同时覆盖比例佣金与最低佣金；回本线为忽略分币舍入的参考价。 */
export function exitBreakEvenPrice(point: Pick<DcaEquityPoint, "units" | "cash_balance" | "invested_amount">,
  parameters: Pick<DcaDetailsResponse["parameters"], "fee_rate_bps" | "minimum_fee" | "slippage_bps">) {
  const { units, cash_balance: cash, invested_amount: invested } = point;
  const rate = parameters.fee_rate_bps / 10000, slip = parameters.slippage_bps / 10000;
  if (![units, cash, invested, rate, slip, parameters.minimum_fee].every(Number.isFinite) || units <= 0 || invested <= 0 || rate >= 1 || slip >= 1) return null;
  const required = invested - cash;
  return Math.max(0, required / (1 - rate), required + parameters.minimum_fee) / (units * (1 - slip));
}

export function indexExitOverlay(bars: readonly Pick<MarketDataPriceBar, "bar_time" | "close" | "adj_close">[], data: DcaDetailsResponse) {
  const byDate = new Map(bars.map((bar, dataIndex) => [bar.bar_time.slice(0, 10), { bar, dataIndex }]));
  const windows = data.account_history.exit_windows;
  let windowIndex = 0;
  return data.equity_curve.flatMap((point): ExitOverlayPoint[] => {
    const entry = byDate.get(point.date), quote = point.exit_estimate;
    if (!entry || !quote || !Number.isFinite(quote.net_profit) || point.price <= 0) return [];
    const close = entry.bar.adj_close ?? entry.bar.close;
    if (!Number.isFinite(close) || close <= 0) return [];
    while (windowIndex < windows.length && windows[windowIndex].end_date < point.date) windowIndex++;
    const window = windows[windowIndex];
    const rawBreakEven = exitBreakEvenPrice(point, data.parameters);
    return [{ dataIndex: entry.dataIndex, date: point.date, close,
      breakEven: rawBreakEven == null ? null : rawBreakEven * close / point.price, quote,
      state: quote.net_profit > 0 ? "profit" : quote.net_profit < 0 ? "loss" : "flat",
      window: window && window.start_date <= point.date && point.date <= window.end_date ? window : null }];
  });
}

export type ExitProjectedPoint = ExitOverlayPoint & { x: number; y: number | null; closeY: number };
export function exitOverlayGeometry(points: ExitProjectedPoint[], width: number, halfBar: number) {
  let path = "", previous: ExitProjectedPoint | null = null;
  const runs: { left: number; right: number; state: ExitOverlayPoint["state"]; points: ExitProjectedPoint[] }[] = [];
  for (const point of points) {
    if (!Number.isFinite(point.x)) continue;
    if (point.y != null && Number.isFinite(point.y)) {
      path += `${previous?.y != null && Number.isFinite(previous.y) && point.dataIndex === previous.dataIndex + 1 ? "L" : "M"}${point.x.toFixed(2)},${point.y.toFixed(2)} `;
    }
    const left = Math.max(0, point.x - halfBar), right = Math.min(width, point.x + halfBar);
    if (right > left) {
      const last = runs.at(-1);
      if (last && last.state === point.state && previous && point.dataIndex === previous.dataIndex + 1) {
        last.right = right; last.points.push(point);
      } else runs.push({ left, right, state: point.state, points: [point] });
    }
    previous = point;
  }
  return { path: path.trim(), runs };
}

/** 净收益率使用独立百分比尺度，保留零线；缺失估值和行情缺口不连线。 */
export function exitReturnGeometry(points: readonly ExitProjectedPoint[], width: number, height: number) {
  const visible = points.filter(point => point.x >= 0 && point.x <= width && Number.isFinite(point.quote.net_return_pct));
  if (!visible.length || width <= 0 || height <= 24) return null;
  const peak = visible.reduce((best, point) => point.quote.net_return_pct > best.quote.net_return_pct ? point : best);
  const trough = visible.reduce((best, point) => point.quote.net_return_pct < best.quote.net_return_pct ? point : best);
  const min = Math.min(0, trough.quote.net_return_pct), max = Math.max(0, peak.quote.net_return_pct);
  const padding = Math.max(.1, (max - min) * .1);
  const lower = min - padding, upper = max + padding;
  const y = (value: number) => 12 + (upper - value) / (upper - lower) * (height - 24);
  const zeroY = y(0);
  const samples = points.filter(point => Number.isFinite(point.x)).map(point => ({ ...point,
    returnY: Number.isFinite(point.quote.net_return_pct) ? y(point.quote.net_return_pct) : NaN }));
  let line = "", area = "", group: typeof samples = [];
  const flush = () => {
    if (!group.length) return;
    const path = group.map((point, index) => `${index ? "L" : "M"}${point.x.toFixed(2)},${point.returnY.toFixed(2)}`).join(" ");
    line += `${path} `;
    area += `${path} L${group.at(-1)!.x.toFixed(2)},${zeroY.toFixed(2)} L${group[0].x.toFixed(2)},${zeroY.toFixed(2)} Z `;
    group = [];
  };
  for (const point of samples) {
    if (!Number.isFinite(point.returnY)) { flush(); continue; }
    if (group.length && point.dataIndex !== group.at(-1)!.dataIndex + 1) flush();
    group.push(point);
  }
  flush();
  return { line: line.trim(), area: area.trim(), zeroY, peak, trough, y };
}
