import type { DcaDetailsResponse, DcaTransaction } from "@/lib/api-types/dca";
import { formatQuantity, formatNumber, formatPercent } from "./dca-format";
type Context = { data: DcaDetailsResponse; automaticBase: boolean };
export function DcaExecutionRules({ data, automaticBase }: Context) {
  if (data.parameters.investment_mode !== "quantity") return <section aria-label="金额与成交规则">
    {data.opening_position && <p>期初持股 {formatQuantity(data.opening_position.units)}，成本 {formatNumber(data.opening_position.cost)}，市值 {formatNumber(data.opening_position.market_value)}。旧持仓不重复收费。</p>}
    <p>{data.parameters.investment_mode === "ideal_amount" ? "理想金额 · 小数份额。" : "定额金额 · 自动补足资金。"}每期基准 {formatNumber(data.parameters.base_amount)} {data.currency}。</p>
    <p>基础投入 {formatNumber(data.result.base_contributions)} ＋ 累计额外补资 {formatNumber(data.result.supplemental_contributions)} ＝ 新增投入 {formatNumber((data.result.base_contributions ?? 0) + (data.result.supplemental_contributions ?? 0))} {data.currency}。</p>
    <p>剩余待买预算 {formatNumber(data.result.budget_cash)} {data.currency}</p>
    <details className="kline-dca-explanation"><summary>计算说明</summary>
      <p>常规固定金额，均线和涨跌幅按档位倍数调整金额，蛋卷按目标市值调整金额。</p>
      <p>每期按策略建议金额足额注资；基础部分为建议金额与基准金额的较小值，额外补资为超过基准的部分。少投期节省金额不抵扣补资统计；它不是相对常规定投的净投入差额。</p>
      <p>{data.parameters.investment_mode === "ideal_amount" ? "买入份额＝计划金额÷当日收盘价，允许小数份额，计划资金全额买入；忽略整手、最低数量、单笔上限、成交量和价格上限，费用与滑点均为 0。" : "本期预算加上原待买预算，在含费预算内按交易单位向下取整买入。费用从预算支付；不足一手或交易限制未用完的预算保留到下一计划日。自动补资保证策略建议金额到位，不强行凑足一手。"}</p>
      <p>剩余待买预算 {formatNumber(data.result.budget_cash)}；股息现金独立留存，不抵扣注资。收益与 XIRR 计入全部实际注资，期末资产包括剩余现金；已有持仓按起点市值作为初始现金流。</p>
    </details>
  </section>;
  return <section className="kline-dca-quantity-rules" aria-label="数量与成交规则">
    <p>每期基准 {formatNumber(data.parameters.base_quantity)} 股（份），{automaticBase ? "按标的最小买入单位" : "自定义股数"}。四种算法独立调整数量，实际投入可能不同。</p>
    {data.opening_position && <p>期初持股 {formatQuantity(data.opening_position.units)}，成本 {formatNumber(data.opening_position.cost)}，市值 {formatNumber(data.opening_position.market_value)}。旧持仓不重复收费。</p>}
    <details className="kline-dca-explanation"><summary>计算说明</summary>
      <p>常规定投每期计划一个基准数量；均线和涨跌幅算法以原有档位倍数调整股数；蛋卷以起点价格固定每期目标市值增量，再换算成股数。</p>
      <p>本期计划加上之前零散股数，按最少 {data.order_rule.minimum_quantity}、递增 {data.order_rule.quantity_step} 向下取整。仅取整余数结转；成交量、价格或单笔上限造成的未成交不自动追单。</p>
      <p>实际外部投入＝成交金额＋费用，不设资金上限。股息留作现金，不抵扣下一笔投入。拆股调整已有持股，不改变名义基准或待结转股数。</p>
      <p>收益率按实际累计投入计算，XIRR 使用实际日期现金流；不同算法本金不同，收益排名不固定。</p>
    </details>
  </section>;
}
export function DcaQuantityDetails({ row, data }: Context & { row: DcaTransaction }) {
  const d = row.decision;
  if (data.parameters.investment_mode !== "quantity") return <section className="kline-dca-allocation" aria-label="本次买入金额说明">
    <h4>本次买入金额与自动补资</h4>
    {data.parameters.investment_mode === "ideal_amount" && <p>理想买入份额＝计划金额÷当日收盘价，不按交易单位取整，费用为 0。</p>}
    {data.result.strategy === "danjuan" ? <p>目标市值 {formatNumber(d.target_value)}－已有市值 {formatNumber(d.position_value)}－原待买预算 {formatNumber(d.pending_budget)}；建议金额限制在 {formatNumber(d.lower_amount)} ～ {formatNumber(d.upper_amount)}，首期无持仓时投入一个基准金额。</p>
      : <p>基准 {formatNumber(data.parameters.base_amount)} × 档位倍数 {formatNumber(d.multiplier ?? 1)}。{d.deviation_pct != null && `偏离幅度 ${formatPercent(d.deviation_pct)}。`}{d.average_cost != null && `平均成本 ${formatNumber(d.average_cost)}。`}</p>}
    {data.result.strategy === "alipay" && <p>信号参考 {data.reference_symbol} · {d.pricing_date ?? "—"}；参考价格 {formatNumber(d.reference_price)}，均线 {formatNumber(d.ma_value)}，十日振幅 {formatPercent(d.amplitude_pct)}。</p>}
    <p>本期计划金额 {formatNumber(row.planned_amount)}；基础投入 {formatNumber(row.base_contribution)} ＋ 额外补资 {formatNumber(row.supplemental_contribution)} ＝ 本期注资 {formatNumber(row.contribution)} {data.currency}。</p>
    <p>上期待买预算 {formatNumber(row.prior_budget_cash)} ＋ 本期注资－成交金额 {formatNumber(row.amount)}－费用 {formatNumber(row.fee)} ＝ 剩余待买预算 {formatNumber(row.budget_cash)}。</p>
    <p>委托 {formatQuantity(row.requested_units)} 股，成交 {formatQuantity(row.units)} 股。{row.reason} 现金余额 {formatNumber(row.cash_balance)}（含待买预算与股息）。</p>
  </section>;
  return <section className="kline-dca-allocation" aria-label="本次买入数量说明">
    <h4>本次买入数量怎么算</h4>
    {data.result.strategy === "danjuan" ? <>
      <p>起点价格 {formatNumber(d.anchor_price)}；目标市值 {formatNumber(d.target_value)}，已有市值 {formatNumber(d.position_value)}。扣除待结转数量后目标差额折合 {formatQuantity(d.raw_units)} 股。</p>
      <p>本期新增数量限制在 {formatQuantity(d.lower_units)} ～ {formatQuantity(d.upper_units)} 股。</p>
    </> : <p>基准 {formatNumber(data.parameters.base_quantity)} 股 × 倍数 {formatNumber(d.multiplier ?? 1)}。
      {d.deviation_pct != null && `${data.result.strategy === "alipay_change" ? "成本涨跌幅" : "均线偏离"} ${formatPercent(d.deviation_pct)}；`}{d.average_cost != null && `平均成本 ${formatNumber(d.average_cost)}。`}</p>}
    {data.result.strategy === "alipay" && <p>信号参考 {data.reference_symbol} · {d.pricing_date ?? "—"}；参考价格 {formatNumber(d.reference_price)}，均线 {formatNumber(d.ma_value)}，十日振幅 {formatPercent(d.amplitude_pct)}。</p>}
    {row.reason_code === "dividend_pause" && <p>分红当期暂停涨跌幅定投，不补买；已有零散股数保留。</p>}
    <ol className="kline-dca-quantity-flow" aria-label="数量计算过程">
      <li>本期计划股数：{formatQuantity(row.planned_units)}</li><li>上期零散股数：{formatQuantity(row.prior_pending_units)}</li>
      <li>取整委托股数：{formatQuantity(row.requested_units)}</li><li>实际成交股数：{formatQuantity(row.units)}</li>
      <li>零散结转股数：{formatQuantity(row.pending_units)}</li><li>交易未成交股数：{formatQuantity(row.unfilled_units)}（不自动追单）</li>
    </ol>
    <p>{row.reason} 实际投入 {formatNumber(row.contribution)} {data.currency}＝成交额 {formatNumber(row.amount)}＋费用 {formatNumber(row.fee)}。股息现金 {formatNumber(row.cash_balance)} 独立保留。</p>
  </section>;
}
