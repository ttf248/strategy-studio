"use client";
import { investmentModeLabel } from "@/lib/dca-investment-mode";
import { useLayoutEffect, useMemo, useRef, useState } from "react";
import { Alert, Button, Empty, Progress, Select, Spin, Table } from "antd";
import { DownloadOutlined } from "@ant-design/icons";
import { ThemedECharts } from "@/components/themed-echarts";
import type { DcaWorkspace } from "@/hooks/use-dca-workspace";
import { useDcaResource } from "@/hooks/use-dca-comparison";
import type { DcaDetailsResponse } from "@/lib/api-types/dca";
import { DcaSettingsForm } from "./dca-settings-form";
import {
  ROLLING_QUICK_DURATIONS,
  ROLLING_STRATEGIES,
  buildRecoveryHistogramChart,
  buildRollingChart,
  buildRollingFanChart,
  defaultRollingMonths,
  estimateWeeklyMs,
  rollingDuration, rollingChartMonth,
  type RollingResult, type RollingStartStep,
} from "@/lib/dca-rolling";
import { formatNumber, formatPercent, returnClass, signedNumber } from "./dca-format";
import { DcaAccountAnalysis } from "./dca-account-analysis";
import { DcaTimeExposure } from "./dca-time-exposure";
import { DcaPerformanceSummary } from "./dca-performance-summary";
import { DcaRollingExtrema, type RollingWindowSelection } from "./dca-rolling-extrema";
import { formatScheduleSummary } from "@/lib/dca-schedule";
import { formatOpeningSummary } from "@/lib/dca-opening";
import { buildRollingDcaCsv, buildRollingDcaMarkdown, downloadTextFile } from "@/lib/dca-export";
import { DcaMetricHint } from "@/components/dca/dca-metric-hint";

function formatDays(value: number | null | undefined): string {
  return value == null || !Number.isFinite(value) ? "—" : `${Math.round(value)} 天`;
}

function formatRatio(value: number | null | undefined): string {
  return value == null || !Number.isFinite(value) ? "—" : value.toFixed(2);
}

function WindowDetails({
  result,
  selection,
  onClose,
  onJumpToHistory,
}: {
  result: RollingResult;
  selection: RollingWindowSelection;
  onClose: () => void;
  onJumpToHistory: () => void;
}) {
  const resource = useDcaResource<DcaDetailsResponse>(
    "/api/market-data/dca-details",
    {
      symbol: result.symbol,
      ...result.parameters,
      start_date: selection.window.start_date,
      end_date: selection.window.end_date,
      strategy: selection.strategy,
    },
    true,
  );
  const displayProfit = resource.data?.result.recovery_summary
    ? (resource.data.result.total_profit ?? resource.data.result.profit)
    : resource.data?.result.profit;
  const displayReturn = resource.data?.result.recovery_summary
    ? (resource.data.result.total_return_pct ?? resource.data.result.return_pct)
    : resource.data?.result.return_pct;
  return (
    <section className="dca-rolling-window-detail" aria-label="历史窗口明细">
      <h3>
        {ROLLING_STRATEGIES.find((row) => row.key === selection.strategy)?.label} · {selection.label}
      </h3>
      <p>
        {selection.window.start_date} ～ {selection.window.end_date} · 按滚动回测参数完整重放
      </p>
      <div className="dca-rolling-actions">
        <Button size="small" onClick={onClose}>
          返回滚动结果
        </Button>
        <Button size="small" type="primary" onClick={onJumpToHistory}>
          在 K 线历史区间打开此窗口 ↗
        </Button>
      </div>
      {resource.loading && <Spin size="small" />}
      {resource.error && (
        <Alert
          type="error"
          title={resource.error}
          action={
            <Button size="small" onClick={resource.refresh}>
              重试窗口
            </Button>
          }
        />
      )}
      {resource.data && (
        <dl className="kline-dca-primary-metrics" aria-label="窗口期末结果">
          <div>
            <dt>期末收益率</dt>
            <dd className={returnClass(displayReturn)}>{formatPercent(displayReturn)}</dd>
          </div>
          <div>
            <dt>期末盈亏 · {result.currency}</dt>
            <dd className={returnClass(displayProfit)}>{formatNumber(displayProfit)}</dd>
          </div>
        </dl>
      )}
      <DcaPerformanceSummary
        result={resource.data?.result}
        currency={result.currency}
        loading={resource.loading}
        error={Boolean(resource.error)}
      />
      {resource.data && (
        <>
          <p>资金加权年化 XIRR：{formatPercent(resource.data.result.xirr_pct)}</p>
          <DcaAccountAnalysis data={resource.data} />
        </>
      )}
      {resource.data && (
        <>
          <p>
            累计定投注资 {formatNumber(resource.data.result.invested_amount)}，其中额外补资{" "}
            {formatNumber(resource.data.result.supplemental_contributions)}，待买预算{" "}
            {formatNumber(resource.data.result.budget_cash)}，期末盈亏 {formatNumber(displayProfit)} {result.currency}。
          </p>
          <Table
            rowKey="sequence"
            size="small"
            pagination={{ pageSize: 10 }}
            scroll={{ x: 650 }}
            dataSource={resource.data.transactions}
            columns={[
              { title: "计划日期", dataIndex: "trade_date" },
              { title: "状态", dataIndex: "status", render: (value: string) => (value === "filled" ? "模拟买入" : "跳过买入") },
              { title: "本期注资", dataIndex: "contribution", render: formatNumber },
              { title: "额外补资", dataIndex: "supplemental_contribution", render: formatNumber },
              { title: "买入金额", dataIndex: "amount", render: formatNumber },
              { title: "费用", dataIndex: "fee", render: formatNumber },
              { title: "份额", dataIndex: "units", render: formatNumber },
              { title: "剩余现金", dataIndex: "cash_balance", render: formatNumber },
            ]}
          />
        </>
      )}
    </section>
  );
}

