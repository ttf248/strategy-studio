"use client";

import { useState } from "react";
import { Alert, Button, Drawer, Input, InputNumber, Popover, Segmented, Select, Table } from "antd";
import type { TableColumnsType } from "antd";
import { ArrowRightOutlined, InfoCircleOutlined, ReloadOutlined, SearchOutlined } from "@ant-design/icons";
import { buildApiPath } from "@/lib/api";
import { usePoolResource } from "@/hooks/use-dca-pools";
import { DcaHoldingReviewChart } from "./dca-holding-review-chart";

const PLAN_NAMES = { current: "现行节奏", monthly: "月初一次", split: "每月分四次" } as const;
type Plan = keyof typeof PLAN_NAMES;
type Alternative = Exclude<Plan, "current"> | "auto";
type Objective = "target" | "recovery";
type Scope = "dca" | "held";
type Milestone = { rate_pct: number; p50_days: number | null };
type StrategyResult = {
  strategy: Plan;
  recovery: Milestone;
  target: Milestone;
  target_end_rate_pct: number;
  xirr_p50_pct: number | null;
  drawdown_p50_pct: number;
};
type ReviewComparison = {
  sample_count: number;
  window_starts: string[];
  strategies: StrategyResult[];
  rankings: Partial<Record<Objective, { leaders: Plan[]; alternative: Exclude<Plan, "current"> }>>;
};
type HoldingRow = ReviewComparison & {
  symbol: string;
  names: string[];
  opening_pnl_pct: number | null;
  monthly_budget: number;
  order_count: number;
  data_start: string | null;
  data_end: string | null;
  reason: string | null;
};
type HoldingReview = {
  snapshot_date: string;
  orders_start: string;
  orders_end: string;
  rows: HoldingRow[];
  excluded: { name: string; reason: string }[];
  portfolio: ReviewComparison & { symbols: string[]; monthly_budget: number };
};

const money = new Intl.NumberFormat("zh-CN", { style: "currency", currency: "CNY", maximumFractionDigits: 2 });
const percent = (value: number | null) => value == null ? "—" : `${value.toFixed(2)}%`;
const duration = (days: number | null) => days == null ? "未过半" : days === 0 ? "当天" : `${days} 天`;
const roundChange = (value: number) => Math.round(value * 100) / 100;
const percentChange = (value: number) => `${value > 0 ? "+" : ""}${value.toFixed(2)} 个百分点`;
const daysChange = (value: number) => `${value < 0 ? "提前" : "延后"} ${Math.abs(value)} 天`;

function metricSorter(metric: (row: HoldingRow) => number | null | undefined) {
  return (left: HoldingRow, right: HoldingRow, order?: "ascend" | "descend" | null) => {
    const a = metric(left);
    const b = metric(right);
    if (a != null && b != null) return a - b;
    return (Number(a == null) - Number(b == null)) * (order === "descend" ? -1 : 1);
  };
}

function selectComparison(comparison: ReviewComparison, objective: Objective, alternative: Alternative) {
  const ranking = comparison.rankings?.[objective];
  const selected = alternative === "auto" ? ranking?.alternative : alternative;
  return {
    current: comparison.strategies.find(item => item.strategy === "current"),
    alternate: comparison.strategies.find(item => item.strategy === selected),
    leaders: ranking?.leaders ?? [],
  };
}

function conclusion(leaders: Plan[]) {
  if (!leaders.length) return "样本不足";
  if (leaders.includes("current")) return leaders.length > 1 ? "现行节奏并列领先" : "现行节奏领先";
  return `${leaders.map(plan => PLAN_NAMES[plan]).join("、")}领先`;
}

function MetricChange({ before, after, format, change, lowerIsBetter = false, supporting }: {
  before: number | null; after: number | null; format: (value: number | null) => string;
  change: (value: number) => string; lowerIsBetter?: boolean; supporting?: string;
}) {
  const delta = before == null || after == null ? null : roundChange(after - before);
  return <div className="dca-review-metric">
    <div className="dca-review-metric-pair"><span>{format(before)}</span><ArrowRightOutlined aria-hidden /><strong>{format(after)}</strong></div>
    {delta != null && delta !== 0 && <small data-change={(lowerIsBetter ? delta < 0 : delta > 0) ? "better" : "worse"}>{change(delta)}</small>}
    {supporting && <small>{supporting}</small>}
  </div>;
}

