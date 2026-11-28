"use client";

import { usePoolWorkspace } from "@/components/dca-pools/use-pool-workspace";
import { useState } from "react";
import { Alert, Button, Drawer, Input, InputNumber, Pagination, Popconfirm, Popover, Progress, Select, Table, Tabs } from "antd";
import { BarChartOutlined, CalendarOutlined, DeleteOutlined, FundOutlined, HistoryOutlined, InfoCircleOutlined, PlusOutlined, SearchOutlined, SortAscendingOutlined, SortDescendingOutlined } from "@ant-design/icons";





import { DCA_STRATEGIES, strategyLabel, DCA_DESCRIPTIONS } from "./market-data/dca-format";
import { DcaPoolDetail } from "./dca-pool-detail";
import { KLINE_TIME_RANGE_OPTIONS } from "@/lib/kline-time-range";
import { poolSortOptions } from "@/lib/dca-pool-metrics";
import { POOL_AMOUNT_FIELDS, POOL_STATUS, canDeletePoolJob, isPoolActive, poolDates, type PoolMode, type PoolRow } from "@/lib/dca-pools";

export function DcaPoolsView() {
  const [mode, setMode] = useState<PoolMode>("history");
  return <div className="dca-pools-page">
    <header className="dca-pools-heading"><h1>股票池定投</h1>
      <Tabs activeKey={mode} onChange={key => setMode(key as PoolMode)} items={[
        { key: "history", label: "历史定投", icon: <HistoryOutlined aria-hidden /> },
        { key: "rolling", label: "定投胜率", icon: <BarChartOutlined aria-hidden /> },
      ]} />
      <span className="dca-pools-heading-caption">统一规则<span />逐股比较</span>
    </header>
    <div hidden={mode !== "history"}><PoolWorkspace mode="history" /></div>
    <div hidden={mode !== "rolling"}><PoolWorkspace mode="rolling" /></div>
  </div>;
}

