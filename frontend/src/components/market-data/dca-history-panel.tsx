"use client";

import { investmentModeLabel } from "@/lib/dca-investment-mode";
import { Alert, Button, Radio, Skeleton, Table } from "antd";
import type { TableColumnsType } from "antd";
import type { DcaEquityPoint } from "@/lib/api-types/dca";
import { useDcaComparison } from "@/hooks/use-dca-comparison";
import { DcaEquityChart } from "./dca-equity-chart";
import { DcaComparisonChart } from "./dca-comparison-chart";
import { DcaExecutionRecords } from "./dca-execution-records";
import { DcaExecutionRules } from "./dca-allocation-details";
import { DCA_STRATEGIES, formatQuantity, formatNumber, formatPercent, returnClass, signedNumber, strategyLabel } from "./dca-format";
import { DcaSettingsForm } from "./dca-settings-form";
import { DcaFormulaPopover } from "./dca-formula-popover";
import { DcaAccountAnalysis } from "./dca-account-analysis";
import { DcaModeComparison } from "./dca-mode-comparison";
import { DcaIntervalExposure } from "./dca-interval-exposure";
import { DcaPerformanceSummary } from "./dca-performance-summary";
import type { DcaWorkspace } from "@/hooks/use-dca-workspace";
import { DcaPanelContent } from "./dca-panel-navigation";

