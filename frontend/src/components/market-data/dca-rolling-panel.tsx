"use client";
import { investmentModeLabel } from "@/lib/dca-investment-mode";
import { useLayoutEffect, useMemo, useRef, useState } from "react";
import { Alert, Button, Empty, Progress, Select, Spin, Table } from "antd";
import { ThemedECharts } from "@/components/themed-echarts";
import type { DcaWorkspace } from "@/hooks/use-dca-workspace";
import { useDcaResource } from "@/hooks/use-dca-comparison";
import type { DcaDetailsResponse } from "@/lib/api-types/dca";
import { DcaSettingsForm } from "./dca-settings-form";
import { buildRollingChart, defaultRollingMonths, rollingDuration, ROLLING_STRATEGIES, type RollingResult } from "@/lib/dca-rolling";
import { formatNumber, formatPercent } from "./dca-format";
import { DcaAccountAnalysis } from "./dca-account-analysis";
import { DcaTimeExposure } from "./dca-time-exposure";
import { DcaPerformanceSummary } from "./dca-performance-summary";
import { DcaRollingExtrema, type RollingWindowSelection } from "./dca-rolling-extrema";

function WindowDetails({ result, selection, onClose }: { result: RollingResult; selection: RollingWindowSelection; onClose: () => void }) {
  const resource = useDcaResource<DcaDetailsResponse>("/api/market-data/dca-details", {
    symbol: result.symbol, ...result.parameters, start_date: selection.window.start_date, end_date: selection.window.end_date, strategy: selection.strategy,
  }, true);
  return <section className="dca-rolling-window-detail" aria-label="胜率窗口明细">
    <h3>{ROLLING_STRATEGIES.find(row => row.key === selection.strategy)?.label} · {selection.label}</h3>
    <p>{selection.window.start_date} ～ {selection.window.end_date} · 按胜率参数回放</p>
    <Button size="small" onClick={onClose}>返回胜率结果</Button>
    {resource.loading && <Spin size="small" />}
    {resource.error && <Alert type="error" title={resource.error} action={<Button size="small" onClick={resource.refresh}>重试窗口</Button>} />}
    {resource.data && <dl className="kline-dca-primary-metrics" aria-label="窗口期末结果"><div><dt>期末收益率</dt><dd>{formatPercent(resource.data.result.return_pct)}</dd></div>
      <div><dt>期末收益 · {result.currency}</dt><dd>{formatNumber(resource.data.result.profit)}</dd></div></dl>}
    <DcaPerformanceSummary result={resource.data?.result} currency={result.currency} loading={resource.loading} error={Boolean(resource.error)} />
    {resource.data && <><p>资金加权年化 XIRR：{formatPercent(resource.data.result.xirr_pct)}</p><DcaAccountAnalysis data={resource.data} /></>}
    {resource.data && <><p>累计注资 {formatNumber(resource.data.result.invested_amount)}，其中额外补资 {formatNumber(resource.data.result.supplemental_contributions)}，待买预算 {formatNumber(resource.data.result.budget_cash)}，盈亏 {formatNumber(resource.data.result.profit)} {result.currency}。</p>
      <Table rowKey="sequence" size="small" pagination={{ pageSize: 10 }} scroll={{ x: 650 }} dataSource={resource.data.transactions}
        columns={[{ title: "计划日期", dataIndex: "trade_date" }, { title: "状态", dataIndex: "status", render: (value: string) => value === "filled" ? "模拟买入" : "跳过买入" },
          { title: "本期注资", dataIndex: "contribution", render: formatNumber }, { title: "额外补资", dataIndex: "supplemental_contribution", render: formatNumber }, { title: "买入金额", dataIndex: "amount", render: formatNumber }, { title: "费用", dataIndex: "fee", render: formatNumber },
          { title: "份额", dataIndex: "units", render: formatNumber }, { title: "剩余现金", dataIndex: "cash_balance", render: formatNumber }]} /></>}
  </section>;
}

