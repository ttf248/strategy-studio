"use client";

import { useEffect, useId, useState } from "react";
import { Alert, Button, Input, Checkbox, Collapse, InputNumber, Popover, Segmented, Select, Switch, Table } from "antd";
import { DeleteOutlined, DownloadOutlined, PlusOutlined } from "@ant-design/icons";
import { apiFetch } from "@/lib/api";
import { ThemedECharts } from "@/components/themed-echarts";
import { DcaRiskMetricsGrid } from "@/components/market-data/dca-risk-metrics-card";
import { formatNumber, formatPercent, returnClass, signedNumber } from "@/components/market-data/dca-format";
import { poolDates } from "@/lib/dca-pools";
import type { DcaScheduleFields } from "@/lib/dca-schedule";
import { DcaSchedulePicker } from "@/components/dca/dca-schedule-picker";
import { DcaDateRangePicker } from "@/components/dca/dca-config-composer";
import { InstrumentAutocomplete } from "@/components/instrument-autocomplete";
import { usePoolResource } from "@/hooks/use-dca-pools";
import type { SymbolPoolDetail, SymbolPoolOptions } from "@/lib/api-types/market-data";
import { cleanPortfolioAllocations, deletePortfolioPreset, equalizeWeights, loadPortfolioPresets, loadRecentPortfolios, rememberPortfolio,
  savePortfolioPreset, type SavedPortfolioPreset } from "./dca-portfolio-presets";
import {
  PORTFOLIO_PRESETS,
  REBALANCE_MODE_LABELS,
  buildPortfolioEquityChart,
  buildPortfolioMarkdown,
  type PortfolioAllocation, type PortfolioBacktestRequest,
  type PortfolioBacktestResponse,
  type PortfolioRebalanceMode,
} from "@/lib/dca-portfolio";
import { downloadTextFile } from "@/lib/dca-export";

const weightColors = ["blue", "amber", "purple", "teal", "slate", "pink"];
function assetCurrency(symbol: string, exchange?: string) {
  const code = symbol.trim().toUpperCase();
  if (/\.(SS|SZ|BJ)$/.test(code) || /^(SHH|SHZ|SSE|SZSE|BSE)$/i.test(exchange ?? "")) return "CNY";
  if (/\.HK$/.test(code) || /^(HKG|HKEX)$/i.test(exchange ?? "")) return "HKD";
  if (/\.T$/.test(code)) return "JPY";
  if (/\.L$/.test(code)) return "GBP";
  if (/^[A-Z][A-Z0-9-]*$/.test(code) || /^(NMS|NGM|NYQ|NCM|ASE|NYSE|NASDAQ)$/i.test(exchange ?? "")) return "USD";
  return "";
}

