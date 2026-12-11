import { Button, Popover, Progress, Tooltip } from "antd";
import type { ColumnType, ColumnsType } from "antd/es/table";
import type { ReactNode } from "react";
import type { PoolJob, PoolMetric, PoolMode, PoolRow, PoolStrategy } from "@/lib/dca-pools";
import { buildPoolKlineHandoffHref, POOL_STATUS, poolKlineHref } from "@/lib/dca-pools";
import { POOL_METRICS, formatPoolMetricHint, poolMetricHint, poolMetricText, poolMetricKeys } from "@/lib/dca-pool-metrics";
import { PoolMetricHintContent } from "./dca-pools/dca-pool-sort-option";
import { formatNumber, formatPercent, returnClass } from "./market-data/dca-format";
import type { TimeBreakdown } from "./market-data/dca-time-breakdown";

function PoolTimeSummary({ value, mode }: { value: TimeBreakdown; mode: PoolMode }) {
  const states = ([["profit", "盈利"], ["flat", "持平"], ["loss", "亏损"]] as const).map(([key, label]) => {
    const days = value[`${key}_days`];
    const percent = value[`${key}_time_pct`];
    return { key, label, percent, dayCount: days == null ? "—" : days.toLocaleString("zh-CN", { useGrouping: false, maximumFractionDigits: 2 }),
      dayText: days == null ? "未保存" : `${mode === "rolling" ? formatNumber(days) : days.toLocaleString("zh-CN")} 天`,
      percentText: percent == null ? "未保存" : formatPercent(percent) };
  });
  const caption = mode === "rolling" ? "各窗口平均盈亏时间" : "盈亏时间自然日统计";
  const canDraw = states.every(state => state.percent != null && Number.isFinite(state.percent) && state.percent >= 0 && state.percent <= 100)
    && Math.abs(states.reduce((sum, state) => sum + (state.percent ?? 0), 0) - 100) <= 0.1;
  return <Tooltip trigger={["hover", "focus"]} title={<div>{caption}{states.map(state => <div key={state.key}>
    {state.label} {state.dayText} · {state.percentText}
  </div>)}</div>}>
    <div className="dca-pool-time-summary" tabIndex={0} role="group" aria-label={caption}>
      <dl className="dca-pool-time-inline">{states.map(state => <div key={state.key} className={`is-${state.key}`}>
        <dt>{state.label}</dt><dd aria-label={`${state.label} ${state.dayText}`}>{state.dayCount}</dd>
      </div>)}</dl>
      {canDraw ? <div className="dca-time-bar dca-pool-time-bar" role="img" aria-label={states.map(state => `${state.label}时间 ${state.percentText}`).join("，")}>
        {states.map(state => <span key={state.key} className={`is-${state.key}`} style={{ width: `${state.percent}%` }} />)}
      </div> : <small className="dca-pool-time-unavailable">占比暂不可用</small>}
    </div>
  </Tooltip>;
}

export function PoolMetricValue({ row, metric, riskFreeRatePct }: { row: PoolRow; metric: PoolMetric; riskFreeRatePct?: number }) {
  const risk = ["max_loss_pct", "max_loss_amount", "max_drawdown", "drawdown_p90", "drawdown_maximum", "drawdown_p50", "unrecovered_rate_pct"].includes(metric);
  const colored = ["return_pct", "xirr_pct", "profit", "excess_profit", "excess_return_pp", "highest_return", "lowest_return", "median_return_pct", "p10_return_pct", "p90_return_pct", "best_return_pct", "worst_return_pct", "paired_median_return_gap_pp"].includes(metric);
  return <span title={metric === "xirr_pct" ? row.xirr_reason ?? formatPoolMetricHint(metric, riskFreeRatePct) : formatPoolMetricHint(metric, riskFreeRatePct)}
    className={risk && (row[metric] ?? 0) > 0 ? "dca-pool-risk" : colored ? returnClass(row[metric]) : undefined}>{poolMetricText(row, metric)}</span>;
}