function Results({ result, workspace }: { result: RollingResult; workspace: DcaWorkspace }) {
  const [selection, setSelection] = useState<RollingWindowSelection | null>(null);
  const originScroll = useRef(0);
  const restoring = useRef(false);
  const [months, setMonths] = useState(() => defaultRollingMonths(result));
  const option = useMemo(() => buildRollingChart(result), [result]);
  const rows = result.duration_rows.find(row => row.months === months)?.strategies ?? [];
  const selectWindow = (value: RollingWindowSelection) => {
    originScroll.current = document.querySelector("#dca-research-panel .dca-research-body")?.scrollTop ?? 0;
    setSelection(value);
  };
  useLayoutEffect(() => {
    const body = document.querySelector("#dca-research-panel .dca-research-body");
    if (body && (selection || restoring.current)) body.scrollTop = selection ? 0 : originScroll.current;
    restoring.current = false;
  }, [selection]);
  if (selection) return <WindowDetails result={result} selection={selection} onClose={() => { restoring.current = true; setSelection(null); }} />;
  return <>
    <div className="dca-rolling-result-meta"><strong>{result.symbol} · {result.data_start_date} 至 {result.data_end_date}</strong>
      <span>{result.bar_count.toLocaleString()} 根日线 · {result.eligible_starts.toLocaleString()} 个可成熟起点 · {result.cached ? "已复用缓存" : `计算 ${(result.elapsed_ms / 1000).toFixed(2)} 秒`}</span></div>
    <div className="dca-rolling-duration"><label>持有期限<Select size="small" aria-label="定投胜率持有期限" showSearch optionFilterProp="label" value={months}
      onChange={setMonths} options={result.duration_rows.map(row => ({ value: row.months, label: `${rollingDuration(row.months)}（${row.months}个月）` }))} /></label>
      <span>期末账户盈亏 · 未扣卖出成本</span></div>
    <div className="dca-rolling-cards">{ROLLING_STRATEGIES.map(strategy => {
      const row = rows.find(item => item.strategy === strategy.key);
      const threshold = result.strategies.find(item => item.strategy === strategy.key);
      return <article key={strategy.key} className={workspace.selectedStrategy === strategy.key ? "is-selected" : ""} style={{ borderTopColor: strategy.color }} onClick={event => { const control = (event.target as HTMLElement).closest("button, a, [tabindex]"); if (!control || !event.currentTarget.contains(control)) workspace.setSelectedStrategy(strategy.key); }}><header><h3><button type="button" className="dca-algorithm-choice" aria-pressed={workspace.selectedStrategy === strategy.key} onClick={() => workspace.setSelectedStrategy(strategy.key)}>{strategy.label}</button></h3>
        <strong>{formatPercent(row?.win_rate_pct)}</strong></header><span>历史盈利比例 · {rollingDuration(months)}</span>
        <p>{row?.sample_count.toLocaleString() ?? 0} 个有效起点 / {row?.eligible_count.toLocaleString() ?? 0} 个可成熟起点</p>
        <dl><div><dt>首次达到 90%</dt><dd>{rollingDuration(threshold?.first_90_months ?? null)}</dd></div>
          <div><dt>历史首个全盈利期限</dt><dd>{rollingDuration(threshold?.first_all_win_months ?? null)}</dd></div>
          <div><dt>历史持续全盈利门槛</dt><dd>{rollingDuration(threshold?.sustained_all_win_months ?? null)}</dd></div></dl>
      </article>;
    })}</div>
    <DcaRollingExtrema rows={rows} months={months} strategy={workspace.selectedStrategy} currency={result.currency} onSelect={selectWindow} />
    <DcaTimeExposure rows={rows} months={months} selectedStrategy={workspace.selectedStrategy} onSelect={workspace.setSelectedStrategy} />
    <section className="dca-rolling-section"><h3>期限与历史盈利比例</h3><p>点击曲线切换期限</p>
      <ThemedECharts className="dca-rolling-chart" option={option} notMerge onEvents={{ click: (event: { dataIndex?: number }) => {
        if (event.dataIndex != null && result.duration_rows[event.dataIndex]) setMonths(result.duration_rows[event.dataIndex].months);
      } }} /></section>
    <section className="dca-rolling-section"><h3>{rollingDuration(months)}的结果分布</h3>
      <div className="dca-rolling-table-scroll"><table className="data-table"><thead><tr><th>算法</th><th>盈利 / 持平 / 亏损</th><th>中位收益</th><th>P10～P90</th><th>最差收益</th><th>最佳收益</th><th>有效起点范围</th></tr></thead>
        <tbody>{ROLLING_STRATEGIES.map(strategy => {
          const row = rows.find(item => item.strategy === strategy.key);
          return <tr key={strategy.key}><td>{strategy.label}</td><td>{row?.win_count ?? 0} / {row?.flat_count ?? 0} / {row?.loss_count ?? 0}</td>
            <td>{formatPercent(row?.median_return_pct)}</td><td>{formatPercent(row?.p10_return_pct)} ～ {formatPercent(row?.p90_return_pct)}</td>
            <td className={(row?.worst_return_pct ?? 0) < 0 ? "down-value" : "up-value"}>{formatPercent(row?.worst_return_pct)}</td>
            <td>{formatPercent(row?.best_return_pct)}</td><td>{row?.first_start ?? "—"} ～ {row?.last_start ?? "—"}</td></tr>;
        })}</tbody></table></div>
    </section>
    <section className="dca-rolling-section" aria-label="相对常规定投与路径风险"><h3>超额收益与风险</h3>
      <p>同起点、同期限比较，实际投入可能不同。</p>
      <Table rowKey="strategy" size="small" dataSource={rows} pagination={false} scroll={{ x: 1050 }} columns={[
        { title: "算法", dataIndex: "strategy", render: v => ROLLING_STRATEGIES.find(s => s.key === v)?.label },
        { title: "跑赢常规比例", render: (_, r) => formatPercent(r.paired?.outperform_rate_pct) },
        { title: "赢 / 平 / 输", render: (_, r) => r.paired ? `${r.paired.outperform_count} / ${r.paired.tie_count} / ${r.paired.underperform_count}` : "—" },
        { title: "配对 / 排除", render: (_, r) => r.paired ? `${r.paired.sample_count} / ${r.paired.excluded_count}` : "—" },
        { title: "收益率差中位数（百分点）", render: (_, r) => formatNumber(r.paired?.median_return_gap_pp) },
        { title: "净投入差中位数", render: (_, r) => formatNumber(r.paired?.median_net_contribution) },
      ]} />
      <Table rowKey="strategy" size="small" dataSource={rows} pagination={false} scroll={{ x: 1300 }} columns={[
        { title: "算法", dataIndex: "strategy", render: v => ROLLING_STRATEGIES.find(s => s.key === v)?.label },
        { title: "最大浮亏 P50 / P90 / 最大值", render: (_, r) => `${formatNumber(r.risk?.max_loss_amount.p50)} / ${formatNumber(r.risk?.max_loss_amount.p90)} / ${formatNumber(r.risk?.max_loss_amount.maximum)}` },
        { title: "最大本金亏损 P90 / 最大值", render: (_, r) => `${formatPercent(r.risk?.max_loss_pct.p90)} / ${formatPercent(r.risk?.max_loss_pct.maximum)}` },
        { title: "净值回撤 P90 / 最大值", render: (_, r) => `${formatPercent(r.risk?.max_drawdown_pct.p90)} / ${formatPercent(r.risk?.max_drawdown_pct.maximum)}` },
        { title: "最长亏损天数 P50 / P90 / 最大值", render: (_, r) => `${formatNumber(r.risk?.longest_loss_days.p50)} / ${formatNumber(r.risk?.longest_loss_days.p90)} / ${formatNumber(r.risk?.longest_loss_days.maximum)}` },
        { title: "首次回本天数 P50 / P90", render: (_, r) => `${formatNumber(r.risk?.first_recovery_days.p50)} / ${formatNumber(r.risk?.first_recovery_days.p90)}` },
        { title: "首次已回本 / 未回本", render: (_, r) => r.risk ? `${r.risk.first_recovered_count} / ${r.risk.first_unrecovered_count}` : "—" },
        { title: "到期仍亏损 / 曾亏损", render: (_, r) => r.risk ? `${r.risk.unrecovered_count} / ${r.risk.loss_path_count}（${formatPercent(r.risk.unrecovered_rate_pct)}）` : "—" },
      ]} />
    </section>
    <section className="dca-rolling-section"><h3>不可评估样本</h3>
      {ROLLING_STRATEGIES.map(strategy => {
        const row = rows.find(item => item.strategy === strategy.key);
        return <details key={strategy.key}><summary>{strategy.label} · 不可评估 {row?.unavailable_count ?? 0} 个</summary>
          {!row?.unavailable_count && <p>本期限没有不可评估起点。</p>}
          {Object.entries(row?.unavailable_reasons ?? {}).map(([reason, count]) => <p key={reason}>{reason}（{count} 个起点）</p>)}
          {row && !row.threshold_eligible && <p>本期限有效样本不足、起点跨度不足一年或存在不可评估起点，不用于确认盈利门槛。</p>}
        </details>;
      })}</section>
    <details className="dca-rolling-method"><summary>计算说明与参数</summary>
      <p>跑赢比例按同起点、同期限的收益率逐一配对，只有两者均有效才计入；并非等本金比较。收益率差在 1e-8 个百分点以内记为持平。</p>
      <p>首次回本时间仅统计曾亏损且已首次回本的窗口；从未亏损和未回本窗口不混入分位数。回本后再次亏损仍计入到期亏损。风险按每日估值统计，自然日计时；到期未回本只代表截至该日期仍未回本。</p>
      <p>盈利按期末持仓市值＋剩余现金计算，含股息、买入费用与滑点，未模拟期末卖出。各期限的可成熟起点数量不同，缺少数据的期限保留空档。</p>
      <p>每个本地交易日起点等权计算，从 13 个月起按月检验；自然月到期后遇休市顺延到首个交易日。尚未到期的起点不混入该期限，未实际买入的窗口也不算盈利样本。窗口相互重叠，比例不代表相互独立的试验概率。</p>
      <p>门槛至少需要 {result.threshold_min_samples} 个有效起点、起点跨度 {result.threshold_min_entry_span_days} 天，并且该期限没有不可评估起点。“持续全盈利”还要求所有更长期限的已成熟窗口也盈利，只覆盖已检验的月度到期点，不能据此确定未来保证盈利的持有时长。</p>
      <p>{investmentModeLabel(result.parameters.investment_mode)} · {result.parameters.frequency === "weekly" ? `每周 ${result.parameters.weekdays.join("、")}` : `每月 ${result.parameters.month_day} 日`} · {result.parameters.investment_mode !== "quantity" ? `基准金额 ${result.parameters.base_amount == null ? "各起点一手含费金额" : formatNumber(result.parameters.base_amount)}` : `基准股数 ${result.parameters.base_quantity == null ? "标的最小买入单位" : formatNumber(result.parameters.base_quantity)}`}  · 费率 {result.parameters.fee_rate_bps} bp / 最低 {result.parameters.minimum_fee} · 均线参考 {result.parameters.reference_symbol} / {result.parameters.ma_window} 日。</p>
      <p>研究复用历史定投的金额或股数模式、成交量约束、交易单位、公司行动和前序价格决策规则，与图表缩放及模拟持仓无关。已计费用不含未配置税费及期末卖出成本。</p>
    </details>
  </>;
}

