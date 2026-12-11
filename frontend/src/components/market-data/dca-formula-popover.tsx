"use client";

import { useEffect, useState } from "react";
import { InfoCircleOutlined } from "@ant-design/icons";
import { Popover } from "antd";
import type { DcaComparisonRequest, DcaComparisonResponse, DcaStrategyResult } from "@/lib/api-types/dca";
import { DCA_DESCRIPTIONS, formatNumber, formatQuantity, strategyLabel } from "./dca-format";
import type { DcaParameters } from "./dca-settings-form";

export type DcaFormulaSettings = {
  baseQuantity: number | null;
  maWindow: DcaComparisonRequest["ma_window"];
  danjuanMode: DcaComparisonRequest["danjuan_mode"];
  feeRate: number | null;
  minimumFee: number | null;
  orderRule?: DcaComparisonResponse["order_rule"];
  parameters: DcaParameters;
  currency: string;
};

type Strategy = DcaStrategyResult["strategy"];

// 档位及端点与 domains/strategies/smart_dca.py 的模拟规则一致。
const MA_ABOVE = [["0 ≤ d < 15%", "0.9"], ["15% ≤ d < 50%", "0.8"], ["50% ≤ d < 100%", "0.7"], ["d ≥ 100%", "0.6"]];
const MA_BELOW = [
  ["0 < x < 5%", "1.6", "0.6"], ["5% ≤ x < 10%", "1.7", "0.7"],
  ["10% ≤ x < 20%", "1.8", "0.8"], ["20% ≤ x < 30%", "1.9", "0.9"],
  ["30% ≤ x < 40%", "2.0", "1.0"], ["x ≥ 40%", "2.1", "1.1"],
];
const COST_TIERS = [
  ["0 ≤ |r| < 2.5%", "1.0", "1.0"], ["2.5% ≤ |r| < 5%", "0.9", "1.2"],
  ["5% ≤ |r| < 7.5%", "0.8", "1.4"], ["7.5% ≤ |r| < 10%", "0.7", "1.6"],
  ["10% ≤ |r| < 15%", "0.6", "1.8"], ["15% ≤ |r| < 20%", "0.55", "1.9"],
  ["20% ≤ |r| < 25%", "0.525", "1.95"], ["|r| ≥ 25%", "0.5", "2.0"],
];

function TierTable({ caption, columns, rows }: { caption: string; columns: string[]; rows: string[][] }) {
  return (
    <table className="kline-dca-formula-table">
      <caption>{caption}</caption>
      <thead><tr>{columns.map((column) => <th key={column} scope="col">{column}</th>)}</tr></thead>
      <tbody>{rows.map(([range, ...values]) => <tr key={range}>
        <th scope="row">{range}</th>{values.map((value, index) => <td key={index}>{value} 倍</td>)}
      </tr>)}</tbody>
    </table>
  );
}

