"use client";

import { Select, Tooltip } from "antd";
import { useEffect, useState } from "react";
import type { MarketDataInstrument, PeriodComparison, PeriodReturn } from "@/lib/api-types/market-data";
import { useApiResource } from "@/lib/api-resource";
import type { KlineVisibleDateRange } from "@/lib/kline-chart-model";

export function formatPercentagePoints(value: number | null | undefined): string {
  return value == null ? "—" : `${value > 0 ? "+" : ""}${value.toFixed(2)} 个百分点`;
}

function returnDetail(leg: PeriodReturn | undefined): string {
  if (!leg) return "等待当前 K 线可视日期范围。";
  return leg.reason ?? `${leg.symbol} · 实际交易日：${leg.first_bar_date} 至 ${leg.last_bar_date}。复权收盘价：${leg.start_price} → ${leg.end_price}。收益＝（期末价 ÷ 期初价－1）×100%，不计交易费用。`;
}

export function PeriodComparisonPanel({ symbol, benchmarkSymbol, onBenchmarkChange, range, enabled }: {
  symbol: string; benchmarkSymbol: string; onBenchmarkChange: (symbol: string) => void;
  range: KlineVisibleDateRange | null; enabled: boolean;
}) {
  const [search, setSearch] = useState("");
  const [settledSearch, setSettledSearch] = useState("");
  const [searchOpen, setSearchOpen] = useState(false);
  useEffect(() => {
    const timer = window.setTimeout(() => setSettledSearch(search), 220);
    return () => window.clearTimeout(timer);
  }, [search]);
  const searchPath = `/api/market-data/instruments/search?q=${encodeURIComponent(settledSearch)}&limit=50`;
  const instruments = useApiResource<MarketDataInstrument[]>(searchPath, searchPath, { enabled: enabled && searchOpen });
  const options = (instruments.data ?? []).filter((item) => item.intervals.includes("1d"))
    .map((item) => ({ value: item.symbol, label: `${item.name || item.symbol} · ${item.symbol}` }));
  if (!options.some((item) => item.value === benchmarkSymbol)) {
    options.unshift({ value: benchmarkSymbol, label: benchmarkSymbol === "510300.SS" ? "沪深300ETF · 510300.SS" : benchmarkSymbol });
  }
  const start = range?.startDate.slice(0, 10) ?? "";
  const end = range?.endDate.slice(0, 10) ?? "";
  const path = `/api/market-data/period-comparison?symbol=${encodeURIComponent(symbol)}&benchmark_symbol=${encodeURIComponent(benchmarkSymbol)}&start_date=${start}&end_date=${end}`;
  const [settledPath, setSettledPath] = useState("");
  useEffect(() => {
    const timer = window.setTimeout(() => setSettledPath(path), 220);
    return () => window.clearTimeout(timer);
  }, [path]);
  const updating = path !== settledPath;
  const resource = useApiResource<PeriodComparison>(path, path, { enabled: enabled && Boolean(range && symbol) && !updating });
  const loading = Boolean(range) && (updating || resource.loading);
  const data = enabled && range && !loading && !resource.error ? resource.data : null;
  const error = resource.error;
  const cells = [
    { label: "合约持有收益", value: data?.asset.return_pct, tip: returnDetail(data?.asset) },
    { label: "基准持有收益", value: data?.benchmark.return_pct, tip: returnDetail(data?.benchmark) },
    { label: "超额收益", value: data?.excess_return_pp, tip: data?.reason ?? (data ? `合约持有收益 − 基准持有收益：${data.asset.return_pct}% − ${data.benchmark.return_pct}% = ${formatPercentagePoints(data.excess_return_pp)}。双方使用相同起止交易日，不做汇率换算。` : "等待区间收益。") },
  ];
  return (
    <section className="kline-period-comparison" aria-label="可视区间表现" aria-busy={loading}>
      <header><strong>可视区间表现</strong><span>{range ? `${start} 至 ${end}` : "等待图表范围"}</span></header>
      <div className="kline-benchmark-picker">
        <span>比较基准</span>
        <Select size="small" aria-label="比较基准" value={benchmarkSymbol} options={options} showSearch={{ filterOption: false, onSearch: setSearch }}
          onOpenChange={setSearchOpen} onChange={onBenchmarkChange} loading={instruments.loading}
          notFoundContent={instruments.error ?? "没有已入库的日线合约"} />
      </div>
      <div className="kline-period-metrics" aria-live="polite">
        {cells.map((cell, index) => (
          <Tooltip key={cell.label} title={loading ? "正在计算当前可视区间收益。" : error ?? cell.tip} trigger={["hover", "focus"]}>
            <div className="kline-period-metric" role="group" aria-label={cell.label} tabIndex={0}>
              <span>{cell.label}</span>
              <strong className={cell.value == null || cell.value === 0 ? "" : cell.value > 0 ? "up-value" : "down-value"}>
                {loading ? "计算中…" : cell.value == null ? "—" : index === 2 ? <>
                  {`${cell.value > 0 ? "+" : ""}${cell.value.toFixed(2)}`}<span className="kline-period-unit" aria-label="个百分点">pp</span>
                </> : `${cell.value > 0 ? "+" : ""}${cell.value.toFixed(2)}%`}
              </strong>
            </div>
          </Tooltip>
        ))}
      </div>
      <small>复权日线 · 同日起止 · 超额以百分点计</small>
    </section>
  );
}