function Results({ result, workspace }: { result: RollingResult; workspace: DcaWorkspace }) {
  const [selection, setSelection] = useState<RollingWindowSelection | null>(null);
  const originScroll = useRef(0);
  const restoring = useRef(false);
  const tab = workspace.state.tabs.rolling;
  const override = workspace.rollingWorkspace.monthsOverride;
  const months = override != null && result.duration_rows.some(row => row.months === override) ? override : defaultRollingMonths(result);
  const setMonths = workspace.setRollingMonths;
  const option = useMemo(() => buildRollingChart(result), [result]);
  const fanOption = useMemo(() => buildRollingFanChart(result, workspace.selectedStrategy), [result, workspace.selectedStrategy]);
  const availableMonths = useMemo(() => new Set(result.duration_rows.map((row) => row.months)), [result.duration_rows]);
  const quickDurations = useMemo(
    () => ROLLING_QUICK_DURATIONS.filter((m) => availableMonths.has(m)),
    [availableMonths],
  );
  const rows = result.duration_rows.find((row) => row.months === months)?.strategies ?? [];
  const activeRow = rows.find((item) => item.strategy === workspace.selectedStrategy) ?? rows[0];
  const recoveryHistOption = useMemo(() => {
    const periodRows = result.duration_rows.find((row) => row.months === months)?.strategies ?? [];
    const targetRow = periodRows.find((item) => item.strategy === workspace.selectedStrategy) ?? periodRows[0];
    return buildRecoveryHistogramChart(targetRow);
  }, [result, months, workspace.selectedStrategy]);
  const activeLabel = ROLLING_STRATEGIES.find((item) => item.key === (activeRow?.strategy ?? workspace.selectedStrategy))?.label ?? "";
  const openingSummary = formatOpeningSummary(result.parameters, result.currency);
  const selectWindow = (value: RollingWindowSelection) => {
    originScroll.current = document.querySelector("#dca-research-panel .dca-research-body")?.scrollTop ?? 0;
    setSelection(value);
  };
  useLayoutEffect(() => {
    const body = document.querySelector("#dca-research-panel .dca-research-body");
    if (body && (selection || restoring.current)) body.scrollTop = selection ? 0 : originScroll.current;
    restoring.current = false;
  }, [selection]);

  if (selection && tab === "extremes") {
    return (
      <WindowDetails
        result={result}
        selection={selection}
        onClose={() => {
          restoring.current = true;
          setSelection(null);
        }}
        onJumpToHistory={() => {
          workspace.jumpToHistoryRange(
            selection.window.start_date,
            selection.window.end_date,
            selection.strategy,
            result.parameters,
          );
        }}
      />
    );
  }

  const recovery = activeRow?.recovery;
  const profitDist = activeRow?.profit_distribution;

  return (
    <>
      <div className="dca-rolling-result-meta">
        <strong>
          {result.symbol} · {result.data_start_date} 至 {result.data_end_date}
        </strong>
        <span>
          {result.bar_count.toLocaleString()} 根日线 · {result.eligible_starts.toLocaleString()} 个可成熟起点 ·{" "}
          {result.cached ? "已复用缓存" : `计算 ${(result.elapsed_ms / 1000).toFixed(2)} 秒`}
          {openingSummary ? ` · ${openingSummary}` : ""}
        </span>
        <div className="dca-rolling-actions">
          <Button
            size="small"
            type="text"
            icon={<DownloadOutlined />}
            onClick={() => downloadTextFile(
              `dca-rolling-${result.symbol}-${months}m.md`,
              buildRollingDcaMarkdown(result, months, workspace.selectedStrategy),
              "text/markdown;charset=utf-8",
            )}
          >
            导出 MD
          </Button>
          <Button
            size="small"
            type="text"
            icon={<DownloadOutlined />}
            onClick={() => downloadTextFile(
              `dca-rolling-${result.symbol}.csv`,
              buildRollingDcaCsv(result),
              "text/csv;charset=utf-8",
            )}
          >
            导出 CSV
          </Button>
        </div>
      </div>

      <div className="dca-rolling-duration">
        <label>
          定投期限
          <Select
            size="small"
            aria-label="滚动回测定投期限"
            showSearch
            optionFilterProp="label"
            value={months}
            onChange={setMonths}
            options={result.duration_rows.map((row) => ({
              value: row.months,
              label: `${rollingDuration(row.months)}（${row.months}个月）`,
            }))}
          />
        </label>
        {quickDurations.length > 0 && (
          <div className="dca-rolling-pills" role="group" aria-label="常用定投期限">
            {quickDurations.map((m) => (
              <Button key={m} size="small" type={months === m ? "primary" : "default"} onClick={() => setMonths(m)}>
                {rollingDuration(m)}
              </Button>
            ))}
          </div>
        )}
        <span>基于全部历史起点 · 未扣期末卖出成本</span>
      </div>

      {tab === "summary" && activeRow && (
        <div className="dca-rolling-answers" aria-label="核心历史结论">
          <article className="dca-answer-card" aria-label="历史上多久能回本">
            <header>
              <h3>历史上多久能回本 · {activeLabel}</h3>
              <strong>{formatPercent(recovery?.recovery_rate_pct)}</strong>
            </header>
            <p className="dca-answer-subtitle">
              {recovery && recovery.sample_count > 0
                ? `${rollingDuration(months)}期限内，${recovery.sample_count} 个曾亏损/期初持仓窗口中 ${recovery.recovered_count} 个成功回本，${recovery.unrecovered_count} 个到期未回本。`
                : `${rollingDuration(months)}期限内尚未出现需要回本的亏损窗口。`}
            </p>
            <dl className="dca-quantile-strip">
              <div><dt>最快</dt><dd>{formatDays(recovery?.min_days)}</dd></div>
              <div><dt>P25</dt><dd>{formatDays(recovery?.p25_days)}</dd></div>
              <div><dt>中位 (P50)</dt><dd><strong>{formatDays(recovery?.p50_days)}</strong></dd></div>
              <div><dt>P75</dt><dd>{formatDays(recovery?.p75_days)}</dd></div>
              <div><dt>P90</dt><dd>{formatDays(recovery?.p90_days)}</dd></div>
              <div><dt>最慢</dt><dd>{formatDays(recovery?.max_days)}</dd></div>
            </dl>
            {openingSummary && recovery && (
              <p className="dca-answer-foot">
                对比「旧仓不动」：中位提前回本{" "}
                <strong>{recovery.median_days_saved_vs_hold != null ? `${Math.round(recovery.median_days_saved_vs_hold)} 天` : "—"}</strong>
                ；旧仓未回本但定投成功回本 {recovery.recovered_while_hold_unrecovered_count} 次；中位超额盈亏{" "}
                <strong className={returnClass(recovery.median_excess_profit_vs_hold)}>
                  {signedNumber(recovery.median_excess_profit_vs_hold)} {result.currency}
                </strong>
                。
              </p>
            )}
          </article>

          <article className="dca-answer-card" aria-label="定投到期能赚多少">
            <header>
              <h3>
                定投{rollingDuration(months)}到期能赚多少 · {activeLabel}
              </h3>
              <strong className={returnClass(profitDist?.p50)}>
                {signedNumber(profitDist?.p50)} {result.currency}
              </strong>
            </header>
            <p className="dca-answer-subtitle">
              历史盈利胜率 {formatPercent(activeRow.win_rate_pct)} · 中位收益率{" "}
              <span className={returnClass(activeRow.median_return_pct)}>{formatPercent(activeRow.median_return_pct)}</span> · 中位定投本金{" "}
              {formatNumber(activeRow.median_invested_amount)} {result.currency}
            </p>
            <dl className="dca-quantile-strip">
              <div><dt>最差</dt><dd className={returnClass(profitDist?.worst)}>{signedNumber(profitDist?.worst)}<small>{formatPercent(activeRow.worst_return_pct)}</small></dd></div>
              <div><dt>P10</dt><dd className={returnClass(profitDist?.p10)}>{signedNumber(profitDist?.p10)}<small>{formatPercent(activeRow.p10_return_pct)}</small></dd></div>
              <div><dt>P25</dt><dd className={returnClass(profitDist?.p25)}>{signedNumber(profitDist?.p25)}<small>{formatPercent(activeRow.p25_return_pct)}</small></dd></div>
              <div><dt>中位 P50</dt><dd className={returnClass(profitDist?.p50)}><strong>{signedNumber(profitDist?.p50)}</strong><small>{formatPercent(activeRow.median_return_pct)}</small></dd></div>
              <div><dt>P75</dt><dd className={returnClass(profitDist?.p75)}>{signedNumber(profitDist?.p75)}<small>{formatPercent(activeRow.p75_return_pct)}</small></dd></div>
              <div><dt>P90</dt><dd className={returnClass(profitDist?.p90)}>{signedNumber(profitDist?.p90)}<small>{formatPercent(activeRow.p90_return_pct)}</small></dd></div>
              <div><dt>最好</dt><dd className={returnClass(profitDist?.best)}>{signedNumber(profitDist?.best)}<small>{formatPercent(activeRow.best_return_pct)}</small></dd></div>
            </dl>
          </article>
        </div>
      )}

      {tab === "summary" && <>
      <div className="dca-rolling-cards">
        {ROLLING_STRATEGIES.map((strategy) => {
          const row = rows.find((item) => item.strategy === strategy.key);
          const threshold = result.strategies.find((item) => item.strategy === strategy.key);
          return (
            <article
              key={strategy.key}
              className={workspace.selectedStrategy === strategy.key ? "is-selected" : ""}
              style={{ borderTopColor: strategy.color }}
              onClick={(event) => {
                const control = (event.target as HTMLElement).closest("button, a, [tabindex]");
                if (!control || !event.currentTarget.contains(control)) workspace.setSelectedStrategy(strategy.key);
              }}
            >
              <header>
                <h3>
                  <button
                    type="button"
                    className="dca-algorithm-choice"
                    aria-pressed={workspace.selectedStrategy === strategy.key}
                    onClick={() => workspace.setSelectedStrategy(strategy.key)}
                  >
                    {strategy.label}
                  </button>
                </h3>
                <strong>{formatPercent(row?.win_rate_pct)}</strong>
              </header>
              <span>历史盈利比例 · {rollingDuration(months)}</span>
              <p>
                {row?.sample_count.toLocaleString() ?? 0} 个有效起点 / {row?.eligible_count.toLocaleString() ?? 0} 个可成熟起点
              </p>
              <dl>
                <div><dt>中位回本天数</dt><dd>{formatDays(row?.recovery?.p50_days)}</dd></div>
                <div><dt>首次达到 90% 胜率</dt><dd>{rollingDuration(threshold?.first_90_months ?? null)}</dd></div>
                <div><dt>历史持续全盈利门槛</dt><dd>{rollingDuration(threshold?.sustained_all_win_months ?? null)}</dd></div>
              </dl>
            </article>
          );
        })}
      </div>

      <section className="dca-rolling-section">
        <h3>期限与历史盈利比例</h3>
        <p>点击曲线任意期限可切换上方回本与收益分布</p>
        <ThemedECharts
          className="dca-rolling-chart"
          option={option}
          notMerge
          onEvents={{
            click: (event: Parameters<typeof rollingChartMonth>[1]) => {
              const month = rollingChartMonth(result, event);
              if (month != null) setMonths(month);
            },
          }}
        />
      </section>

      </>}
      {tab === "distribution" && <>
      <section className="dca-rolling-section" aria-label="到期收益率分位数扇形图">
        <h3>到期收益率分位数扇形图 · {activeLabel}（P10 ～ P90）</h3>
        <p>横轴为定投持有月数，直观展示悲观（P10）、中位（P50）到乐观（P90）的真实历史到期收益率区间。</p>
        <ThemedECharts
          className="dca-rolling-chart"
          option={fanOption}
          notMerge
          onEvents={{
            click: (event: Parameters<typeof rollingChartMonth>[1]) => {
              const month = rollingChartMonth(result, event);
              if (month != null) setMonths(month);
            },
          }}
        />
      </section>

      {activeRow?.recovery?.bins && activeRow.recovery.sample_count > 0 && (
        <section className="dca-rolling-section" aria-label="历史回本耗时分布图">
          <h3>{rollingDuration(months)} · 历史回本耗时分布（{activeLabel}）</h3>
          <p>按自然日统计曾亏损/期初持仓窗口在不同回本区间内的历史占比。</p>
          <ThemedECharts className="dca-rolling-chart" option={recoveryHistOption} notMerge />
        </section>
      )}

      <section className="dca-rolling-section">
        <h3>{rollingDuration(months)}的到期收益分布</h3>
        <div className="dca-rolling-table-scroll">
          <table className="data-table">
            <thead>
              <tr>
                <th>算法</th>
                <th>盈利 / 持平 / 亏损</th>
                <th>中位盈亏 ({result.currency})</th>
                <th>中位收益率</th>
                <th>P25 ～ P75</th>
                <th>P10 ～ P90</th>
                <th>最差收益</th>
                <th>最佳收益</th>
                <th>有效起点范围</th>
              </tr>
            </thead>
            <tbody>
              {ROLLING_STRATEGIES.map((strategy) => {
                const row = rows.find((item) => item.strategy === strategy.key);
                return (
                  <tr key={strategy.key}>
                    <td>{strategy.label}</td>
                    <td>
                      {row?.win_count ?? 0} / {row?.flat_count ?? 0} / {row?.loss_count ?? 0}
                    </td>
                    <td className={returnClass(row?.profit_distribution?.p50)}>{signedNumber(row?.profit_distribution?.p50)}</td>
                    <td className={returnClass(row?.median_return_pct)}>{formatPercent(row?.median_return_pct)}</td>
                    <td>
                      {formatPercent(row?.p25_return_pct)} ～ {formatPercent(row?.p75_return_pct)}
                    </td>
                    <td>
                      {formatPercent(row?.p10_return_pct)} ～ {formatPercent(row?.p90_return_pct)}
                    </td>
                    <td className={(row?.worst_return_pct ?? 0) < 0 ? "down-value" : "up-value"}>
                      {formatPercent(row?.worst_return_pct)}
                    </td>
                    <td>{formatPercent(row?.best_return_pct)}</td>
                    <td>
                      {row?.first_start ?? "—"} ～ {row?.last_start ?? "—"}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>

      </>}
      {tab === "risk" && <>
      <DcaTimeExposure
        rows={rows}
        months={months}
        selectedStrategy={workspace.selectedStrategy}
        onSelect={workspace.setSelectedStrategy}
      />

      <section className="dca-rolling-section" aria-label="历史波动与风险调整收益分位数">
        <h3>{rollingDuration(months)}的波动率与风险调整收益（中位 P50 / 极端 P90）</h3>
        <p>按各历史窗口的单位净值日收益率统计，夏普与索提诺比率采用 <DcaMetricHint title="从年化时间加权收益中扣除无风险利率">Rf = {result.parameters.risk_free_rate_pct ?? 0}%</DcaMetricHint>。</p>
        <Table
          rowKey="strategy"
          size="small"
          dataSource={rows}
          pagination={false}
          scroll={{ x: 960 }}
          columns={[
            { title: "算法", dataIndex: "strategy", render: (v) => ROLLING_STRATEGIES.find((s) => s.key === v)?.label },
            {
              title: "年化波动率 P50 / P90",
              render: (_, r) =>
                `${formatPercent(r.volatility?.annualized_volatility_pct?.p50)} / ${formatPercent(r.volatility?.annualized_volatility_pct?.p90)}`,
            },
            {
              title: "下行波动率 P50 / P90",
              render: (_, r) =>
                `${formatPercent(r.volatility?.downside_volatility_pct?.p50)} / ${formatPercent(r.volatility?.downside_volatility_pct?.p90)}`,
            },
            {
              title: "夏普比率 P50 / 均值",
              render: (_, r) =>
                `${formatRatio(r.volatility?.sharpe_ratio?.p50)} / ${formatRatio(r.volatility?.sharpe_ratio?.mean)}`,
            },
            {
              title: "索提诺比率 P50",
              render: (_, r) => formatRatio(r.volatility?.sortino_ratio?.p50),
            },
            {
              title: "卡玛比率 P50",
              render: (_, r) => formatRatio(r.volatility?.calmar_ratio?.p50),
            },
            {
              title: "溃疡指数 P50 / P90",
              render: (_, r) =>
                `${formatRatio(r.volatility?.ulcer_index?.p50)} / ${formatRatio(r.volatility?.ulcer_index?.p90)}`,
            },
          ]}
        />
      </section>

      <section className="dca-rolling-section" aria-label="相对常规定投与路径风险">
        <h3>超额收益与路径风险</h3>
        <p>同起点、同期限比较，实际投入可能不同。</p>
        <Table
          rowKey="strategy"
          size="small"
          dataSource={rows}
          pagination={false}
          scroll={{ x: 1050 }}
          columns={[
            { title: "算法", dataIndex: "strategy", render: (v) => ROLLING_STRATEGIES.find((s) => s.key === v)?.label },
            { title: "跑赢常规比例", render: (_, r) => formatPercent(r.paired?.outperform_rate_pct) },
            {
              title: "赢 / 平 / 输",
              render: (_, r) => (r.paired ? `${r.paired.outperform_count} / ${r.paired.tie_count} / ${r.paired.underperform_count}` : "—"),
            },
            {
              title: "配对 / 排除",
              render: (_, r) => (r.paired ? `${r.paired.sample_count} / ${r.paired.excluded_count}` : "—"),
            },
            { title: "收益率差中位数（百分点）", render: (_, r) => formatNumber(r.paired?.median_return_gap_pp) },
            { title: "净投入差中位数", render: (_, r) => formatNumber(r.paired?.median_net_contribution) },
          ]}
        />
        <Table
          rowKey="strategy"
          size="small"
          dataSource={rows}
          pagination={false}
          scroll={{ x: 1300 }}
          columns={[
            { title: "算法", dataIndex: "strategy", render: (v) => ROLLING_STRATEGIES.find((s) => s.key === v)?.label },
            {
              title: "最大浮亏 P50 / P90 / 最大值",
              render: (_, r) =>
                `${formatNumber(r.risk?.max_loss_amount.p50)} / ${formatNumber(r.risk?.max_loss_amount.p90)} / ${formatNumber(r.risk?.max_loss_amount.maximum)}`,
            },
            {
              title: "最大本金亏损 P90 / 最大值",
              render: (_, r) => `${formatPercent(r.risk?.max_loss_pct.p90)} / ${formatPercent(r.risk?.max_loss_pct.maximum)}`,
            },
            {
              title: "净值回撤 P90 / 最大值",
              render: (_, r) => `${formatPercent(r.risk?.max_drawdown_pct.p90)} / ${formatPercent(r.risk?.max_drawdown_pct.maximum)}`,
            },
            {
              title: "最长亏损天数 P50 / P90 / 最大值",
              render: (_, r) =>
                `${formatNumber(r.risk?.longest_loss_days.p50)} / ${formatNumber(r.risk?.longest_loss_days.p90)} / ${formatNumber(r.risk?.longest_loss_days.maximum)}`,
            },
            {
              title: "回本天数 P50 / P90",
              render: (_, r) => `${formatDays(r.recovery?.p50_days ?? r.risk?.first_recovery_days.p50)} / ${formatDays(r.recovery?.p90_days ?? r.risk?.first_recovery_days.p90)}`,
            },
            {
              title: "已回本 / 未回本",
              render: (_, r) =>
                r.recovery ? `${r.recovery.recovered_count} / ${r.recovery.unrecovered_count}` : r.risk ? `${r.risk.first_recovered_count} / ${r.risk.first_unrecovered_count}` : "—",
            },
            {
              title: "到期仍亏损 / 曾亏损",
              render: (_, r) =>
                r.risk ? `${r.risk.unrecovered_count} / ${r.risk.loss_path_count}（${formatPercent(r.risk.unrecovered_rate_pct)}）` : "—",
            },
          ]}
        />
      </section>

      </>}
      {tab === "extremes" && <>
      <DcaRollingExtrema
        rows={rows}
        months={months}
        strategy={workspace.selectedStrategy}
        currency={result.currency}
        onSelect={selectWindow}
      />
      <section className="dca-rolling-section">
        <h3>不可评估样本</h3>
        {ROLLING_STRATEGIES.map((strategy) => {
          const row = rows.find((item) => item.strategy === strategy.key);
          return (
            <details key={strategy.key}>
              <summary>
                {strategy.label} · 不可评估 {row?.unavailable_count ?? 0} 个
              </summary>
              {!row?.unavailable_count && <p>本期限没有不可评估起点。</p>}
              {Object.entries(row?.unavailable_reasons ?? {}).map(([reason, count]) => (
                <p key={reason}>
                  {reason}（{count} 个起点）
                </p>
              ))}
              {row && !row.threshold_eligible && (
                <p>本期限有效样本不足、起点跨度不足一年或存在不可评估起点，不用于确认盈利门槛。</p>
              )}
            </details>
          );
        })}
      </section>

      </>}

      <details className="dca-rolling-method">
        <summary>计算说明与参数</summary>
        <p>跑赢比例按同起点、同期限的收益率逐一配对，只有两者均有效才计入；并非等本金比较。收益率差在 1e-8 个百分点以内记为持平。</p>
        <p>
          回本周期统计所有发生亏损（或带入期初浮亏持仓）且在期限内成功回本的窗口；未回本窗口计入未回本比例，不混入回本天数分位数。自然日计时。
        </p>
        <p>盈利按期末持仓市值＋剩余现金计算，含股息、买入费用与滑点，未模拟期末卖出。各期限的可成熟起点数量不同，缺少数据的期限保留空档。</p>
        <p>
          每个本地交易日起点等权计算，从 3 个月起按月检验（3 / 6 / 12 / 24 / 36 / 60 个月等任意期限）；自然月到期后遇休市顺延到首个交易日。窗口相互重叠，比例不代表相互独立的试验概率。
        </p>
        <p>
          门槛至少需要 {result.threshold_min_samples} 个有效起点、起点跨度 {result.threshold_min_entry_span_days}{" "}
          天，并且该期限没有不可评估起点。“持续全盈利”还要求所有更长期限的已成熟窗口也盈利，不能据此确定未来保证盈利的持有时长。
        </p>
        <p>
          {investmentModeLabel(result.parameters.investment_mode)} · {formatScheduleSummary(result.parameters)} ·{" "}
          {result.parameters.investment_mode !== "quantity"
            ? `基准金额 ${result.parameters.base_amount == null ? "各起点一手含费金额" : formatNumber(result.parameters.base_amount)}`
            : `基准股数 ${result.parameters.base_quantity == null ? "标的最小买入单位" : formatNumber(result.parameters.base_quantity)}`}{" "}
          · 费率 {result.parameters.fee_rate_bps} bp / 最低 {result.parameters.minimum_fee} · 均线参考 {result.parameters.reference_symbol} /{" "}
          {result.parameters.ma_window} 日{openingSummary ? ` · ${openingSummary}` : ""}。
        </p>
      </details>
    </>
  );
}

export function DcaRollingPanel({ workspace, expanded = false }: { workspace: DcaWorkspace; expanded?: boolean }) {
  const study = workspace.rollingWorkspace;
  const [draftStep, setDraftStep] = useState<RollingStartStep | null>(null);
  const context = study.context;
  const running = study.status === "running";
  const settingsOpen = workspace.panelView === "settings";
  const displayResult = study.displayResult;
  const estimated = context?.estimated_ms ?? 0;
  const dailyMs = study.startStep === "daily" ? estimated : estimated * 5;
  const weeklyMs = study.startStep === "weekly" ? estimated : estimateWeeklyMs(estimated);
  const showRunningWeeklySwitch = running && study.startStep === "daily" && (study.remaining_ms ?? estimated) > 2500;
  const edit = () => workspace.openPanel("settings", { mode: "rolling" });
  function runWithStep(step: RollingStartStep) {
    if (running) study.cancel();
    if (step === study.startStep) study.begin();
    else { study.requestNextRun(); study.setStartStep(step); }
  }
  return (
    <section className={`dca-rolling-study${expanded ? " is-expanded" : ""}`} data-testid="dca-rolling-study" aria-label="定投滚动历史回测">
      {settingsOpen && <DcaSettingsForm
        key={workspace.symbol}
        surface="kline-rolling"
        parameters={study.parameters}
        quantityReference={null}
        orderRule={context?.order_rule}
        currency={displayResult?.currency ?? "交易币种"}
        disabled={running}
        submitLabel="应用并计算"
        sharedSyncSlot={{ shared: workspace.state.sharedParameters, onSharedChange: workspace.setSharedParameters }}
        rollingSlot={{ startStep: draftStep ?? study.startStep, onStartStepChange: setDraftStep,
          estimatedDailyMs: context ? dailyMs : null, estimatedWeeklyMs: context ? weeklyMs : null }}
        draftState={{ value: study.draft ?? study.parameters, onChange: study.setDraft }}
        onApply={parameters => {
          const step = draftStep ?? study.startStep;
          const changed = step !== study.startStep || JSON.stringify(parameters) !== JSON.stringify(study.parameters);
          const ready = context?.status === "ready";
          if (changed && (step === "weekly" || ready && context.auto_allowed)) study.requestNextRun();
          if (step !== study.startStep) study.setStartStep(step);
          study.setParameters(parameters);
          setDraftStep(null);
          workspace.openPanel("data", { mode: "rolling" });
          if (!changed && ready && context.auto_allowed) study.begin();
        }}
        onCancel={() => { setDraftStep(null); study.setDraft(null); workspace.openPanel("data", { mode: "rolling" }); }}
      />}
      {!settingsOpen && study.status === "loading" && <div role="status"><Spin size="small" /> 正在读取完整历史并估算耗时…</div>}
      {!settingsOpen && (study.status === "ready" || study.status === "cancelled") && context?.status === "ready" && <section className="dca-rolling-gate-card" aria-label="滚动回测计算选项">
        <strong>{study.isStale ? "重新计算已更新的参数" : "计算完整历史样本"}</strong>
        <span>{context.data_start_date} ～ {context.data_end_date} · {context.bar_count.toLocaleString()} 根日线</span>
        <div className="dca-rolling-actions">
          <Button type="primary" onClick={() => runWithStep("weekly")}>每周快速立即计算（约 {(weeklyMs / 1000).toFixed(1)}s，推荐）</Button>
          <Button onClick={() => runWithStep("daily")}>每日精确完整计算（约 {(dailyMs / 1000).toFixed(1)}s）</Button>
        </div>
      </section>}
      {running && (
        <section className="dca-rolling-progress" aria-label="滚动定投计算进度" role="status">
          <Progress percent={Math.floor(study.progress_pct)} />
          <p>
            {study.stage === "preparing" ? "正在准备计算…" : study.stage === "summarizing" ? "正在汇总结果…" : "正在计算…"}
            {study.stage === "computing" && study.remaining_ms != null && study.remaining_ms > 0
              ? ` 预计还需 ${Math.max(1, Math.ceil(study.remaining_ms / 1000))} 秒`
              : ""}
          </p>
          <p>
            已完成 {study.completed.toLocaleString()} / {study.total.toLocaleString()} 个起点 · 已用时{" "}
            {(study.elapsed_ms / 1000).toFixed(1)} 秒 · 后台继续计算
          </p>
          <div className="dca-rolling-progress-actions">
            <Button size="small" onClick={study.cancel}>
              取消滚动计算
            </Button>
            {showRunningWeeklySwitch && (
              <Button size="small" type="primary" ghost onClick={() => runWithStep("weekly")}>
                切换每周快速（提速 ~4-5 倍）
              </Button>
            )}
          </div>
        </section>
      )}
      {study.status === "cancelled" && <p role="status">计算已取消，未生成结果。</p>}
      {study.error && (
        <Alert
          type="error"
          showIcon
          title="滚动回测暂不可用"
          description={study.error}
          action={
            <Button size="small" onClick={study.retry}>
              重试计算
            </Button>
          }
        />
      )}
      {study.status === "insufficient" && <Empty description={context?.reason ?? "历史不足 3 个月，无法进行滚动回测。"} />}
      <div hidden={settingsOpen}>
        {displayResult ? (
          <div className={study.isStale ? "dca-rolling-results-wrap is-recomputing" : "dca-rolling-results-wrap"}>
            <div className="dca-rolling-actions">
              <Button size="small" disabled={running} onClick={edit}>
                修改回测参数
              </Button>
              <Button size="small" disabled={running} onClick={study.retry}>
                检查行情并更新
              </Button>
            </div>
            <Results key={displayResult.fingerprint} result={displayResult} workspace={workspace} />
          </div>
        ) : (
          !running && study.status !== "ready" && study.status !== "loading" && (
            <Empty description="请设置参数并开始滚动回测。" />
          )
        )}
      </div>
      <p className="dca-rolling-disclaimer">以上均为历史真实行情回测统计，不代表未来收益表现</p>
    </section>
  );
}