export function poolColumns({ mode, sort, descending, job, onDetail, strategy = "fixed", months = 24, density = "full", rows = [] }: {
  mode: PoolMode; sort: string; descending: boolean; job?: PoolJob; onDetail: (row: PoolRow) => void; strategy?: PoolStrategy;
  months?: number; density?: "compact" | "full"; rows?: PoolRow[];
}): ColumnsType<PoolRow> {
  const sorting = (key: keyof PoolRow) => ({ key, sorter: true, sortOrder: sort === key ? descending ? "descend" as const : "ascend" as const : null });
  const heading = (title: string, hint?: ReactNode) => hint ? <Tooltip title={<><strong>{title}</strong>{hint}</>} trigger={["hover", "focus"]}><span tabIndex={0}>{title}</span></Tooltip> : title;
  const mainMetric = mode === "history" ? "return_pct" : "win_rate_pct";
  const scale = mode === "history" ? Math.max(1, ...rows.map(row => Math.abs(row.return_pct ?? 0))) : 100;
  const metric = (key: PoolMetric, title: string = POOL_METRICS[key][0]): ColumnType<PoolRow> => ({
    ...sorting(key), title: heading(title, <PoolMetricHintContent hint={poolMetricHint(key, job?.parameters.risk_free_rate_pct)} />), width: 132, align: "right",
    render: (_, row) => <div className="dca-pool-value" data-metric={key}>
      <strong><PoolMetricValue row={row} metric={key} riskFreeRatePct={job?.parameters.risk_free_rate_pct} /></strong>
      {density === "compact" && key === "return_pct" && <small>XIRR {poolMetricText(row, "xirr_pct")}</small>}
      {density === "compact" && key === "max_drawdown" && <small>本金浮亏 {poolMetricText(row, "max_loss_pct")}</small>}
      {density === "compact" && key === "median_return_pct" && <small>P10 {poolMetricText(row, "p10_return_pct")} ～ P90 {poolMetricText(row, "p90_return_pct")}</small>}
      {density === "compact" && key === "drawdown_p90" && <small>中位回本 {poolMetricText(row, "recovery_p50_days")}</small>}
      {key === mainMetric && row[mainMetric] != null && <span className="dca-cell-bar" aria-hidden
        style={{ width: `${Math.min(100, Math.abs(row[mainMetric]) / scale * 100)}%`, background: row[mainMetric] < 0 ? "var(--down)" : "var(--up)" }} />}
      {key === "max_loss_pct" && <small title="最大本金浮亏金额"><PoolMetricValue row={row} metric="max_loss_amount" /> {row.currency}</small>}
      {key === "longest_loss_days" && (row.current_loss_days ?? 0) > 0 && <small>当前仍亏损 {poolMetricText(row, "current_loss_days")}</small>}
      {key === "invested_amount" && <small>{row.currency || "币种未保存"}{(row.supplemental_contributions ?? 0) > 0 && <> · 含补资 {poolMetricText(row, "supplemental_contributions")}</>}</small>}
      {key === "unrecovered_rate_pct" && <small>仅曾发生本金亏损的窗口</small>}
    </div>,
  });
  const period: ColumnType<PoolRow> = {
    ...sorting(mode === "history" ? "data_start_date" : "sample_count"), title: mode === "history" ? "有效区间" : "历史与样本", width: 156,
    render: (_, row) => {
      const differences = mode === "history" ? [
        row.data_start_date && job?.parameters.start_date && row.data_start_date > job.parameters.start_date ? "起始行情晚于所选日期" : "",
        row.data_end_date && job?.parameters.end_date && row.data_end_date < job.parameters.end_date ? "估值早于所选截止日" : "",
      ].filter(Boolean).join("；") : "";
      return <div className="dca-pool-period"><span>{row.data_start_date ?? "未保存"}</span><small>至 {row.data_end_date ?? "未保存"}</small>
        {differences && <Tooltip title={differences} trigger={["hover", "focus"]}><button className="dca-pool-period-hint" aria-label={`区间差异：${differences}`}>区间未完整覆盖</button></Tooltip>}
        {mode === "rolling" && <small title={formatPoolMetricHint("sample_count")}>有效窗口 {poolMetricText(row, "sample_count")}</small>}
      </div>;
    },
  };
  const extreme = (key: "highest_return" | "lowest_return", title: string): ColumnType<PoolRow> => ({
    ...sorting(key), title: heading(title, "从定投开始到期末，累计收益率达到的最高或最低值。下面的金额和日期是那一刻的盈亏，不是盈亏金额的最大或最小值。"), width: 176, align: "right",
    render: (_, row) => {
      const point = row[`${key}_point`];
      const rate = point?.return_pct ?? row[key];
      return <div className="dca-pool-value dca-pool-extreme" data-metric={key}>
        <div className="dca-pool-extreme-heading"><strong className={returnClass(rate)}>{rate == null ? "未保存" : formatPercent(rate)}</strong>
          {point?.date && <time dateTime={point.date}>{point.date}</time>}</div>
        {point ? <small className="dca-pool-extreme-profit" title="该收益率时点的盈亏金额"><span>盈亏</span><span className={returnClass(point.profit)}>{formatNumber(point.profit)} {row.currency}</span></small>
          : <small>极值时点未保存</small>}
        {point && !point.date && <small>日期未保存</small>}
      </div>;
    },
  });
  const timeKey = mode === "history" ? "profit_time_pct" : "mean_profit_time_pct";
  const time: ColumnType<PoolRow> = {
    ...sorting(timeKey), width: 240,
    title: heading(mode === "history" ? "盈亏时间（天） · 自然日" : "盈亏时间（天） · 窗口均值",
      mode === "history" ? "从第一笔投入到期末，账户每天是赚是亏，按自然日统计；周末和节假日沿用前一交易日的状态。排序按盈利天数占比。"
        : "各窗口「处于盈利、持平、亏损状态的天数」的平均值和占比。排序按平均盈利时间占比，它不等于到期胜率。"),
    render: (_, row) => {
      const value = mode === "history" ? row.time_breakdown : row.mean_time_breakdown;
      return <div className="dca-pool-time" data-metric={timeKey}>
        {value && (value.observed_days ?? 0) > 0 ? <PoolTimeSummary value={value} mode={mode} />
          : <><PoolMetricValue row={row} metric={timeKey} /><small>{value?.observed_days === 0 ? "无有效观察期" : "时间明细未保存"}</small></>}
      </div>;
    },
  };
  const status: ColumnType<PoolRow> = {
    ...sorting("status"), title: "明细", width: 100,
    render: (_, row) => <div className="dca-pool-status">
      {row.status !== "succeeded" && <span className="dca-pool-row-status" data-status={row.status}>{POOL_STATUS[row.status]}</span>}
      {row.status === "running" && <Progress percent={Math.round(row.progress)} size="small" />}
      {row.reason && <Popover trigger="click" title={`${row.symbol} · ${POOL_STATUS[row.status]}`} content={<p className="dca-pools-result-note">{row.reason}</p>}>
        <button className="dca-pool-reason" aria-label={`查看 ${row.symbol} 状态原因`}>{row.reason}</button>
      </Popover>}
      <Button size="small" onClick={() => onDetail(row)} aria-label={`查看 ${row.symbol} 收益明细`}>查看明细</Button>
    </div>,
  };
  const columns: ColumnsType<PoolRow> = [
    { ...sorting("symbol"), title: "标的", width: 200, fixed: "left",
      render: (_, row) => <Tooltip trigger={["hover", "focus"]} title={`${row.name || row.symbol} · 在 K 线定投打开`}>
        <a className="dca-pools-symbol" href={poolKlineHref(row.symbol)} onClick={event => { if (job) event.currentTarget.href = buildPoolKlineHandoffHref(job, row.symbol, strategy, "pool-table", months); }}>
          <strong>{row.name || row.symbol}</strong><span><small>{row.symbol} ↗</small><em>{row.currency || "币种未保存"}</em></span>
        </a>
      </Tooltip> }, period,
    ...(density === "compact" ? (mode === "history"
      ? [metric("return_pct"), metric("max_drawdown"), time, metric("invested_amount")]
      : [metric("win_rate_pct"), metric("median_return_pct"), metric("drawdown_p90"), time]) : [
    ...(mode === "history" ? [metric("return_pct"), metric("xirr_pct"), metric("max_loss_pct", "最大本金亏损"), metric("max_drawdown"), metric("longest_loss_days"), metric("invested_amount")]
      : [metric("win_rate_pct"), metric("median_return_pct"), metric("p10_return_pct"), metric("drawdown_p90"), metric("loss_days_p90"), { ...metric("unrecovered_rate_pct"), width: 180 }]),
    ...(mode === "history" ? [extreme("highest_return", "最高收益率"), extreme("lowest_return", "最低收益率")]
      : [metric("best_return_pct", "最好到期收益率"), metric("worst_return_pct", "最差到期收益率")]), time]),
  ];
  if (!columns.some(column => column.key === sort) && sort !== "status") {
    if (poolMetricKeys(mode, strategy).includes(sort as PoolMetric)) columns.push({ ...metric(sort as PoolMetric), className: "dca-pool-extra-column" });
    else if (sort === "data_start_date") columns.push({ ...sorting("data_start_date"), title: "历史起始日期", width: 132, render: (_, row) => row.data_start_date ?? "未保存" });
  }
  columns.push(status);
  const total = columns.reduce((sum, column) => sum + Number(column.width), 0);
  return columns.map(column => ({ ...column, width: `${Number(column.width) / total * 100}%` }));
}
