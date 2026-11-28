import type { DcaEquityPoint, DcaTransaction } from "./api-types/dca";
import type { MarketDataPriceBar } from "./api-types/market-data";

/** 只匹配同一天的日 K；成交价按当日收盘价比例换到研究图的复权坐标。 */
export function indexDcaChartData(
  bars: readonly Pick<MarketDataPriceBar, "bar_time" | "close" | "adj_close">[],
  transactions: readonly DcaTransaction[],
  equity: readonly Pick<DcaEquityPoint, "date" | "profit" | "return_pct">[],
) {
  const barByDate = new Map(bars.map((bar, dataIndex) => [bar.bar_time.slice(0, 10), { bar, dataIndex }]));
  const trades = transactions.flatMap((row) => {
    const entry = barByDate.get(row.trade_date);
    if (!entry) return [];
    const close = entry.bar.adj_close ?? entry.bar.close;
    // 跳过计划没有成交价，定位到计划日的复权收盘价。
    if (row.status === "skipped") return Number.isFinite(close) && close > 0 ? [{ row, dataIndex: entry.dataIndex, anchorPrice: close }] : [];
    if (row.status !== "filled" || row.units <= 0 || row.execution_price == null || row.price <= 0) return [];
    // row.price 已恢复历史拆股单位；不能直接拿现存行情 Close 去除实际成交价。
    const anchorPrice = close * row.execution_price / row.price;
    return Number.isFinite(anchorPrice) && anchorPrice > 0 ? [{ row, dataIndex: entry.dataIndex, anchorPrice }] : [];
  });
  const profits = new Map<number, { date: string; profit: number; returnPct: number | null }>();
  for (const point of equity) {
    const entry = barByDate.get(point.date);
    if (!entry || !Number.isFinite(point.profit)) continue;
    const timestamp = Date.parse(entry.bar.bar_time.replace(" ", "T"));
    if (Number.isFinite(timestamp)) profits.set(timestamp, {
      date: point.date, profit: point.profit,
      returnPct: point.return_pct != null && Number.isFinite(point.return_pct) ? point.return_pct : null,
    });
  }
  return { trades, profits };
}

/** 收益率使用独立百分比刻度；缺失值断线，避免把无注资误画为 0% 或跨缺口连线。 */
export function buildDcaReturnPlot(samples: readonly { x: number; value: number | null }[], height: number) {
  const values = samples.flatMap((sample) => sample.value != null && Number.isFinite(sample.value) && Number.isFinite(sample.x) ? [sample.value] : []);
  if (!values.length || height <= 0) return null;
  let min = 0, max = 0;
  for (const value of values) { min = Math.min(min, value); max = Math.max(max, value); }
  if (min === max) { min = -1; max = 1; }
  const rawStep = (max - min) / 2;
  const magnitude = 10 ** Math.floor(Math.log10(rawStep));
  const step = [1, 2, 5, 10].find((factor) => factor * magnitude >= rawStep)! * magnitude;
  min = Math.floor(min / step) * step;
  max = Math.ceil(max / step) * step;
  const top = height * .42, bottom = height * .9;
  const toY = (value: number) => bottom - (value - min) / (max - min) * (bottom - top);
  const ticks = [max, (max + min) / 2, min].map((value) => ({ value, y: toY(value) }));
  let path = "", connected = false;
  const points: Array<{ x: number; y: number }> = [];
  for (const sample of samples) {
    if (sample.value == null || !Number.isFinite(sample.value) || !Number.isFinite(sample.x)) { connected = false; continue; }
    const point = { x: sample.x, y: toY(sample.value) };
    path += `${connected ? "L" : "M"}${point.x.toFixed(2)},${point.y.toFixed(2)} `;
    points.push(point);
    connected = true;
  }
  return { path: path.trim(), points, ticks };
}
