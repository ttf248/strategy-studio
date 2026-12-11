"use client";
import { useEffect, useId, useMemo, useState } from "react";
import { Popover } from "antd";
import { ActionType, DomPosition, type Chart } from "klinecharts";
import type { DcaDetailsResponse } from "@/lib/api-types/dca";
import type { MarketDataPriceBar } from "@/lib/api-types/market-data";
import type { DcaWorkspace } from "@/hooks/use-dca-workspace";
import { exitOverlayGeometry, exitReturnGeometry, indexExitOverlay, type ExitOverlayPoint, type ExitProjectedPoint } from "@/lib/dca-exit-overlay";
import type { KlinePaneBounds } from "@/lib/kline-geometry";
import { formatNumber, formatPercent, strategyLabel } from "./dca-format";

const EMPTY: ExitOverlayPoint[] = [];

function ExitReturnCurve({ points, width, height, selected }: {
  points: ExitProjectedPoint[]; width: number; height: number; selected?: ExitOverlayPoint;
}) {
  const id = useId();
  const plot = useMemo(() => exitReturnGeometry(points, width, height), [points, width, height]);
  if (!plot) return null;
  const active = selected && points.find(point => point.date === selected.date && point.x >= 0 && point.x <= width && Number.isFinite(point.quote.net_return_pct));
  return <div className="kline-exit-return" style={{ height }} data-testid="kline-exit-return-curve" data-kline-hover-source="dca-exit">
    <svg width={width} height={height} role="img" aria-label="扣退出成本后净收益率波动曲线">
      <defs>
        <clipPath id={`${id}-profit`}><rect width={width} height={plot.zeroY} /></clipPath>
        <clipPath id={`${id}-loss`}><rect y={plot.zeroY} width={width} height={height - plot.zeroY} /></clipPath>
      </defs>
      <path className="kline-exit-return-area is-profit" d={plot.area} clipPath={`url(#${id}-profit)`} />
      <path className="kline-exit-return-area is-loss" d={plot.area} clipPath={`url(#${id}-loss)`} />
      <line className="kline-exit-return-zero" x1={0} x2={width} y1={plot.zeroY} y2={plot.zeroY} />
      <path className="kline-exit-return-line is-profit" d={plot.line} clipPath={`url(#${id}-profit)`} />
      <path className="kline-exit-return-line is-loss" d={plot.line} clipPath={`url(#${id}-loss)`} />
      {[plot.peak, plot.trough].map((point, index) => <circle key={index} className="kline-exit-return-extreme" cx={point.x} cy={plot.y(point.quote.net_return_pct)} r={2.5} />)}
      {active && <g className="kline-exit-return-active">
        <line x1={active.x} x2={active.x} y1={0} y2={height} />
        <circle cx={active.x} cy={plot.y(active.quote.net_return_pct)} r={4} />
      </g>}
      <text className="kline-exit-return-zero-label" x={width - 5} y={Math.max(12, plot.zeroY - 4)} textAnchor="end">0%</text>
    </svg>
    <div className="kline-exit-return-extrema">
      <span>可视最高 <b className={plot.peak.quote.net_return_pct >= 0 ? "is-profit" : "is-loss"}>{formatPercent(plot.peak.quote.net_return_pct)}</b> · {plot.peak.date.slice(5)}</span>
      <span>最低 <b className={plot.trough.quote.net_return_pct >= 0 ? "is-profit" : "is-loss"}>{formatPercent(plot.trough.quote.net_return_pct)}</b> · {plot.trough.date.slice(5)}</span>
    </div>
  </div>;
}

function ExitDetails({ point, data, onClose }: { point: ExitOverlayPoint; data: DcaDetailsResponse; onClose: () => void }) {
  const q = point.quote, window = point.window;
  return <div className="kline-exit-popover" data-testid="kline-exit-popover">
    <header><strong>{strategyLabel(data.result.strategy, data.reference_symbol)} · {point.date}</strong><button type="button" onClick={onClose}>关闭</button></header>
    <p>当日停止定投并清仓的估算</p>
    <dl><div><dt>截至该日累计注资</dt><dd>{formatNumber(q.invested_amount)} {data.currency}</dd></div>
      <div><dt>估算可取回总额</dt><dd>{formatNumber(q.estimated_exit_value)}</dd></div>
      <div><dt>扣退出成本后盈亏</dt><dd>{formatNumber(q.net_profit)} · {formatPercent(q.net_return_pct)}</dd></div>
      <div><dt>卖出费用 / 滑点成本</dt><dd>{formatNumber(q.estimated_sell_fee)} / {formatNumber(q.estimated_slippage_cost)}</dd></div>
    </dl>
    {window && <><p>盈利窗口：{window.start_date} ～ {window.end_date} · {window.days} 个自然日</p>
      <p>{window.after_loss ? "亏损后转正" : "此前未亏损"} · {window.closed_on ? `${window.closed_on} 起不再盈利` : "截至观察期末仍盈利"}</p>
      <p>窗口最高收益率（事后）：{window.peak.date} · {formatPercent(window.peak.net_return_pct)}</p></>}
    <small>回本线已换算到主图复权价格尺度；退出金额使用原账户。含配置的卖出费用与滑点，未模拟税费及实际成交限制，休市延续状态不代表可下单。</small>
  </div>;
}