function StrategyFormula({ strategy, settings }: { strategy: Strategy; settings: DcaFormulaSettings }) {
  const amountMode = settings.parameters.investment_mode !== "quantity";
  if (strategy === "alipay") return <>
    <section>
      <h4>01 · {amountMode ? "金额计算" : "股数计算"}</h4>
      <div className="kline-dca-formula-equation">
        <strong>{amountMode ? "A = B × m" : "q = Q₀ × m"}</strong>
        <span>M = (P₁ + P₂ + … + Pₙ) / N</span>
        <span>d = P / M − 1</span>
        <span>a = max(最近 10 根 P) / min(最近 10 根 P) − 1</span>
      </div>
      <dl className="kline-dca-formula-legend">
        <div><dt>P / M</dt><dd>{settings.parameters.reference_symbol} 计划日前最新复权收盘价 / 截至该日的 N 日简单均线。</dd></div>
        <div><dt>d / a</dt><dd>均线偏离度 / 最近 10 根复权收盘价振幅。</dd></div>
        <div><dt>m</dt><dd>{amountMode ? "按下表取金额倍数；B 为固定基准金额，A 为本期计划金额。" : "按下表取股数倍数；Q₀ 为基准股数，q 为本期计划股数。"}</dd></div>
      </dl>
    </section>
    <section>
      <h4>02 · 计划倍数</h4>
      <TierTable caption="价格高于或等于均线（d ≥ 0）" columns={["均线偏离度 d", "m"]} rows={MA_ABOVE} />
      <TierTable caption="价格低于均线（x = −d > 0）" columns={["低于均线幅度 x", "a ≤ 5%", "a > 5%"]} rows={MA_BELOW} />
      <p>首笔同样按档位计算。任一计划日前不足完整 {settings.maWindow} 根参考日线时，整段不可计算；振幅使用收盘价。</p>
      <p className="kline-dca-formula-muted">依据支付宝均线详情页；振幅恰为 5% 不减扣。默认 510300.SS 为 ETF 代理，不等同于产品参考指数。均线偏离区间的共享端点按较远档处理。</p>
    </section>
  </>;

  if (strategy === "alipay_change") return <>
    <section>
      <h4>01 · {amountMode ? "金额计算" : "股数计算"}</h4>
      <div className="kline-dca-formula-equation">
        <strong>{amountMode ? "A = B × m" : "q = Q₀ × m"}</strong>
        <span>C = I / Q</span>
        <span>r = P / C − 1</span>
      </div>
      <dl className="kline-dca-formula-legend">
        <div><dt>I / Q</dt><dd>本策略此前累计成交金额与费用之和 / 已持有股数；闲置现金不计入成本。</dd></div>
        <div><dt>C / P</dt><dd>平均持仓成本 / 计划日前最新收盘股价，拆股时同步调整股数与价格单位。</dd></div>
        <div><dt>r / m</dt><dd>相对持仓成本的涨跌幅 / 档位倍数；{amountMode ? "B 为基准金额，A 为本期计划金额。" : "Q₀ 为基准股数，q 为本期计划股数。"}</dd></div>
      </dl>
    </section>
    <section>
      <h4>02 · 按成本涨跌幅取档</h4>
      <TierTable caption="先取涨跌幅绝对值 |r|，再按盈利或亏损选择倍数" columns={["涨跌幅绝对值", "盈利 r ≥ 0", "亏损 r < 0"]} rows={COST_TIERS} />
      <p>尚未买入时使用 1 倍基准。绝对涨跌幅达到阈值即进入下一档，例如 r = −5% 时使用 1.4 倍基准。</p>
      <p>每笔买入后按成交金额、费用与股数更新成本；使用当前标的价格与本策略成本比较。</p>
      <p className="kline-dca-formula-muted">依据支付宝涨跌幅详情页，分红当期暂停且不补扣。共享端点与首笔 1 倍为项目约定。使用计划前最新已入库价格；尚无净值发布时间，不能完整复现 T−1 / 延迟时 T−2 规则。</p>
    </section>
  </>;

  if (amountMode && strategy === "danjuan") return <section><h4>按目标市值调整金额</h4>
    <div className="kline-dca-formula-equation"><strong>A = min(5B, max(L, Tₙ − V − R))</strong><span>Tₙ = 期初市值 + n × B</span></div>
    <p>B 为区间内固定基准金额，V 为计划前持仓市值，R 为待买预算；n 从 1 开始，包含未成交期。无期初持仓的首期投入 B。</p>
    <p>上涨少投 L＝1，上涨定额 L＝B；结果按金额四舍五入到整数。不卖出持仓。</p>
    <p><a href="https://danjuanfunds.com/autoinvesment/intel-intro" target="_blank" rel="noreferrer">蛋卷官方说明</a>按成功确认期数推进；项目按计划期数推进，场内最低交易单位与场外最低申购额不同。</p>
  </section>;
  if (amountMode && strategy === "fixed") return <section><h4>每期固定金额</h4><div className="kline-dca-formula-equation"><strong>Aᵢ = B</strong></div><p>每期投入相同金额，买入股数随成交价格变化，未使用预算累计至下一期。</p></section>;
  if (strategy === "danjuan") return <section><h4>按目标市值调整股数</h4>
    <div className="kline-dca-formula-equation"><strong>q = min(5Q₀, max(L, Tₙ / P − Q − R))</strong><span>B₀ = Q₀ × P₀</span><span>Tₙ = 期初市值 + n × B₀</span></div>
    <p>P₀ 是起点前已知价格，B₀ 在区间内固定；n 从 1 开始，包含未成交期。P 为计划前最新价格，Q 为持股数，R 为零散结转股数。</p>
    <p>上涨少投模式 L＝0；上涨定股模式 L＝Q₀。目标差额在下限与 5Q₀ 间裁剪，不自动卖出。场内股数适配结果不能等同于场外基金定投。</p>
    <p><a href="https://danjuanfunds.com/autoinvesment/intel-intro" target="_blank" rel="noreferrer">蛋卷官方说明</a>按成功确认期数推进，场外最低申购额与场内股数下限不同。</p>
  </section>;
  return <section><h4>每期固定股数</h4><div className="kline-dca-formula-equation"><strong>qᵢ = Q₀</strong></div><p>常规定投每期新增一个基准数量，不随价格调整。所需金额随实际成交价变化。</p></section>;
}