export function DcaPortfolioView({ active }: { active: boolean }) {
  const instrumentId = useId();
  const [allocations, setAllocations] = useState<PortfolioAllocation[]>(() => structuredClone(PORTFOLIO_PRESETS[0].allocations));
  const [dates, setDates] = useState(() => poolDates(new Date(), 36));
  const [datePreset, setDatePreset] = useState("36");
  const [baseAmount, setBaseAmount] = useState(3000);
  const [schedule, setSchedule] = useState<DcaScheduleFields>({ frequency: "monthly", weekdays: [3], month_day: 1 });
  const [rebalanceMode, setRebalanceMode] = useState<PortfolioRebalanceMode>("quarterly");
  const [driftPct, setDriftPct] = useState(5);
  const [reinvestDividends, setReinvestDividends] = useState(true);
  const [feeBps, setFeeBps] = useState(3);
  const [slippageBps, setSlippageBps] = useState(0);
  const [rfRate, setRfRate] = useState(0);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [response, setResponse] = useState<{ result: PortfolioBacktestResponse; request: PortfolioBacktestRequest }>();
  const result = response?.result;
  const [presets, setPresets] = useState<SavedPortfolioPreset[]>([]);
  const [recent, setRecent] = useState<PortfolioBacktestRequest[]>([]);
  const [name, setName] = useState("");
  const [importOpen, setImportOpen] = useState(false);
  const [poolKey, setPoolKey] = useState<string>();
  const [selectedMembers, setSelectedMembers] = useState<string[]>([]);
  const [exchanges, setExchanges] = useState<Record<string, string>>({});
  const [chartMode, setChartMode] = useState("assets");
  const pools = usePoolResource<SymbolPoolOptions>(importOpen ? "/api/symbol-pools" : null, 0, 0, active);
  const pool = usePoolResource<SymbolPoolDetail>(importOpen && poolKey ? `/api/symbol-pools/${encodeURIComponent(poolKey)}` : null, 0, 0, active);

  function applyPreset(preset: Omit<SavedPortfolioPreset, "id" | "name">) {
    setAllocations(structuredClone(preset.allocations));
    if (preset.base_amount != null) setBaseAmount(preset.base_amount);
    if (preset.schedule) setSchedule(preset.schedule);
    if (preset.rebalance_mode) setRebalanceMode(preset.rebalance_mode);
    if (preset.rebalance_drift_pct != null) setDriftPct(preset.rebalance_drift_pct);
  }
  function applyRecent(request: PortfolioBacktestRequest) {
    applyPreset({ ...request, schedule: { frequency: request.frequency, weekdays: request.weekdays, month_day: request.month_day } });
    setDates({ start: request.start_date, end: request.end_date });
    setDatePreset("custom");
    setReinvestDividends(request.reinvest_dividends);
    setFeeBps(request.fee_rate_bps);
    setSlippageBps(request.slippage_bps);
    setRfRate(request.risk_free_rate_pct);
  }
  useEffect(() => {
    if (!active) return;
    const frame = requestAnimationFrame(() => { setPresets(loadPortfolioPresets()); setRecent(loadRecentPortfolios()); });
    return () => cancelAnimationFrame(frame);
  }, [active]);
  function importMembers(symbols: string[]) {
    const entries = cleanPortfolioAllocations(symbols.map(symbol => ({ symbol, weight: 1 })));
    if (entries.length < 2) return;
    setAllocations(entries);
    setExchanges(previous => ({ ...previous, ...Object.fromEntries((pool.data?.members ?? []).map(member => [member.symbol, member.exchange])) }));
    setImportOpen(false);
  }

  const totalWeight = allocations.reduce((sum, item) => sum + (Number.isFinite(item.weight) ? item.weight : 0), 0);
  const cleanedAllocations = cleanPortfolioAllocations(allocations);
  const symbols = allocations.map(item => item.symbol.trim().toUpperCase());
  const duplicate = (symbol: string) => Boolean(symbol) && symbols.filter(item => item === symbol).length > 1;
  const validAssets = cleanedAllocations.length >= 2 && cleanedAllocations.length === allocations.length;
  const canRun = validAssets && dates.start && dates.end && dates.start <= dates.end && dates.end <= poolDates().end
    && schedule.weekdays.length > 0 && Number.isInteger(schedule.month_day) && schedule.month_day >= 1 && schedule.month_day <= 31;
  const currencies = new Set(symbols.map(symbol => assetCurrency(symbol, exchanges[symbol])).filter(Boolean));
  const request: PortfolioBacktestRequest = { allocations: cleanedAllocations, start_date: dates.start, end_date: dates.end,
    base_amount: baseAmount, ...schedule, rebalance_mode: rebalanceMode, rebalance_drift_pct: driftPct, reinvest_dividends: reinvestDividends,
    fee_rate_bps: feeBps, slippage_bps: slippageBps, risk_free_rate_pct: rfRate };

  async function runBacktest() {
    setLoading(true);
    setError(null);
    try {
      const data = await apiFetch<PortfolioBacktestResponse>("/api/dca-pools/portfolio-backtest", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        retries: 0,
        body: JSON.stringify(request),
      });
      setResponse({ result: data, request });
      setRecent(rememberPortfolio(request));
    } catch (e) {
      setError(e instanceof Error ? e.message : "组合定投回测失败");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="dca-portfolio-workspace" aria-label="多标的组合定投回测">
      <section className="dca-portfolio-config">
        <div className="dca-portfolio-presets">
          <span>快捷经典组合：</span>
          {PORTFOLIO_PRESETS.map((preset) => (
            <Button key={preset.label} size="small" onClick={() => applyPreset(preset)}>
              {preset.label}
            </Button>
          ))}
          <Popover trigger="click" content={<div className="dca-feature-fields">
            {presets.length === 0 && <span>暂无自定义组合</span>}
            {presets.map(preset => <div className="dca-weekday-pills" key={preset.id}>
              <Button size="small" onClick={() => applyPreset(preset)}>{preset.name}</Button>
              <Button size="small" aria-label={`删除组合 ${preset.name}`} onClick={() => setPresets(deletePortfolioPreset(preset.id))}>删除</Button>
            </div>)}
            {recent.map((item, index) => <Button size="small" key={index} onClick={() => applyRecent(item)}>
              {item.allocations.map(asset => asset.symbol).join(" / ")} · {item.start_date} 至 {item.end_date}
            </Button>)}
          </div>}><Button size="small">我的组合与近期配置</Button></Popover>
          <Popover trigger="click" content={<div className="dca-weekday-pills">
            <Input size="small" aria-label="组合方案名称" value={name} maxLength={32} onChange={event => setName(event.target.value)} />
            <Button size="small" disabled={!name.trim() || !validAssets} onClick={() => {
              setPresets(savePortfolioPreset({ name, allocations, base_amount: baseAmount, schedule, rebalance_mode: rebalanceMode, rebalance_drift_pct: driftPct }));
              setName("");
            }}>保存</Button>
          </div>}><Button size="small" disabled={!validAssets}>存为组合</Button></Popover>
        </div>

        <div className="dca-weekday-pills">
          <Button size="small" onClick={() => setAllocations(equalizeWeights(allocations))}>一键等权</Button>
          <Popover trigger="click" open={importOpen} onOpenChange={setImportOpen}
            content={<div className="dca-portfolio-import">
              <Select aria-label="导入股票池" placeholder="选择股票池" value={poolKey}
                onChange={key => { setPoolKey(key); setSelectedMembers([]); }}
                options={(pools.data?.items ?? []).map(item => ({ value: item.key, label: item.label }))} />
              {(pool.error || pools.error) && <Alert type="error" title={pool.error ?? pools.error} />}
              <div className="dca-portfolio-import-members">{pool.data?.members.map(member => <Checkbox key={member.symbol}
                checked={selectedMembers.includes(member.symbol)} disabled={selectedMembers.length >= 10 && !selectedMembers.includes(member.symbol)}
                onChange={event => setSelectedMembers(current => event.target.checked ? [...current, member.symbol] : current.filter(symbol => symbol !== member.symbol))}>
                {member.symbol} · {member.name}
              </Checkbox>)}</div>
              <div className="dca-weekday-pills">
                <Button disabled={(pool.data?.members.length ?? 0) < 2} onClick={() => importMembers(pool.data!.members.slice(0, 5).map(member => member.symbol))}>导入前 5 只等权</Button>
                <Button type="primary" disabled={selectedMembers.length < 2} onClick={() => importMembers(selectedMembers)}>导入所选（{selectedMembers.length}）</Button>
              </div>
            </div>}><Button size="small">从股票池导入</Button></Popover>
        </div>
        <div className="dca-portfolio-assets-editor">
          {allocations.map((item, idx) => (
            <div key={idx} className="dca-portfolio-asset-row">
              <div>
                <label className="dca-portfolio-symbol-label" htmlFor={`${instrumentId}-${idx}`}>标的 {idx + 1} 代码</label>
                <InstrumentAutocomplete id={`${instrumentId}-${idx}`} lookupLocal allowRemoteLookup={false}
                  allowCreateFallback={false} enableChartLink={false} value={item.symbol} aria-invalid={duplicate(symbols[idx])}
                  placeholder="搜索标的名称或代码" onChange={symbol => setAllocations(previous => previous.map((row, i) => i === idx ? { ...row, symbol } : row))}
                  onSelect={selected => {
                    setAllocations(previous => previous.map((row, i) => i === idx ? { ...row, symbol: selected.symbol } : row));
                    setExchanges(previous => ({ ...previous, [selected.symbol]: selected.exchange }));
                  }} />
              </div>
              <InputNumber
                size="small"
                aria-label={`标的 ${idx + 1} 权重`}
                min={0}
                max={1000}
                value={item.weight}
                onChange={(v) =>
                  setAllocations((prev) => prev.map((row, i) => (i === idx ? { ...row, weight: v ?? 0 } : row)))
                }
              />
              <span className="dca-portfolio-weight-pct">
                {totalWeight > 0 ? `${((item.weight / totalWeight) * 100).toFixed(1)}%` : "0%"}
              </span>
              <Button
                size="small"
                type="text"
                danger
                icon={<DeleteOutlined />}
                disabled={allocations.length <= 2}
                aria-label={`移除标的 ${idx + 1}`}
                onClick={() => setAllocations((prev) => prev.filter((_, i) => i !== idx))}
              />
            </div>
          ))}
          {allocations.length < 10 && (
            <Button size="small" icon={<PlusOutlined />} onClick={() => setAllocations((prev) => [...prev, { symbol: "", weight: 20 }])}>
              添加标的（最多 10 只）
            </Button>
          )}
        </div>

        {symbols.some(duplicate) && <Alert type="error" showIcon title="成分标的不能重复。" />}
        {currencies.size > 1 && <Alert type="warning" showIcon title={`组合含多种币种（${[...currencies].join(" / ")}），模拟按原币数值计算，请留意汇率敞口。`} />}
        {totalWeight > 0 && <div className="dca-portfolio-weight-bar" aria-label="目标权重分布">{allocations.map((item, index) =>
          <span key={index} style={{ width: `${item.weight / totalWeight * 100}%`, background: `var(--series-${weightColors[index % weightColors.length]})` }}
            title={`${item.symbol || `标的 ${index + 1}`} ${(item.weight / totalWeight * 100).toFixed(1)}%`} />)}</div>}
        <DcaDateRangePicker portfolio value={{ startDate: dates.start, endDate: dates.end, preset: datePreset }}
          onChange={next => { setDates({ start: next.startDate, end: next.endDate }); setDatePreset(next.preset); }} />
        <DcaSchedulePicker value={schedule} onChange={setSchedule} />
        <div className="dca-portfolio-params-grid">
          <label>
            每期组合总投入
            <InputNumber size="small" min={1} max={1e9} value={baseAmount} onChange={(v) => setBaseAmount(v ?? 3000)} />
          </label>
          <label>
            再平衡策略
            <Select
              size="small"
              aria-label="再平衡策略"
              value={rebalanceMode}
              onChange={(v) => setRebalanceMode(v as PortfolioRebalanceMode)}
              options={Object.entries(REBALANCE_MODE_LABELS).map(([value, label]) => ({ value, label }))}
            />
          </label>
          {rebalanceMode === "drift" && (
            <label>
              偏离度阈值（%）
              <InputNumber size="small" min={0.5} max={50} step={0.5} value={driftPct} onChange={(v) => setDriftPct(v ?? 5)} />
            </label>
          )}
        </div>
        <Collapse ghost items={[{ key: "fees", label: "费用与分红", children: <div className="dca-portfolio-params-grid">
          <label>费率（bp）<InputNumber size="small" min={0} max={1000} value={feeBps} onChange={v => setFeeBps(v ?? 0)} /></label>
          <label>滑点（bp）<InputNumber size="small" min={0} max={1000} value={slippageBps} onChange={v => setSlippageBps(v ?? 0)} /></label>
          <label>无风险利率 Rf（%）<InputNumber size="small" min={0} max={20} step={0.25} value={rfRate} onChange={v => setRfRate(v ?? 0)} /></label>
          <label><span>红利再投资（DRIP）</span><Switch size="small" aria-label="红利再投资" checked={reinvestDividends} onChange={setReinvestDividends} /></label>
        </div> }]} />

        <div className="dca-rolling-actions">
          <Button type="primary" loading={loading} disabled={!canRun} onClick={() => void runBacktest()}>
            运行组合历史定投回测
          </Button>
          {result && (
            <Button
              icon={<DownloadOutlined />}
              onClick={() => downloadTextFile("dca-portfolio-report.md", buildPortfolioMarkdown(result, response.request.rebalance_mode), "text/markdown;charset=utf-8")}
            >
              导出组合报告 MD
            </Button>
          )}
        </div>
        {error && <Alert type="error" showIcon title={error} />}
      </section>

      {result && (
        <section className="dca-portfolio-results" aria-label="组合定投回测结果">
          <p className="kline-dca-note">
            重叠历史区间：{result.data_start_date} 至 {result.valuation_date}（{result.trading_days} 个交易日） · 累计定投 {result.buy_count} 次 · 触发再平衡 {result.rebalance_count} 次
          </p>
          <dl className="kline-dca-primary-metrics">
            <div><dt>组合期末盈亏</dt><dd className={returnClass(result.profit)}>{signedNumber(result.profit)} <small>{formatPercent(result.return_pct)}</small></dd></div>
            <div><dt>累计投入 / 期末资产</dt><dd>{formatNumber(result.invested_amount)} / {formatNumber(result.final_value)}</dd></div>
            <div><dt>资金加权年化 (XIRR)</dt><dd className={returnClass(result.xirr_pct)}>{formatPercent(result.xirr_pct)}</dd></div>
            <div><dt>组合最大净值回撤</dt><dd className="down-value">{formatPercent(result.max_drawdown_pct)}</dd></div>
          </dl>

          <section className="dca-recovery-card" aria-label="组合分散化收益">
            <header className="dca-risk-section-head">
              <h4>跨资产相关性分散化效果</h4>
              <span>分散化比率 &gt; 1 表示组合波动显著低于单资产加权平均波动</span>
            </header>
            <dl className="dca-risk-grid">
              <div><dt>单资产加权平均波动率</dt><dd>{formatPercent(result.diversification.weighted_avg_volatility_pct)}</dd></div>
              <div><dt>组合实际年化波动率</dt><dd>{formatPercent(result.diversification.portfolio_volatility_pct)}</dd></div>
              <div><dt>分散化降低波动</dt><dd className="up-value">{formatPercent(result.diversification.volatility_reduction_pct)}</dd></div>
              <div><dt>分散化比率 (DR)</dt><dd>{result.diversification.diversification_ratio?.toFixed(2) ?? "—"}</dd></div>
            </dl>
          </section>

          <DcaRiskMetricsGrid metrics={result.risk_metrics} riskFreeRatePct={response.request.risk_free_rate_pct} title="组合波动率与风险调整收益" />

          <section className="dca-rolling-section">
            <Segmented aria-label="组合曲线" value={chartMode} onChange={setChartMode}
              options={[{ value: "assets", label: "资产与投入" }, { value: "returns", label: "组合收益率与成分收益率" }]} />
            <ThemedECharts style={{ height: 300 }} option={chartMode === "assets" ? buildPortfolioEquityChart(result) : {
              tooltip: { trigger: "axis" }, legend: { type: "scroll" }, grid: { top: 40, bottom: 35, left: 55, right: 20 },
              xAxis: { type: "category", data: result.equity_curve.map(point => point.date) },
              yAxis: { type: "value", axisLabel: { formatter: "{value}%" } },
              series: [{ name: "组合收益率", type: "line", showSymbol: false, data: result.equity_curve.map(point => point.return_pct) },
                ...result.assets.map(asset => ({ name: `${asset.symbol} 期末`, type: "scatter", symbolSize: 10,
                  data: result.equity_curve.map((_, index) => index === result.equity_curve.length - 1 ? asset.standalone_return_pct : null) }))],
            }} notMerge />
          </section>

          <section className="dca-rolling-section">
            <h3>组合成分资产归因</h3>
            <Table
              rowKey="symbol"
              size="small"
              pagination={false}
              scroll={{ x: 820 }}
              dataSource={result.assets}
              columns={[
                { title: "代码", dataIndex: "symbol" },
                { title: "名称", dataIndex: "name" },
                { title: "币种", dataIndex: "currency" },
                { title: "目标 / 期末权重", width: 150, render: (_, asset) => <div className="dca-portfolio-weight-comparison">
                  {[["目标", asset.target_weight_pct, "blue"], ["期末", asset.final_weight_pct, "teal"]].map(([label, weight, color]) =>
                    <div key={label}><span>{label} {formatPercent(Number(weight))}</span>
                      <i style={{ width: `${Math.min(100, Math.max(0, Number(weight)))}%`, background: `var(--series-${color})` }} /></div>)}
                </div> },
                { title: "累计分配", dataIndex: "invested_amount", align: "right", render: formatNumber },
                { title: "期末市值", dataIndex: "final_value", align: "right", render: formatNumber },
                { title: "单资产定投收益率", dataIndex: "standalone_return_pct", align: "right", render: (v) => <span className={returnClass(v)}>{formatPercent(v)}</span> },
                { title: "单资产年化波动", dataIndex: "annualized_volatility_pct", align: "right", render: formatPercent },
              ]}
            />
          </section>

          <section className="dca-rolling-section">
            <h3>资产日收益率相关性矩阵</h3>
            <div className="dca-rolling-table-scroll">
              <table className="data-table dca-corr-matrix">
                <thead>
                  <tr>
                    <th>标的</th>
                    {result.correlation.symbols.map((sym) => <th key={sym}>{sym}</th>)}
                  </tr>
                </thead>
                <tbody>
                  {result.correlation.symbols.map((sym, i) => (
                    <tr key={sym}>
                      <td>{sym}</td>
                      {result.correlation.matrix[i].map((val, j) => (
                        <td key={j} data-correlation={i === j ? "diagonal" : val == null ? undefined : val >= .7 ? "high" : val >= .3 ? "medium" : "low"}>
                          {val == null ? "—" : val.toFixed(2)}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>

          {result.rebalance_events.length > 0 && (
            <section className="dca-rolling-section">
              <h3>再平衡记录（{result.rebalance_events.length} 次）</h3>
              <Table
                rowKey="date"
                size="small"
                pagination={{ pageSize: 8, hideOnSinglePage: true }}
                scroll={{ x: 680 }}
                dataSource={result.rebalance_events}
                columns={[
                  { title: "再平衡日期", dataIndex: "date", width: 110 },
                  { title: "触发前最大偏离", dataIndex: "max_drift_pct_before", align: "right", render: formatPercent },
                  { title: "单边调仓成交额", dataIndex: "turnover", align: "right", render: formatNumber },
                  { title: "调仓费用", dataIndex: "fee", align: "right", render: formatNumber },
                  {
                    title: "调仓前权重",
                    render: (_, r) => Object.entries(r.weights_before).map(([k, v]) => `${k} ${v.toFixed(1)}%`).join(" · "),
                  },
                ]}
              />
            </section>
          )}
        </section>
      )}
    </div>
  );
}