export function DcaRollingPanel({ workspace }: { workspace: DcaWorkspace }) {
  const study = workspace.rollingWorkspace;
  const [editing, setEditing] = useState(workspace.state.rolling.draft != null);
  const context = study.context;
  const seconds = ((context?.estimated_ms ?? 0) / 1000).toFixed(1);
  const running = study.status === "running";
  const settingsOpen = workspace.panelView === "settings";
  const edit = () => { setEditing(true); workspace.openPanel("settings", { mode: "rolling" }); };
  return <section className="dca-rolling-study" data-testid="dca-rolling-study" aria-label="定投胜率计算">
    <div hidden={!settingsOpen}>
      <p className="kline-dca-note">完整日线历史 · 持有 13 个月起 · 四算法对比</p>
      <div className="dca-rolling-actions"><Button size="small" disabled={running || study.status === "loading"} onClick={edit}>修改胜率参数</Button>
        <Button size="small" disabled={running} onClick={study.retry}>重新读取并计算</Button></div>
      <p>{investmentModeLabel(study.parameters.investment_mode)} · {study.parameters.frequency === "weekly" ? `每周 ${study.parameters.weekdays.join("、")}` : `每月 ${study.parameters.month_day} 日`} · {study.parameters.investment_mode !== "quantity" ? `基准金额 ${study.parameters.base_amount == null ? "各起点一手含费金额" : formatNumber(study.parameters.base_amount)}` : `基准股数 ${study.parameters.base_quantity == null ? "标的最小买入单位" : formatNumber(study.parameters.base_quantity)}`}  · 费率 {study.parameters.investment_mode === "ideal_amount" ? 0 : study.parameters.fee_rate_bps} bp / 最低 {study.parameters.investment_mode === "ideal_amount" ? 0 : study.parameters.minimum_fee} · 参考 {study.parameters.reference_symbol}。</p>
      {editing && <fieldset disabled={running}><DcaSettingsForm key={workspace.symbol} parameters={study.parameters} quantityReference={null} orderRule={context?.order_rule}
        currency="交易币种" submitLabel="保存胜率参数" submitHint="保存后点击开始计算" draftState={{ value: study.draft ?? study.parameters, onChange: study.setDraft }}
        onApply={parameters => { study.setParameters(parameters); setEditing(false); }} onCancel={() => { study.setDraft(null); setEditing(false); }} /></fieldset>}
      {study.status === "loading" && <div role="status"><Spin size="small" /> 正在读取完整历史并估算耗时…</div>}
      {context && <p>{context.data_start_date} 至 {context.data_end_date} · {context.bar_count.toLocaleString()} 根日线 · {context.eligible_starts.toLocaleString()} 个可成熟起点；预计约 {seconds} 秒。</p>}
      <Button type="primary" disabled={!context || context.status !== "ready" || running || editing} onClick={study.begin}>
        {running ? "胜率计算中…" : study.result ? "查看已计算结果" : "开始计算定投胜率"}</Button>
    </div>
    {running && <section className="dca-rolling-progress" aria-label="滚动定投计算进度" role="status"><Progress percent={Math.floor(study.progress_pct)} />
      <p>{study.stage === "preparing" ? "正在准备计算…" : study.stage === "summarizing" ? "正在汇总结果…" : "正在计算…"}
        {study.stage === "computing" && study.remaining_ms != null && study.remaining_ms > 0 ? ` 预计还需 ${Math.max(1, Math.ceil(study.remaining_ms / 1000))} 秒` : ""}
      </p>
      <p>已完成 {study.completed.toLocaleString()} / {study.total.toLocaleString()} 个起点 · 已用时 {(study.elapsed_ms / 1000).toFixed(1)} 秒 · 后台继续计算</p>
      <Button size="small" onClick={study.cancel}>取消胜率计算</Button></section>}
    {study.status === "cancelled" && <p role="status">计算已取消，未生成结果。</p>}
    {study.error && <Alert type="error" showIcon title="定投胜率暂不可用" description={study.error}
      action={<Button size="small" onClick={study.retry}>重试计算</Button>} />}
    {study.status === "insufficient" && <Empty description={context?.reason ?? "历史不足，无法研究超过一年的定投。"} />}
    <div hidden={settingsOpen}>
      {study.result ? <><div className="dca-rolling-actions"><Button size="small" onClick={edit}>修改胜率参数</Button><Button size="small" onClick={study.retry}>检查行情并更新</Button></div>
        <Results key={study.result.fingerprint} result={study.result} workspace={workspace} /></> : !running && <Empty description="请设置参数并开始计算。" />}
    </div>
    <p className="dca-rolling-disclaimer">历史胜率不代表未来表现</p>
  </section>;
}