function MilestoneValue({ value }: { value?: Milestone }) {
  if (!value) return "—";
  return <div className="dca-pool-value"><strong>{duration(value.p50_days)}</strong><small>达标 {percent(value.rate_pct)}</small></div>;
}

function ReviewSummary({ portfolio, objective, alternative, horizon }: {
  portfolio: HoldingReview["portfolio"]; objective: Objective; alternative: Alternative; horizon: number;
}) {
  const { current, alternate, leaders } = selectComparison(portfolio, objective, alternative);
  if (!portfolio.symbols.length) return <div className="dca-pool-insights-band">所选流水区间没有已映射合约的定投记录。</div>;
  if (!current || !alternate) return <div className="dca-pool-insights-band">
    定投组合 · {portfolio.symbols.length} 只合约 · 缺少共同覆盖 {horizon} 个月的历史窗口
  </div>;
  const currentEndHits = Math.round(current.target_end_rate_pct * portfolio.sample_count / 100);
  const alternateEndHits = Math.round(alternate.target_end_rate_pct * portfolio.sample_count / 100);
  return <section className="dca-review-overview" aria-label="定投组合结论">
    <div className="dca-review-overview-heading">
      <div><span>定投组合 · 样本内结论</span><h2>{conclusion(leaders)}</h2></div>
      <div className="dca-review-overview-meta">
        <span>{portfolio.symbols.length} 只合约</span><span>月均投入 {money.format(portfolio.monthly_budget)}</span>
        <span>{portfolio.sample_count} 个共同历史窗口</span>
        {portfolio.sample_count < 12 && <strong className="dca-pool-risk">样本较少</strong>}
      </div>
    </div>
    <p className="dca-review-comparison-label"><strong>现行节奏</strong><ArrowRightOutlined aria-hidden /><strong>{PLAN_NAMES[alternate.strategy]}</strong>
      <span> · 同一月预算，时间从持仓快照起算</span>
    </p>
    <div className="dca-review-overview-grid">
      <div><h3>回本中位时间</h3><MetricChange before={current.recovery.p50_days} after={alternate.recovery.p50_days}
        format={duration} change={daysChange} lowerIsBetter supporting={`回本率 ${percent(current.recovery.rate_pct)} → ${percent(alternate.recovery.rate_pct)}`} /></div>
      <div><h3>首次达到年化 5% 的中位时间</h3><MetricChange before={current.target.p50_days} after={alternate.target.p50_days}
        format={duration} change={daysChange} lowerIsBetter supporting={`曾达标 ${percent(current.target.rate_pct)} → ${percent(alternate.target.rate_pct)}`} /></div>
      <div><h3>到期仍达年化 5% 的比例</h3><MetricChange before={current.target_end_rate_pct} after={alternate.target_end_rate_pct}
        format={percent} change={percentChange} supporting={`${currentEndHits} → ${alternateEndHits} 个窗口达标`} /></div>
      <div><h3>到期年化中位数</h3><MetricChange before={current.xirr_p50_pct} after={alternate.xirr_p50_pct}
        format={percent} change={percentChange} supporting={`最大回撤中位数 ${percent(current.drawdown_p50_pct)} → ${percent(alternate.drawdown_p50_pct)}`} /></div>
    </div>
  </section>;
}