function PoolWorkspace({ mode }: { mode: PoolMode }) {
  const {
    jobId,
    selectJob,
    busy,
    jobs,
    job,
    rows,
    action,
    deleting,
    deleteJob,
    setError,
    setSettingsOpen,
    months,
    strategy,
    referenceSymbol,
    currency,
    sort,
    deleteError,
    query,
    setQuery,
    setPage,
    setCurrency,
    status,
    setStatus,
    setStrategy,
    setDetailSelection,
    setSort,
    setDescending,
    setMonths,
    extraSortOptions,
    descending,
    settingsOpen,
    error,
    pools,
    jobResource,
    setRevision,
    columns,
    page,
    valid,
    parameters,
    pool,
    dates,
    setPool,
    datePreset,
    setDatePreset,
    setDates,
    update,
    detailSelection,
  } = usePoolWorkspace({ mode });

  return <div className="dca-pools-workspace">
    <section className="dca-pools-main">
      <div className="dca-pools-taskbar" aria-label="任务与结果">
        <div className="dca-pools-taskbar-row">
          <label className="dca-pools-task-picker"><span><FundOutlined aria-hidden />当前任务</span>
            <Select aria-label="历史任务" placeholder="选择历史任务" value={jobId} onChange={selectJob} disabled={busy}
              options={(jobs.data?.items ?? []).map(j => ({ value: j.id, label: `${j.pool_name} · ${new Date(j.created_at * 1000).toLocaleString()} · ${POOL_STATUS[j.status]}` }))} />
          </label>
          {job && <div className="dca-pools-task-summary">
            <span className="dca-pools-job-status" data-status={job.status} title={`结果更新于 ${new Date(job.updated_at * 1000).toLocaleString()}`}>{POOL_STATUS[job.status]}</span>
            <span className="dca-pools-result-count">池内 <strong>{job.total}</strong> 只</span>
            <span className="dca-pools-counts" role="group" aria-label="当前口径的结果统计">{["succeeded", "failed", "insufficient"].map(key => <span key={key}>{POOL_STATUS[key]} <b>{rows.data?.counts[key] ?? job.counts[key] ?? 0}</b></span>)}</span>
          </div>}
          <div className="dca-pools-task-commands">
            {job && <div className="dca-pools-actions">{isPoolActive(job.status) && <Button disabled={job.status === "cancelling" || busy} onClick={() => void action(`/api/dca-pools/jobs/${job.id}/cancel`)}>取消任务</Button>}
            {!isPoolActive(job.status) && Boolean(job.counts.failed) && <Button disabled={busy} onClick={() => void action(`/api/dca-pools/jobs/${job.id}/retry`)}>重试失败项</Button>}
            <Popconfirm key={job.id} title="删除这个任务及结果？" description={<div className="dca-pools-delete-description">
              <strong>{job.pool_name}</strong><span>{new Date(job.created_at * 1000).toLocaleString()} · {job.total} 只股票</span>
              <p>将永久删除该任务、全部逐股结果及任务行情快照，无法恢复。原始行情与股票池会保留。</p>
            </div>} okText="确认删除" cancelText="取消" okButtonProps={{ danger: true, loading: deleting }} cancelButtonProps={{ disabled: deleting }}
              disabled={busy || !canDeletePoolJob(job.status)} onConfirm={() => deleteJob(job.id)}>
              <Button type="text" danger aria-label="删除任务" icon={<DeleteOutlined aria-hidden />} disabled={busy || !canDeletePoolJob(job.status)} loading={deleting}>删除任务</Button>
            </Popconfirm>
          </div>}
            <Button type="primary" icon={<PlusOutlined aria-hidden />} disabled={busy} onClick={() => { setError(undefined); setSettingsOpen(true); }}>新建计算</Button>
          </div>
        </div>
        {job ? <div className="dca-pools-snapshot-meta">
          <span><CalendarOutlined aria-hidden />{mode === "history" ? `${job.parameters.start_date} — ${job.parameters.end_date}` : `全历史 · 持有 ${months} 个月`}</span>
          <span>每期 <b>{job.parameters.base_amount?.toLocaleString("zh-CN") ?? "—"}</b> 原币 · {job.parameters.frequency === "weekly" ? job.parameters.weekdays.map(day => `周${"一二三四五六日"[day - 1]}`).join("、") : `每月 ${job.parameters.month_day} 日`}</span>
          <span>{strategyLabel(strategy, referenceSymbol)}</span>
          {!currency && POOL_AMOUNT_FIELDS.includes(sort) && <span className="dca-pools-sort-note" role="note"><InfoCircleOutlined aria-hidden />按原币数值排序 · 未换汇</span>}
        </div> : <p className="dca-pools-snapshot-meta">选择历史任务查看结果，或新建计算开始比较。</p>}
        {job && isPoolActive(job.status) && <div className="dca-pools-task-progress"><Progress percent={Math.round(job.progress_pct)} size="small" />
          <span>{job.completed} / {job.total} 只已处理 · 后台计算会在离开页面后继续，结束后可删除。</span></div>}
        {deleteError && <Alert type="error" showIcon title={deleteError} />}
      </div>
      <div className="dca-pools-results-toolbar"><Input className="dca-pools-search" aria-label="搜索股票" prefix={<SearchOutlined aria-hidden />} allowClear variant="filled" placeholder="搜索代码或名称" value={query} onChange={e => { setQuery(e.target.value); setPage(1); }} />
        <Select variant="filled" aria-label="结果币种" value={currency} onChange={v => { setCurrency(v); setPage(1); }} options={[{ value: "", label: "全部币种" }, ...(rows.data?.currencies ?? []).map(value => ({ value, label: value }))]} />
        <Select variant="filled" aria-label="结果状态" value={status} onChange={v => { setStatus(v); setPage(1); }} options={[{ value: "", label: "全部状态" }, ...["succeeded", "failed", "insufficient", "pending", "running", "cancelled"].map(value => ({ value, label: POOL_STATUS[value] }))]} />
        <div className="dca-pools-strategy-filter"><span>策略</span><Select variant="filled" aria-label="对比策略" value={strategy} onChange={v => { setStrategy(v); setPage(1); setDetailSelection(undefined); if (!poolSortOptions(mode, v).some(option => option.value === sort)) { setSort(mode === "history" ? "return_pct" : "win_rate_pct"); setDescending(true); } }} options={DCA_STRATEGIES.map(value => ({ value, label: strategyLabel(value, referenceSymbol) }))} /></div>
        {mode === "rolling" && <label className="dca-pools-months-filter">持有月数 <InputNumber variant="filled" aria-label="持有月数" min={13} max={1200} precision={0} value={months} onChange={v => { setMonths(v ?? 24); setPage(1); setDetailSelection(undefined); }} /></label>}
        <div className="dca-pools-extra-sort"><Select variant="filled" aria-label="更多指标排序" placeholder="更多指标排序" showSearch optionFilterProp="label"
          value={extraSortOptions.some(option => option.value === sort) ? sort : undefined} options={extraSortOptions}
          onChange={value => { setSort(value); setPage(1); }} />
          <Button type="text" aria-label={descending ? "切换为升序" : "切换为降序"} title={descending ? "当前降序，点击切换" : "当前升序，点击切换"}
            icon={descending ? <SortDescendingOutlined /> : <SortAscendingOutlined />} onClick={() => { setDescending(!descending); setPage(1); }} />
        </div>
        <div className="dca-pools-toolbar-actions">
          <Popover trigger="click" placement="bottomRight" title="结果口径" content={<div className="dca-pools-result-note">
            <p>相同定投规则，比较股票池中每只股票的历史表现。</p>
            <p><strong>{strategyLabel(strategy, referenceSymbol)}</strong> · {DCA_DESCRIPTIONS[strategy]}</p>
            <p>{mode === "history" ? "额外补资已计入本金；极值展示同日盈亏；盈亏时间按自然日统计。" : "同一持有期限的历史样本统计，不代表未来盈利保证。"}</p>
            <p>金额按原币展示和数值排序，未做汇率换算；可选单一币种比较。表格随桌面宽度调整，窄窗口可横向滚动；合约在新标签打开日 K。</p>
            <p>主表优先展示收益与风险；「完整指标」可查看资金、执行与分布。更多指标排序会临时显示排序值；pp 表示百分点，缺失字段不按零处理。</p>
            <p>{mode === "history" ? "较常规差值对应同一股票和区间；本金浮亏与净值回撤不同。首亏后回本不代表此后不再亏损。" : "过程盈亏时间为各有效窗口均值，与到期胜率不同；回撤和连亏 P90 为窗口分位数，到期未回本比例仅针对发生过本金亏损的窗口。"}</p>
            {job && <p>保存的模拟费用：费率 {job.parameters.fee_rate_bps ?? "未保存"} bp，最低费用 {job.parameters.minimum_fee ?? "未保存"} 原币，滑点 {job.parameters.slippage_bps ?? "未保存"} bp。0 表示模拟未计入对应成本，不代表真实交易免费。</p>}
            {job && <p>任务创建于 {new Date(job.created_at * 1000).toLocaleString()}</p>}
          </div>}>
            <Button type="text" icon={<InfoCircleOutlined aria-hidden />}>口径说明</Button>
          </Popover>
        </div>
      </div>
      {(!settingsOpen && error || pools.error || jobs.error || jobResource.error || rows.error) && <Alert type="error" showIcon title={!settingsOpen && error || pools.error || jobs.error || jobResource.error || rows.error}
        action={<Button onClick={() => setRevision(value => value + 1)}>重试读取</Button>} />}
      <p className="dca-pools-comparison-note">{mode === "history" ? "区间不同需谨慎比较；资金加权年化受投入时间和金额影响。" : "窗口可能重叠，历史到期胜率不代表未来盈利保证。"}金额按原币展示，未换汇。</p>
      <Table<PoolRow> rowKey="symbol" aria-label="股票池定投对比" columns={columns} dataSource={rows.data?.items ?? []} pagination={false}
        sortDirections={["descend", "ascend", "descend"]} showSorterTooltip={{ target: "sorter-icon" }}
        scroll={{ x: columns.length > 12 ? 1380 : 1340 }} tableLayout="fixed" sticky size="small" loading={Boolean(jobId && !rows.data && !rows.error)}
        locale={{ emptyText: jobId ? "没有匹配的结果" : "选择历史任务，或点击「新建计算」开始比较。" }}
        onChange={(_, __, order) => { const value = Array.isArray(order) ? order[0] : order; if (value.columnKey && value.order) { setSort(String(value.columnKey)); setDescending(value.order === "descend"); setPage(1); } }} />
      <Pagination current={page} pageSize={20} total={rows.data?.total ?? 0} onChange={setPage} showSizeChanger={false} showTotal={total => `共 ${total} 只股票`} />
    </section>
    <Drawer rootClassName="dca-pools-settings-drawer" title="新任务设置" size={440} open={settingsOpen} onClose={() => setSettingsOpen(false)}
      footer={<div className="dca-pools-settings-footer">
        <Button type="primary" block aria-label="开始计算" loading={busy} disabled={!valid} onClick={() => void action("/api/dca-pools/jobs", { ...parameters, pool_key: pool, mode,
          ...(mode === "history" ? { start_date: dates.start, end_date: dates.end } : {}) })}>开始计算</Button>
        <small>修改参数后需开始新任务。已有结果保留原始参数和成员快照。</small>
      </div>}>
      <section className="dca-pools-card"><p className="dca-pools-draft-note">设置新任务的股票池与投入规则。当前结果仍使用原任务参数。</p>
        {(error || pools.error) && <Alert type="error" showIcon title={error || pools.error} />}<label>股票池<Select aria-label="股票池" placeholder="选择股票池" showSearch optionFilterProp="label" value={pool} onChange={setPool} options={(pools.data?.items ?? []).map(p => ({ value: p.key, label: p.label }))} /></label>
        {mode === "history" ? <div className="dca-pools-date-range">
          <div className="dca-pools-date-range-heading"><span><CalendarOutlined aria-hidden />定投时间</span>
            <Select size="small" variant="filled" aria-label="定投时间快捷范围" value={datePreset} onChange={value => {
              setDatePreset(value);
              if (value !== "custom") setDates(poolDates(new Date(), Number(value)));
            }} options={[...KLINE_TIME_RANGE_OPTIONS.map(({ key, label }) => ({ value: key, label: key === "6" ? label : `最近${label}` })), { value: "custom", label: "自定义" }]} />
          </div>
          <div className="dca-pools-fields"><label>起始日期<input aria-label="起始日期" type="date" max={dates.end || poolDates().end} value={dates.start} onChange={e => { setDates({ ...dates, start: e.target.value }); setDatePreset("custom"); }} /></label>
            <label>截止日期<input aria-label="截止日期" type="date" min={dates.start || undefined} max={poolDates().end} value={dates.end} onChange={e => { setDates({ ...dates, end: e.target.value }); setDatePreset("custom"); }} /></label></div>
          <small>快捷范围以今天为截止日，可手动调整日期。</small>
        </div> : <p>遍历各股票本地全历史起投时间，按同一持有月数比较胜率。历史较短的股票显示数据不足。</p>}
        <div className="dca-pools-fields"><label>每期基准金额<InputNumber aria-label="每期基准金额" value={parameters.base_amount} min={1} max={1000000000} precision={0} onChange={v => update("base_amount", v)} /></label>
          <label>定投频率<Select aria-label="定投频率" value={parameters.frequency} onChange={v => update("frequency", v)} options={[{ value: "weekly", label: "每周" }, { value: "monthly", label: "每月" }]} /></label></div>
        {parameters.frequency === "weekly" ? <label>买入日<Select mode="multiple" aria-label="买入日" value={parameters.weekdays} onChange={v => update("weekdays", v)} options={[1,2,3,4,5,6,7].map((value, i) => ({ value, label: `周${"一二三四五六日"[i]}` }))} /></label>
          : <label>每月日期<InputNumber min={1} max={31} precision={0} value={parameters.month_day} onChange={v => update("month_day", v ?? 1)} /></label>}
        <details><summary>策略与成交参数</summary><div className="dca-pools-fields">
          <label>均线参考代码<Input value={parameters.reference_symbol} onChange={e => update("reference_symbol", e.target.value.toUpperCase())} /></label>
          <label>均线周期<Select value={parameters.ma_window} onChange={v => update("ma_window", v)} options={[180,250,500].map(value => ({ value, label: `${value} 日` }))} /></label>
          <label>蛋卷模式<Select value={parameters.danjuan_mode} onChange={v => update("danjuan_mode", v)} options={[{ value: "buy_less", label: "允许少投" }, { value: "fixed_minimum", label: "至少基准金额" }]} /></label>
          <label>成交模式<Select value={parameters.execution_mode} onChange={v => update("execution_mode", v)} options={[{ value: "close", label: "收盘价" }, { value: "bounded_close", label: "受限收盘价" }]} /></label>
          {([ ["fee_rate_bps", "费率（bp）", 1000], ["minimum_fee", "最低费用", 1000000], ["slippage_bps", "滑点（bp）", 1000],
            ["price_limit_bps", "价格上限（bp）", 10000], ["volume_participation_pct", "成交量参与率 %", 100] ] as const).map(([key, label, max]) => <label key={key}>{label}<InputNumber min={key === "volume_participation_pct" ? 0.0001 : 0} max={max} value={parameters[key]} onChange={v => update(key, v ?? (key === "volume_participation_pct" ? 100 : 0))} /></label>)}
        </div></details>
        <p>每只股票以自身币种投入同一数值的金额。按实际交易单位成交，策略可能追加资金；不进行汇率换算或组合收益汇总。</p>
      </section>
    </Drawer>
    <Drawer rootClassName="dca-pools-detail-drawer" title={<div className="dca-pools-detail-title">
      <span className="dca-pools-detail-icon"><FundOutlined aria-hidden /></span>
      <div><strong>{detailSelection?.row.name || detailSelection?.row.symbol}</strong><span>{mode === "history" ? "收益明细" : "定投胜率明细"}</span></div>
      <span className="dca-pools-detail-strategy">{strategyLabel(strategy, referenceSymbol)}</span>
    </div>} open={Boolean(detailSelection)} onClose={() => setDetailSelection(undefined)} size={1120} destroyOnHidden>
      {detailSelection && <DcaPoolDetail key={`${detailSelection.job.id}:${detailSelection.row.symbol}:${detailSelection.strategy}:${detailSelection.months}`} job={detailSelection.job} symbol={detailSelection.row.symbol} strategy={detailSelection.strategy} months={detailSelection.months} summary={detailSelection.row} />}
    </Drawer>
  </div>;
}