export function DcaHistoryPanel({ workspace }: { workspace: DcaWorkspace }) {
  const { parameters, comparison, details: resource, setParameters: onParametersChange, setStrategy: onStrategyChange } = workspace;
  const request = workspace.request!;
  const strategy = workspace.strategy;
  const settingsOpen = workspace.panelView === "settings";
  const onSettingsChange = (open: boolean) => workspace.openPanel(open ? "settings" : "data");
  const tab = workspace.state.tabs.history;
  const charts = useDcaComparison({ ...request, include_curves: true }, workspace.mode === "history" && workspace.panelOpen);
  const summaries = charts.data ?? comparison.data;
  const data = resource.data;
  const result = data?.result ?? summaries?.strategies.find((r) => r.strategy === strategy);
  const currency = summaries?.currency || data?.currency || "币种待确认";
  const amountMode = request.investment_mode !== "quantity";
  const effectiveAmount = request.base_amount ?? summaries?.parameters.base_amount ?? data?.parameters.base_amount ?? null;
  const effectiveQuantity = request.base_quantity ?? summaries?.parameters.base_quantity ?? data?.parameters.base_quantity ?? null;
  const quantityReference = summaries?.quantity_reference ?? data?.quantity_reference ?? null;
  const rule = summaries?.order_rule ?? data?.order_rule;
  const label = strategyLabel(strategy, request.reference_symbol);
  const formulaSettings = { baseQuantity: effectiveQuantity, maWindow: request.ma_window, danjuanMode: request.danjuan_mode,
    feeRate: request.fee_rate_bps,
    minimumFee: request.minimum_fee, orderRule: rule, parameters: { ...request, base_amount: effectiveAmount }, currency };
  const weekly = (days: number[]) => days.map((d) => `周${["一", "二", "三", "四", "五", "六", "日"][d - 1]}`).join("、");
  const schedule = request.frequency === "monthly" ? `每月 ${request.month_day} 日` : weekly(request.weekdays);
  const equityColumns: TableColumnsType<DcaEquityPoint> = [
    { title: "交易日", dataIndex: "date", width: 110 },
    { title: "当日注资", dataIndex: "contribution", align: "right", render: formatNumber },
    { title: "每日盈亏", dataIndex: "daily_profit", align: "right", render: formatNumber },
    { title: "每日收益率", dataIndex: "daily_return_pct", align: "right", render: formatPercent },
    { title: "累计注资", dataIndex: "invested_amount", align: "right", render: formatNumber },
    { title: "持仓市值", dataIndex: "market_value", align: "right", render: formatNumber },
    { title: "现金余额", dataIndex: "cash_balance", align: "right", render: formatNumber },
    { title: "总资产", dataIndex: "total_assets", align: "right", render: formatNumber },
    { title: "累计收益", dataIndex: "profit", align: "right", render: (v) => <span className={returnClass(v)}>{formatNumber(v)}</span> },
    { title: "单位净值", dataIndex: "unit_nav", align: "right", render: (v: number | null) => v?.toFixed(4) ?? "—" },
    { title: "净值回撤", dataIndex: "drawdown_pct", align: "right", render: formatPercent },
  ];
  const secondary = [
    ["累计收益率", formatPercent(result?.return_pct)], ["资金加权年化", formatPercent(result?.xirr_pct)],
    ["累计注资", formatNumber(result?.invested_amount)], ["期末总资产", formatNumber(result?.final_value)],
    ["持仓市值", formatNumber(result?.market_value)], ["现金余额", formatNumber(result?.cash_balance)],
    ...(amountMode ? [["基础投入", formatNumber(result?.base_contributions)], ["累计额外补资", formatNumber(result?.supplemental_contributions)], ["待买预算", formatNumber(result?.budget_cash)]] : [["计划股数", formatQuantity(result?.planned_units)], ["零散结转股数", formatQuantity(result?.pending_units)]]),
    ["累计买入金额", formatNumber(result?.purchase_amount)], ["累计费用", formatNumber(result?.fees)],
    ["成交股数", formatQuantity(result?.filled_units)], ["交易未成交股数", formatQuantity(result?.unfilled_units)],
    ["现金股息", formatNumber(result?.dividend_income)],
  ];
  const overview = <>
      <Radio.Group className="kline-dca-strategy-selector" aria-label="定投策略" value={strategy} onChange={(e) => onStrategyChange(e.target.value)}>
        {DCA_STRATEGIES.map((key) => { const row = summaries?.strategies.find((r) => r.strategy === key); return <Radio.Button key={key} value={key} aria-label={strategyLabel(key, request.reference_symbol)}>
          <span className="kline-dca-strategy-content"><span className="kline-dca-strategy-name">{strategyLabel(key, request.reference_symbol)}{key === "fixed" && <em>基准</em>}</span>
          <strong className={returnClass(row?.return_pct)}>{comparison.loading && !charts.data ? "计算中…" : formatPercent(row?.return_pct)}</strong>
          <small>{row?.status === "ok" ? key === "fixed" ? `模拟买入 ${row.buy_count} 次` : `较基准 ${signedNumber(row.excess_return_pp)} 个百分点` : row?.reason ?? "等待计算结果"}</small></span>
        </Radio.Button>; })}
      </Radio.Group>
      <div className="kline-dca-selected-strategy"><DcaFormulaPopover strategy={strategy} settings={formulaSettings} />
        <span>{strategy === "alipay" ? `交易 ${request.symbol} · 信号参考 ${request.reference_symbol} · ${request.ma_window} 日均线` : `标的 ${request.symbol}`}</span>
        <span>交易未成交 {formatQuantity(result?.unfilled_units)} 股 · 跳过 {result?.skip_count ?? "—"} 次</span></div>
      <dl className="kline-dca-primary-metrics" aria-label={`${label}收益汇总`}>
        <div><dt>累计收益 · {currency}</dt><dd className={returnClass(result?.profit)}>{formatNumber(result?.profit)} <small title="收益金额 / 累计注资">{formatPercent(result?.return_pct)}</small></dd></div>
        <div><dt>相对常规定投 · {currency}</dt><dd className={returnClass(result?.excess_profit)}>{signedNumber(result?.excess_profit)}</dd></div>
        <div><dt>当前仓位</dt><dd>{formatPercent(result?.position_pct)}</dd></div>
        <div><dt>最大净值回撤</dt><dd>{formatPercent(result?.max_drawdown_pct)}</dd></div>
      </dl>
      {amountMode && <p aria-label="自动补资汇总">基础投入 {formatNumber(result?.base_contributions)} ＋ 累计额外补资 {formatNumber(result?.supplemental_contributions)} ＝ 累计注资 {formatNumber(result?.invested_amount)} {currency}。</p>}
      {result?.status === "unavailable" && <Alert type="info" showIcon title={`${label}暂不可计算`} description={result.reason} />}
      {result?.status === "empty" && <Alert type="info" title={result.reason ?? "区间内尚无注资"} />}
      {comparison.error && <Alert type="error" title="策略对比加载失败" description={comparison.error} action={<Button onClick={comparison.refresh}>重试对比</Button>} />}

      <DcaPerformanceSummary result={result} currency={currency}
        loading={!result && (resource.loading || comparison.loading || charts.loading)}
        error={!result && Boolean(resource.error || comparison.error || charts.error)} />
      {summaries && <DcaIntervalExposure data={summaries} selectedStrategy={strategy} onSelect={workspace.setSelectedStrategy} />}
      {charts.error ? <Alert type="error" title="对比曲线加载失败" description={charts.error} action={<Button onClick={charts.refresh}>重试曲线</Button>} />
        : charts.data ? <DcaComparisonChart data={charts.data} /> : <Skeleton active paragraph={{ rows: 5 }} />}
      <details className="kline-dca-explanation"><summary>资金与收益明细</summary>
        <p>补资按每期超过基准金额的部分累计，少投期节省金额不抵扣。</p>
        <dl className="kline-dca-detail-metrics" aria-label={`${label}资金明细`}>{secondary.map(([name, value]) => <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}</dl>
        <p>{request.investment_mode === "ideal_amount" ? "全额按收盘价买入小数份额，忽略交易规则，费用与滑点为 0。" : amountMode ? "按策略建议金额足额注资，未使用预算结转。" : "仅零散股数累计到下期，交易限制导致的未成交不自动追单。"}各算法实际投入可能不同。</p>
        <p>资金加权年化按外部注资与期末总资产计算；短区间年化可能放大波动。{result?.xirr_reason}</p>
      </details>
    </>;

  return <section aria-label="历史定投分析">
    {!settingsOpen && workspace.state.historyDraft && JSON.stringify(workspace.state.historyDraft) !== JSON.stringify(parameters) && <Alert type="info" title="参数未应用，显示上次结果" />}
    <div className="kline-dca-context-chips"><span>{investmentModeLabel(request.investment_mode)}</span><span>{amountMode ? `基准金额 ${formatNumber(effectiveAmount)} ${currency}` : `基准股数 ${formatQuantity(effectiveQuantity)}`}</span><span>买入：{schedule}</span>
      <span>{request.investment_mode === "ideal_amount" ? "理想收盘价 · 小数份额" : request.execution_mode === "close" ? "收盘价模拟" : "受限收盘模拟"}</span><span>{request.investment_mode === "ideal_amount" ? "费用与滑点为 0" : request.fee_rate_bps || request.minimum_fee ? `${request.fee_rate_bps} bp · 最低 ${formatNumber(request.minimum_fee)}` : "未计费用"}</span>
      {(summaries?.valuation_date ?? data?.valuation_date) && <span>估值 {summaries?.valuation_date ?? data?.valuation_date}</span>}
      {rule && request.investment_mode !== "ideal_amount" && <span>最少 {rule.minimum_quantity.toLocaleString()} 股（份）</span>}</div>
    {settingsOpen ? <DcaSettingsForm parameters={request} quantityReference={quantityReference} orderRule={rule} currency={currency}
      onCancel={() => { workspace.update({ historyDraft: null }); onSettingsChange(false); }} onApply={(parameters) => { onParametersChange(parameters); workspace.update({ historyDraft: null }); workspace.openPanel("data", { tab: "overview" }); }}
      draftState={{ value: workspace.state.historyDraft ?? parameters, onChange: (historyDraft) => workspace.update({ historyDraft }) }} /> : <>
      {resource.error && <Alert type="error" title="明细暂不可用" description={resource.error} action={<Button onClick={resource.refresh}>重试明细</Button>} />}
      <DcaPanelContent activeKey={tab} items={[
        { key: "overview", children: overview },
        { key: "risk", children: data ? <DcaAccountAnalysis data={data} /> : <p>正在等待账户明细。</p> },
        { key: "modes", children: <DcaModeComparison request={request} active={workspace.mode === "history" && workspace.panelOpen && tab === "modes"} /> },
        { key: "transactions", children: resource.error ? <p>请重试加载明细。</p>
          : data ? <DcaExecutionRecords data={data} automaticBase={request.base_quantity == null} view={workspace.recordView("history")} onChange={(patch) => workspace.updateRecordView("history", patch)} onLocate={workspace.locateTrade} /> : <Skeleton active /> },
        { key: "assets", children: resource.error ? <p>请重试加载明细。</p> : data ? <section aria-label="定投收益记录">
          <DcaEquityChart points={data.equity_curve} currency={currency} />
          <Table<DcaEquityPoint> key={`${strategy}:${JSON.stringify(request)}`} rowKey="date" columns={equityColumns} dataSource={[...data.equity_curve].reverse()} size="small" scroll={{ x: 1050 }}
            pagination={{ current: workspace.assetPage("history"), onChange: (page) => workspace.setAssetPage("history", page), pageSize: 10, showSizeChanger: false, hideOnSinglePage: true }} />
        </section> : <Skeleton active /> },
        { key: "funding", children: data ? <DcaExecutionRules data={data} automaticBase={request.base_quantity == null} /> : <p>请先加载策略明细。</p> },
      ]} />

    </>}
    {!settingsOpen && tab === "funding" && strategy === "alipay_change" && <details className="kline-dca-explanation"><summary>涨跌幅扣款规则与来源</summary>
      <p>按计划前股价相对含费持仓成本的涨跌，取所选基准金额或股数的 50%～200%；依据<a href="https://render.alipay.com/p/c/18cel0sufksg?enableWK=YES" target="_blank" rel="noreferrer">支付宝涨跌幅定投说明</a>模拟，分红当期暂停。共享端点进入较远档、首笔 1 倍为项目约定。使用标的收盘价模拟，未完整复现场外基金净值、确认和申购限额规则。</p>
    </details>}
    <details hidden={settingsOpen || tab !== "funding"} className="kline-dca-explanation"><summary>计算说明</summary>
      <p>{amountMode ? `每期基准金额 ${formatNumber(effectiveAmount)} ${currency}，按策略建议自动补资` : `每期基准股数 ${formatQuantity(effectiveQuantity)} 股（份）`}；买入日程：{schedule}。</p>
      {quantityReference && <p>参考价格：{quantityReference.price_date}，{formatNumber(quantityReference.price)}；基准数量对应金额约 {formatNumber(quantityReference.estimated_amount)} {currency}，仅供参考。</p>}
      {rule && request.investment_mode !== "ideal_amount" && <p>{rule.source} · 最少 {rule.minimum_quantity} 股（份），递增 {rule.quantity_step}{rule.maximum_quantity ? `，单笔上限 ${rule.maximum_quantity.toLocaleString()}` : ""}。<a href={rule.source_url} target="_blank" rel="noreferrer">规则来源</a></p>}
      <p>累计收益率＝（总资产－累计注资）÷累计注资；总资产包含持仓与现金。{amountMode ? "实际投入为策略建议金额，包含已买入金额、费用与待买预算。" : "实际投入为成交额加费用。"}股息现金独立保留。</p>
      <p>先按收盘价计算原持仓变化，注资按该时点净值进入，再计交易成本；净值回撤不受追加本金掩盖。区间开始时重建账户和成本，初始持股为零。</p>
      {request.investment_mode === "ideal_amount" ? <p>理想模式全额买入小数份额，不考虑整手、成交量和价格上限，费用与滑点为 0。</p> : <p>滑点 {request.slippage_bps} bp，参与率 {request.volume_participation_pct}%。{request.execution_mode === "bounded_close" ? `上限＝前一交易日股价×(1+${request.price_limit_bps}/10000)，超价不买入。` : "以执行日收盘价加滑点模拟数量和金额。"}未模拟盘口排队与逐笔成交。</p>}
      <p>参考均线使用复权日线；买入与估值还原拆股单位，股息近似在除息日到账；实际交易模式的交易单位按当前规则重放。金额为 {currency}，不做汇率转换。</p>
    </details>
  </section>;
}