export function DcaHoldingReviewView({ active }: { active: boolean }) {
  const [horizon, setHorizon] = useState(18);
  const [feeBps, setFeeBps] = useState(0);
  const [revision, setRevision] = useState(0);
  const [scope, setScope] = useState<Scope>("dca");
  const [objective, setObjective] = useState<Objective>("target");
  const [alternative, setAlternative] = useState<Alternative>("auto");
  const [query, setQuery] = useState("");
  const [detailSymbol, setDetailSymbol] = useState<string>();
  const { data, error } = usePoolResource<HoldingReview>(
    active ? buildApiPath("/api/dca-pools/holding-review", { horizon, fee_bps: feeBps }) : null,
    0, revision,
  );

  const allRows = data?.rows ?? [];
  const dcaCount = allRows.filter(row => row.order_count > 0).length;
  const searching = query.trim().toLowerCase();
  const rows = allRows.filter(row => Boolean(row.order_count) === (scope === "dca")
    && [row.symbol, ...row.names].some(value => value.toLowerCase().includes(searching)));
  const detail = allRows.find(row => row.symbol === detailSymbol);
  const compare = (row: ReviewComparison) => selectComparison(row, objective, alternative);
  const portfolioAlternative = data && compare(data.portfolio).alternate?.strategy;
  const detailAlternative = detail && compare(detail).alternate?.strategy;
  const columns: TableColumnsType<HoldingRow> = [
    { title: "基金 / 对应合约", key: "symbol", width: 210, fixed: "left", render: (_, row) => <div className="dca-review-symbol">
      <strong>{row.symbol}</strong><small title={row.names.join("、")}>{row.names.join("、")}</small>
      {row.reason && <small className="dca-pool-risk">{row.reason}</small>}
    </div> },
    { title: "期初浮盈亏", key: "opening", width: 90, align: "right", sorter: metricSorter(row => row.opening_pnl_pct),
      render: (_, row) => percent(row.opening_pnl_pct) },
  ];

  if (scope === "dca") {
    columns.push(
      { title: "月均定投", key: "budget", width: 105, align: "right", sorter: (left, right) => left.monthly_budget - right.monthly_budget,
        render: (_, row) => money.format(row.monthly_budget) },
      { title: "样本结论", key: "plan", width: 152, render: (_, row) => {
        const { alternate, leaders } = compare(row);
        return alternate ? <div><strong>{conclusion(leaders)}</strong><small>对照 · {PLAN_NAMES[alternate.strategy]}</small></div> : "—";
      } },
      { title: "回本中位时间", key: "recovery", width: 132, sorter: metricSorter(row => compare(row).alternate?.recovery.p50_days),
        render: (_, row) => {
          const { current, alternate } = compare(row);
          return current && alternate ? <MetricChange before={current.recovery.p50_days} after={alternate.recovery.p50_days}
            format={duration} change={daysChange} lowerIsBetter /> : "—";
        } },
      { title: "首次达年化 5% 中位时间", key: "target", width: 135, sorter: metricSorter(row => compare(row).alternate?.target.p50_days),
        render: (_, row) => {
          const { current, alternate } = compare(row);
          return current && alternate ? <MetricChange before={current.target.p50_days} after={alternate.target.p50_days}
            format={duration} change={daysChange} lowerIsBetter /> : "—";
        } },
      { title: "到期年化 5% 达标率", key: "target-end", width: 132, sorter: metricSorter(row => compare(row).alternate?.target_end_rate_pct),
        render: (_, row) => {
          const { current, alternate } = compare(row);
          return current && alternate ? <MetricChange before={current.target_end_rate_pct} after={alternate.target_end_rate_pct}
            format={percent} change={percentChange} /> : "—";
        } },
    );
  } else {
    columns.push(
      { title: "回本中位时间", key: "recovery", width: 110, sorter: metricSorter(row => row.strategies[0]?.recovery.p50_days),
        render: (_, row) => <MilestoneValue value={row.strategies[0]?.recovery} /> },
      { title: "首次达年化 5% 中位时间", key: "target", width: 135, sorter: metricSorter(row => row.strategies[0]?.target.p50_days),
        render: (_, row) => <MilestoneValue value={row.strategies[0]?.target} /> },
      { title: "到期年化 5% 达标率", key: "target-end", width: 132, sorter: metricSorter(row => row.strategies[0]?.target_end_rate_pct),
        render: (_, row) => percent(row.strategies[0]?.target_end_rate_pct ?? null) },
    );
  }

  columns.push(
    { title: "历史窗口", key: "samples", width: 92, align: "right", sorter: (left, right) => left.sample_count - right.sample_count,
      render: (_, row) => <span title={row.data_start && row.data_end ? `${row.data_start} 至 ${row.data_end}` : undefined}>
        {row.sample_count} 个</span> },
    { title: "明细", key: "details", width: 68, align: "center",
      render: (_, row) => <Button type="link" size="small" aria-label={`查看 ${row.symbol} 明细`}
        onClick={() => setDetailSymbol(row.symbol)}>查看</Button> },
  );

  const detailColumns: TableColumnsType<StrategyResult> = [
    { title: "方案", dataIndex: "strategy", render: (plan: Plan) => detail?.order_count ? PLAN_NAMES[plan] : "继续持有" },
    { title: "回本", dataIndex: "recovery", render: (value: Milestone) => <MilestoneValue value={value} /> },
    { title: "首次达到年化 5%", dataIndex: "target", render: (value: Milestone) => <MilestoneValue value={value} /> },
    { title: "到期 5% 达标", dataIndex: "target_end_rate_pct", render: percent },
    { title: "到期年化中位数", dataIndex: "xirr_p50_pct", render: percent },
    { title: "最大回撤中位数", dataIndex: "drawdown_p50_pct", render: percent },
  ];

  return <section className="dca-pools-main dca-review" aria-label="持仓定投复盘">
    <div className="dca-pools-taskbar">
      <div className="dca-pools-taskbar-row dca-review-toolbar">
        <label>回测期限 <Select aria-label="回测期限" virtual={false} value={horizon} onChange={setHorizon}
          options={[12, 18, 24, 36, 60].map(value => ({ value, label: `${value} 个月` }))} /></label>
        <label>单次买入费率 <InputNumber aria-label="单次买入费率" value={feeBps} min={0} max={100} precision={0}
          className="dca-review-fee" suffix="bp" changeOnBlur onBlur={event => {
            const value = Number.parseInt(event.target.value, 10);
            if (Number.isFinite(value)) setFeeBps(Math.max(0, Math.min(100, value)));
          }} /></label>
        <Button icon={<ReloadOutlined aria-hidden />} onClick={() => setRevision(value => value + 1)}
          loading={active && !data && !error}>重新读取台账</Button>
      </div>
      {data && <div className="dca-pools-snapshot-meta">
        <span>持仓快照 <b>{data.snapshot_date}</b></span>
        <span>近三个月定投流水 <b>{data.orders_start} 至 {data.orders_end} 前</b></span>
        <span>人民币口径</span>
      </div>}
      <p className="dca-pools-snapshot-meta" role="note">
        数据来源 · 持仓和交易流水直接读取本机 02、03、04 台账 CSV。ETF 日线和汇率读取现有数据库。回测结果即时计算，不入库。
      </p>
    </div>
    {error && <Alert type="error" showIcon title={error} />}
    <div className="dca-review-scopebar">
      <Segmented<Scope> aria-label="持仓范围" value={scope} onChange={value => { setScope(value); setQuery(""); }}
        options={[
          { value: "dca", label: `有定投流水${data ? `（${dcaCount}）` : ""}` },
          { value: "held", label: `仅持有${data ? `（${allRows.length - dcaCount}）` : ""}` },
        ]} />
      {scope === "dca" && <>
        <Select<Objective> aria-label="优化目标" virtual={false} value={objective} onChange={setObjective}
          options={[{ value: "target", label: "优先到期年化 5%" }, { value: "recovery", label: "优先回本" }]} />
        <Select<Alternative> aria-label="对照节奏" virtual={false} value={alternative} onChange={setAlternative}
          options={[{ value: "auto", label: "按目标选备选" }, { value: "monthly", label: PLAN_NAMES.monthly }, { value: "split", label: PLAN_NAMES.split }]} />
      </>}
    </div>
    {scope === "dca" && data && <ReviewSummary portfolio={data.portfolio} objective={objective} alternative={alternative} horizon={horizon} />}
    {scope === "dca" && data && portfolioAlternative && portfolioAlternative !== "current" &&
      <DcaHoldingReviewChart active={active} horizon={horizon} feeBps={feeBps} revision={revision}
        windows={data.portfolio.window_starts ?? []} alternative={portfolioAlternative} alternativeLabel={PLAN_NAMES[portfolioAlternative]} />}
    {scope === "held" && <div className="dca-pool-insights-band">近三个月无定投流水。按现有持仓继续持有、新增投入为零测算。</div>}
    <div className="dca-pools-results-toolbar">
      <Input className="dca-pools-search" aria-label="搜索持仓合约" prefix={<SearchOutlined aria-hidden />}
        placeholder="搜索基金或合约" allowClear value={query} onChange={event => setQuery(event.target.value)} />
      {data && data.excluded.length > 0 && <Popover title="无对应合约的持仓" trigger="click" content={
        <div className="dca-pools-result-note">{data.excluded.map(item => <p key={item.name}>{item.name} · {item.reason}</p>)}</div>
      }><Button type="text">无对应合约 {data.excluded.length} 只</Button></Popover>}
      <Popover title="回测口径" trigger="click" content={<div className="dca-pools-result-note">
        <p>按最近三个完整月的定投确认流水估算月均预算和买入节奏。有流水的合约纳入定投组合。备选方案沿用相同预算与持仓配置，只调整买入日期。</p>
        <p>每月启动一个历史窗口，用持仓快照的市值和剩余成本作为起点。使用复权收盘价，美股按同期美元兑人民币汇率折算。</p>
        <p>达标率以全部历史窗口为分母。中位时间表示至少半数窗口首次达标所需的时间。「未过半」表示所选期限内不足一半的窗口曾达标。年化 5% 按资金加权收益率计算，最早在满一年后判定。</p>
        <p>优先到期年化 5% 按到期达标率排名。优先回本先看回本率，再看回本时间。到期年化和回撤用于区分表现接近的方案。组合对照统一使用一种买入节奏，逐只合约单独排名。</p>
      </div>}><Button type="text" icon={<InfoCircleOutlined aria-hidden />}>口径说明</Button></Popover>
      {scope === "dca" && <span className="dca-review-table-legend">表内数据按「现行 → 对照」展示</span>}
    </div>
    <Table<HoldingRow> key={scope} aria-label={scope === "dca" ? "定投调整前后对比" : "仅持有合约回测"}
      rowKey="symbol" columns={columns} dataSource={rows} loading={active && !error && !data} pagination={false}
      size="small" sticky scroll={{ x: scope === "dca" ? 1116 : 837 }} showSorterTooltip={{ target: "sorter-icon" }}
      locale={{ emptyText: error ? "当前暂无复盘结果" : "没有匹配的持仓" }} />
    <Drawer title={detail ? `${detail.symbol} · 回测明细` : "回测明细"} size={720}
      open={active && Boolean(detail)} onClose={() => setDetailSymbol(undefined)}>
      {detail && <>
        <p>{detail.names.join("、")}</p>
        <p className="dca-pools-snapshot-meta">
          {detail.data_start && detail.data_end && <span>日线覆盖 {detail.data_start} 至 {detail.data_end}</span>}
          <span>{detail.sample_count} 个历史窗口</span>
          <span>{detail.order_count ? `月均定投 ${money.format(detail.monthly_budget)}` : "仅持有，新增投入为零"}</span>
        </p>
        <Table<StrategyResult> size="small" rowKey="strategy" pagination={false} columns={detailColumns} scroll={{ x: 600 }}
          dataSource={detail.order_count ? detail.strategies : detail.strategies.slice(0, 1)} locale={{ emptyText: detail.reason ?? "暂无回测结果" }} />
        {detail.order_count > 0 && detailAlternative && detailAlternative !== "current" &&
          <DcaHoldingReviewChart key={detail.symbol} active={active} horizon={horizon} feeBps={feeBps} revision={revision}
            windows={detail.window_starts ?? []} alternative={detailAlternative} alternativeLabel={PLAN_NAMES[detailAlternative]} symbol={detail.symbol} />}
      </>}
    </Drawer>
  </section>;
}