/** 主图内叠加净收益率曲线、时间带与回本参考线，共用时间轴。 */
export function KlineDcaExitLayer({ chart, bars, workspace }: { chart: Chart | null; bars: MarketDataPriceBar[]; workspace: DcaWorkspace }) {
  const overlay = workspace.exitOverlay, resource = overlay.resource, data = resource.data;
  const indexed = useMemo(() => data ? indexExitOverlay(bars, data) : EMPTY, [bars, data]);
  const byDate = useMemo(() => new Map(indexed.map(point => [point.date, point])), [indexed]);
  const [view, setView] = useState<{ chart: Chart; source: ExitOverlayPoint[]; pane: KlinePaneBounds;
    points: ExitProjectedPoint[]; geometry: ReturnType<typeof exitOverlayGeometry> } | null>(null);
  const [hoverDate, setHoverDate] = useState<string | null>(null);
  const [active, setActive] = useState<{ data: DcaDetailsResponse; run: string; date: string; pinned: boolean } | null>(null);
  useEffect(() => {
    if (!chart) return;
    let frame: number | null = null;
    const refresh = () => {
      frame = null;
      const pane = chart.getSize("candle_pane", DomPosition.Main);
      if (!pane || pane.width <= 0 || pane.height <= 0) return;
      const range = chart.getVisibleRange();
      const points = indexed.flatMap((point): ExitProjectedPoint[] => {
        if (point.dataIndex < Math.floor(range.realFrom) - 1 || point.dataIndex > Math.ceil(range.realTo)) return [];
        const pixels = chart.convertToPixel([{ dataIndex: point.dataIndex, value: point.breakEven ?? point.close },
          { dataIndex: point.dataIndex, value: point.close }], { paneId: "candle_pane" });
        if (!Array.isArray(pixels) || !Number.isFinite(pixels[0]?.x) || !Number.isFinite(pixels[1]?.y)) return [];
        return [{ ...point, x: pixels[0].x!, y: point.breakEven == null ? null : pixels[0].y ?? null, closeY: pixels[1].y! }];
      });
      setView({ chart, source: indexed, pane, points, geometry: exitOverlayGeometry(points, pane.width, chart.getBarSpace() / 2) });
    };
    const schedule = () => { if (frame != null) window.cancelAnimationFrame(frame); frame = window.requestAnimationFrame(refresh); };
    const actions = [ActionType.OnZoom, ActionType.OnScroll, ActionType.OnVisibleRangeChange, ActionType.OnDataReady, ActionType.OnPaneDrag];
    actions.forEach(action => chart.subscribeAction(action, schedule));
    const crosshair = (event?: { dataIndex?: number }) => setHoverDate(event?.dataIndex == null ? null : bars[event.dataIndex]?.bar_time.slice(0, 10) ?? null);
    chart.subscribeAction(ActionType.OnCrosshairChange, crosshair);
    const observer = new ResizeObserver(schedule);
    const host = chart.getDom(), candle = chart.getDom("candle_pane");
    if (host) observer.observe(host);
    if (candle) observer.observe(candle);
    schedule();
    return () => {
      if (frame != null) window.cancelAnimationFrame(frame);
      observer.disconnect(); actions.forEach(action => chart.unsubscribeAction(action, schedule));
      chart.unsubscribeAction(ActionType.OnCrosshairChange, crosshair);
    };
  }, [chart, bars, indexed]);
  useEffect(() => {
    if (!active || active.data !== data) return;
    const escape = (event: KeyboardEvent) => { if (event.key === "Escape") { event.stopPropagation(); setActive(null); } };
    document.addEventListener("keydown", escape, true);
    return () => document.removeEventListener("keydown", escape, true);
  }, [active, data]);
  const current = view?.chart === chart && view.source === indexed ? view : null;
  if (!current) return null;
  const label = strategyLabel(overlay.strategy, overlay.parameters.reference_symbol);
  const selected = active?.data === data ? byDate.get(active.date) : undefined;
  const quotePoint = selected ?? (hoverDate ? byDate.get(hoverDate) : current.points.findLast(point => point.x >= 0 && point.x <= current.pane.width));
  const curveHeight = Math.min(124, Math.max(76, current.pane.height * .16));
  const located = selected ? current.points.find(point => point.date === selected.date && point.x >= 0 && point.x <= current.pane.width) : null;
  const message = resource.loading ? "正在计算退出窗口…" : resource.error ? `退出窗口加载失败：${resource.error}`
    : !indexed.length ? data?.result.reason ?? "当前区间暂无已注资的退出估值" : null;
  return <div className="kline-exit-overlay" data-testid="kline-exit-overlay" data-strategy={overlay.strategy}
    style={{ left: current.pane.left, top: current.pane.top, width: current.pane.width, height: current.pane.height }}>
    <svg className="kline-exit-reference" width="100%" height="100%" role="img" aria-label={`${label}退出回本参考线`}>
      <path d={current.geometry.path} />
      {located && <g><line className="kline-exit-guide" x1={located.x} x2={located.x} y1={0} y2={current.pane.height - 20} />
        <circle cx={located.x} cy={located.closeY} r={4} /></g>}
    </svg>
    <ExitReturnCurve points={current.points} width={current.pane.width} height={curveHeight} selected={quotePoint} />
    <div className="kline-exit-caption" style={{ bottom: curveHeight + 20 }} aria-live="polite">
      <span><i />{label} · 退出回本线</span>
      <span>退出净收益率</span>
      <span className="kline-exit-state-key"><b className="is-profit" />盈利 <b className="is-loss" />亏损 <b className="is-flat" />持平</span>
      <span className="kline-exit-daily-value">{message ?? `${quotePoint?.date ?? hoverDate ?? ""} · ${quotePoint ? `${formatNumber(quotePoint.quote.net_profit)} ${data?.currency} / ${formatPercent(quotePoint.quote.net_return_pct)}` : "该日尚无退出估值"}`}</span>
      {resource.error && <button type="button" onClick={resource.refresh}>重试</button>}
    </div>
    <div className="kline-exit-time-band" aria-label="主图扣退出成本后盈亏时间带">
      {current.geometry.runs.map(run => {
        const key = run.points[0].date;
        const style = { left: run.left, width: run.right - run.left };
        if (run.state !== "profit" || !data) return <span key={key} className={`is-${run.state}`} style={style} aria-label={run.state === "loss" ? "亏损时间" : "持平时间"} />;
        const open = active?.data === data && active.run === key;
        const point = open ? byDate.get(active.date) ?? run.points[0] : run.points[0];
        return <Popover key={key} trigger={["hover", "focus"]} open={open} placement="top" mouseEnterDelay={.08} mouseLeaveDelay={.15}
          classNames={{ root: "kline-exit-popover-root" }} onOpenChange={value => {
            if (value) setActive(previous => previous?.data === data && previous.run === key ? previous : { data, run: key, date: key, pinned: false });
            else setActive(previous => previous?.pinned ? previous : null);
          }} content={<ExitDetails point={point} data={data} onClose={() => setActive(null)} />}>
          <button type="button" className="is-profit" style={style} data-exit-start={key} aria-expanded={open}
            aria-label={`${label} 盈利退出窗口 ${point.window?.start_date ?? key} 至 ${point.window?.end_date ?? run.points.at(-1)!.date}`}
            onPointerDown={event => event.stopPropagation()} onPointerMove={event => {
              const x = event.clientX - event.currentTarget.getBoundingClientRect().left + run.left;
              const nearest = run.points.reduce((best, sample) => Math.abs(sample.x - x) < Math.abs(best.x - x) ? sample : best);
              setActive(previous => previous?.pinned ? previous : { data, run: key, date: nearest.date, pinned: false });
            }} onClick={event => { event.stopPropagation(); setActive(previous => previous?.data === data && previous.run === key && previous.pinned
              ? null : { data, run: key, date: point.date, pinned: true }); }} />
        </Popover>;
      })}
    </div>
  </div>;
}