export function DcaFormulaPopover({ strategy, settings }: { strategy: Strategy; settings: DcaFormulaSettings }) {
  const [open, setOpen] = useState(false);
  const [pinned, setPinned] = useState(false);
  const label = strategyLabel(strategy, settings.parameters.reference_symbol);
  const p = settings.parameters;
  const amountMode = p.investment_mode !== "quantity";
  useEffect(() => {
    if (!open) return;
    const dismiss = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.stopPropagation();
        setOpen(false);
        setPinned(false);
      }
    };
    document.addEventListener("keydown", dismiss, true);
    return () => document.removeEventListener("keydown", dismiss, true);
  }, [open]);

  return (
    <Popover open={open} onOpenChange={(value) => { if (!pinned) setOpen(value); }} trigger={["hover", "focus"]} placement="left"
      mouseEnterDelay={0.2} mouseLeaveDelay={0.15} classNames={{ root: "kline-dca-formula-overlay" }}
      styles={{ container: { padding: 0 } }}
      content={
        <div className="kline-dca-formula" aria-label={`${label}公式说明`}>
          <header>
            <div><strong>{label}</strong><button type="button" className="kline-dca-detail-trigger" aria-label="关闭公式说明" onClick={() => { setPinned(false); setOpen(false); }}>关闭</button></div>
            <p>{strategy === "alipay" && p.reference_symbol !== "510300.SS" ? "自定义参考 · 沿用均线分档公式" : DCA_DESCRIPTIONS[strategy]} · {pinned ? "已固定，Esc 关闭" : "点击名称可固定阅读"}</p>
            <div className="kline-dca-formula-parameters">
              <span>{amountMode ? `B = ${formatNumber(p.base_amount)} ${settings.currency} · 自动补资` : `Q₀ = ${formatQuantity(settings.baseQuantity)} 股（份）`}</span>
              {strategy === "alipay" ? <span>N = {settings.maWindow} 日 · {p.reference_symbol}</span> : null}
              {strategy === "danjuan" ? <span>{settings.danjuanMode === "buy_less" ? "上涨少投、下跌多投" : amountMode ? "上涨定额、下跌多投" : "上涨定股、下跌多投"}</span> : null}
            </div>
          </header>
          <div className="kline-dca-formula-scroll" tabIndex={0} aria-label="公式说明内容，可滚动">
            <StrategyFormula strategy={strategy} settings={settings} />
            {amountMode ? <section><h4>金额预算与自动补资</h4>
              <p>每期实际注资 A，基础部分 min(A, B)，额外补资 max(A−B, 0)。累计额外补资是各期超额部分之和，不扣除少投期节省金额。</p>
              <p>{p.investment_mode === "ideal_amount" ? "理想买入份额 q = A / P，P 为当日收盘价。全额买入小数份额，忽略整手、数量、成交量及价格上限，费用与滑点为 0；股息现金独立保留。" : "原待买预算加上本期注资，在含费预算内按交易单位向下取整买入；不足一手及交易限制未花完的预算保留。费用从预算支付，股息留存现金。"}</p>
              <p>自动补资保证建议金额足额到位，不为凑足一手改变策略金额。默认基准按起点一手市值加有效费用向上取整，区间内保持不变；理想模式费用为 0，一手仅确定预算尺度。</p>
            </section> : <section><h4>整股委托与实际投入</h4>
              <p>本期计划股数加上上期零散股数，按市场最小数量和递增单位向下取整。取整余数累计到下一期；交易限制导致的未成交不结转。</p>
              <p>例如最小单位 100 股，每期计划 90 股：第一期不买，结转 90；第二期买入 100，结转 80。</p>
              <p>实际外部投入＝成交额＋费用，资金足额注入。费用＝max（成交额×{settings.feeRate} bp÷10000，{settings.minimumFee}），不会挤占买入股数。股息现金独立保留。</p>
              <p>成交价按收盘价加 {p.slippage_bps} bp 滑点；成交量参与率 {p.volume_participation_pct}%。{p.execution_mode === "bounded_close" && `价格超过前收盘价加 ${p.price_limit_bps} bp 上限则不买入。`}单笔数量上限和成交量可能限制实际成交。</p>
              <p>首笔等待计划日，休市顺延，同日计划合并。信号只使用计划前已知价格；缺少起点前价格时首日仅校准。拆股调整已有持股，名义基准及零散股数保持原值。</p>
            </section>}
            <section><h4>收益与现金流</h4><p>总资产＝持仓市值＋现金余额；收益率＝（总资产÷累计实际投入−1）×100%。各策略投入可能不同，常规定投不保证排名最低。</p>
              <details className="kline-dca-formula-xirr"><summary>资金加权年化 XIRR 公式</summary>
                <div className="kline-dca-formula-equation">Σ [Cᵢ × (1+y)^((T末−dᵢ)/365)] = E末</div>
                <p>Cᵢ 为实际外部注资（金额模式为策略建议金额，股数模式为成交额加费用）；已有持仓以起点市值计入初始现金流。E末 为期末持仓与现金总资产。无有效解或时间跨度不足显示“—”。</p>
              </details>
            </section>
          </div>
        </div>
      }>
      <button type="button" className="kline-dca-formula-trigger" aria-label={`查看${label}公式说明`} aria-expanded={open} aria-pressed={pinned}
        onClick={() => { setPinned(!pinned); setOpen(!pinned); }}>
        {label}<InfoCircleOutlined aria-hidden="true" />
      </button>
    </Popover>
  );
}
