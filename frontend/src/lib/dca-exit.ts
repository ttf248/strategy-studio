import type { DcaEquityPoint, DcaExitQuote } from "./api-types/dca";

export function exitQuotes(points: DcaEquityPoint[]): DcaExitQuote[] {
  return points.flatMap(point => point.exit_estimate ? [point.exit_estimate] : []);
}

export function firstExitAtTarget(quotes: DcaExitQuote[], target: number): DcaExitQuote | null {
  if (!Number.isFinite(target) || target < 0) return null;
  return quotes.find(quote => target === 0 ? quote.net_profit > 0 : quote.net_return_pct >= target) ?? null;
}

export function buildExitChart(quotes: DcaExitQuote[], target: number) {
  return { animation: false, tooltip: { trigger: "axis", confine: true },
    legend: { top: 0 }, grid: { left: 65, right: 20, top: 45, bottom: 50 },
    xAxis: { type: "category", data: quotes.map(quote => quote.date), boundaryGap: false },
    yAxis: { type: "value", name: "%", axisLabel: { formatter: "{value}%" } },
    dataZoom: [{ type: "inside" }, { type: "slider", height: 18, bottom: 0 }],
    series: [
      { name: "账面收益率", type: "line", showSymbol: quotes.length === 1, connectNulls: false,
        data: quotes.map(quote => quote.gross_profit / quote.invested_amount * 100),
        lineStyle: { color: "var(--series-slate)", type: "dashed" }, itemStyle: { color: "var(--series-slate)" } },
      { name: "扣退出成本后收益率", type: "line", showSymbol: quotes.length === 1, connectNulls: false,
        data: quotes.map(quote => quote.net_return_pct), lineStyle: { color: "var(--series-blue)" }, itemStyle: { color: "var(--series-blue)" },
        markLine: { silent: true, symbol: "none", data: [{ yAxis: 0, label: { formatter: "回本" } },
          ...(target > 0 ? [{ yAxis: target, label: { formatter: `目标 ${target}%` } }] : [])] } },
    ],
  };
}
