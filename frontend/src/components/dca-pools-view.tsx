"use client";

import { DEFAULT_POOL_PARAMETERS, POOL_MONTH_PRESETS, usePoolWorkspace } from "@/components/dca-pools/use-pool-workspace";
import { useEffect, useEffectEvent, useState } from "react";
import { Alert, Button, Drawer, Input, InputNumber, Pagination, Popconfirm, Popover, Progress, Segmented, Select, Table, Tabs } from "antd";
import { BarChartOutlined, CalendarOutlined, DeleteOutlined, DownloadOutlined, FundOutlined, HistoryOutlined, InfoCircleOutlined, PieChartOutlined, PlusOutlined, SearchOutlined, SortAscendingOutlined, SortDescendingOutlined, WalletOutlined } from "@ant-design/icons";
import { DCA_STRATEGIES, strategyLabel, DCA_DESCRIPTIONS } from "./market-data/dca-format";
import { DcaPoolDetail } from "./dca-pool-detail";
import { DcaPortfolioView } from "./dca-pools/dca-portfolio-view";
import { DcaHoldingReviewView } from "./dca-pools/dca-holding-review-view";
import { poolSortOptions } from "@/lib/dca-pool-metrics";
import { POOL_AMOUNT_FIELDS, POOL_STATUS, canDeletePoolJob, isPoolActive, type PoolJob, type PoolMode, type PoolRow } from "@/lib/dca-pools";
import { formatScheduleSummary } from "@/lib/dca-schedule";
import { DcaConfigComposer } from "@/components/dca/dca-config-composer";
import { DcaPoolTaskOption } from "@/components/dca-pools/dca-pool-task-option";
import { DcaPoolSortOption } from "@/components/dca-pools/dca-pool-sort-option";
import { DcaPoolInsightsBand } from "@/components/dca-pools/dca-pool-insights-band";
import { usePoolResource } from "@/hooks/use-dca-pools";
import type { SymbolPoolDetail } from "@/lib/api-types/market-data";
import type { DcaParameters } from "@/lib/dca-config-rules";

type WorkspaceTab = PoolMode | "portfolio" | "holding-review";

export function DcaPoolsView() {
  const [mode, setMode] = useState<WorkspaceTab>("history");
  const [shared, setShared] = useState(true);
  const [drafts, setDrafts] = useState<Record<PoolMode, DcaParameters>>({ history: DEFAULT_POOL_PARAMETERS, rolling: DEFAULT_POOL_PARAMETERS });
  const setParameters = (origin: PoolMode, next: DcaParameters) => setDrafts(previous => shared
    ? { history: next, rolling: next } : { ...previous, [origin]: next });
  const changeShared = (next: boolean) => {
    setShared(next);
    if (next && (mode === "history" || mode === "rolling")) setDrafts(previous => ({ history: previous[mode], rolling: previous[mode] }));
  };
  const [transfer, setTransfer] = useState<{ job: PoolJob; target: PoolMode }>();
  const common = { shared, onSharedChange: changeShared, transfer,
    onTransfer: (job: PoolJob, target: PoolMode) => { setTransfer({ job, target }); setMode(target); } };
  return <div className="dca-pools-page">
    <header className="dca-pools-heading"><h1>股票池定投</h1>
      <Tabs activeKey={mode} onChange={key => setMode(key as WorkspaceTab)} items={[
        { key: "history", label: "历史定投", icon: <HistoryOutlined aria-hidden /> },
        { key: "rolling", label: "滚动回测", icon: <BarChartOutlined aria-hidden /> },
        { key: "portfolio", label: "组合定投", icon: <PieChartOutlined aria-hidden /> },
        { key: "holding-review", label: "持仓定投复盘", icon: <WalletOutlined aria-hidden /> },
      ]} />
      <span className="dca-pools-heading-caption">统一规则<span />逐股比较 &amp; 组合再平衡</span>
    </header>
    <div hidden={mode !== "history"}><PoolWorkspace mode="history" active={mode === "history"} parameters={drafts.history} onParametersChange={next => setParameters("history", next)} {...common} /></div>
    <div hidden={mode !== "rolling"}><PoolWorkspace mode="rolling" active={mode === "rolling"} parameters={drafts.rolling} onParametersChange={next => setParameters("rolling", next)} {...common} /></div>
    <div hidden={mode !== "portfolio"}><DcaPortfolioView active={mode === "portfolio"} /></div>
    <div hidden={mode !== "holding-review"}><DcaHoldingReviewView active={mode === "holding-review"} /></div>
  </div>;
}

function PoolWorkspace({ mode, active, shared, parameters: draft, onParametersChange, onSharedChange, transfer, onTransfer }: {
  mode: PoolMode; active: boolean; shared: boolean; parameters: DcaParameters; onParametersChange: (next: DcaParameters) => void;
  onSharedChange: (shared: boolean) => void; transfer?: { job: PoolJob; target: PoolMode }; onTransfer: (job: PoolJob, target: PoolMode) => void;
}) {
  const {
    jobId, selectJob, busy, jobs, job, rows, action, deleting, deleteJob, setError, setSettingsOpen,
    months, strategy, referenceSymbol, currency, sort, deleteError, query, setQuery, setPage, setCurrency,
    status, setStatus, setStrategy, setDetailSelection, setSort, setDescending, monthDraft, setMonthDraft, chooseMonths, extraSortOptions,
    descending, settingsOpen, error, pools, setRevision, columns, page, parameters, setParameters,
    startStep, setStartStep, pool, dates, setPool, datePreset, setDatePreset, setDates, detailSelection, cloneJobToDraft, draftRevision, density, setDensity, exportAll, exportProgress, openSymbol, submit, notificationContext,
  } = usePoolWorkspace({ mode, active, parameters: draft, setParameters: onParametersChange });
  const clone = useEffectEvent(cloneJobToDraft);
  useEffect(() => {
    if (transfer?.target === mode) clone(transfer.job);
  }, [transfer, mode]);
  const [previewKey, setPreviewKey] = useState<string>();
  const preview = usePoolResource<SymbolPoolDetail>(previewKey ? `/api/symbol-pools/${encodeURIComponent(previewKey)}` : null);
  const currentRows = rows.data?.items ?? [];
  const selectedJob = jobs.data?.items.find(item => item.id === jobId) ?? job;
  const currentIndex = currentRows.findIndex(row => row.symbol === detailSelection?.row.symbol);
  const navigate = (offset: number) => {
    if (!detailSelection || currentIndex < 0) return;
    const row = currentRows[currentIndex + offset];
    if (row) setDetailSelection({ ...detailSelection, row });
  };
  const keyboardNavigate = useEffectEvent(navigate);
  useEffect(() => {
    if (!active || !detailSelection) return;
    const keydown = (event: KeyboardEvent) => {
      if (event.target instanceof HTMLElement && event.target.closest("input:not([type=radio]):not([type=checkbox]), textarea, select, [contenteditable=true], [role=combobox]")) return;
      if (event.key === "[" || event.key === "]") { event.preventDefault(); keyboardNavigate(event.key === "[" ? -1 : 1); }
    };
    document.addEventListener("keydown", keydown);
    return () => document.removeEventListener("keydown", keydown);
  }, [active, detailSelection]);

  return <div className="dca-pools-workspace">
    {notificationContext}
    <section className="dca-pools-main">
      <div className="dca-pools-taskbar" aria-label="任务与结果">
        <div className="dca-pools-taskbar-row">
          <label className="dca-pools-task-picker"><span><FundOutlined aria-hidden />当前任务</span>
            <Select aria-label="历史任务" placeholder="选择历史任务" value={jobId} onChange={selectJob} disabled={busy}
              labelRender={() => <span className="dca-pool-task-selected">{selectedJob?.pool_name}</span>}
              options={(jobs.data?.items ?? []).map(j => ({ value: j.id, label: <DcaPoolTaskOption job={j} /> }))} />
          </label>
          {job && <div className="dca-pools-task-summary">
            <span className="dca-pools-job-status" data-status={job.status} title={`结果更新于 ${new Date(job.updated_at * 1000).toLocaleString()}`}>{POOL_STATUS[job.status]}</span>
            <span className="dca-pools-result-count">池内 <strong>{job.total}</strong> 只</span>
            <span className="dca-pools-counts" role="group" aria-label="当前口径的结果统计">{["succeeded", "failed", "insufficient"].map(key => <span key={key}>{POOL_STATUS[key]} <b>{rows.data?.counts[key] ?? job.counts[key] ?? 0}</b></span>)}</span>
          </div>}
          <div className="dca-pools-task-commands">
            {job && <div className="dca-pools-actions">{isPoolActive(job.status) && <Button disabled={job.status === "cancelling" || busy} onClick={() => void action(`/api/dca-pools/jobs/${job.id}/cancel`)}>取消任务</Button>}
            {!isPoolActive(job.status) && Boolean(job.counts.failed) && <Button disabled={busy} onClick={() => void action(`/api/dca-pools/jobs/${job.id}/retry`)}>重试失败项</Button>}
            <Button disabled={busy} onClick={() => cloneJobToDraft(job)}>基于此任务微调</Button>
            <Button disabled={busy} onClick={() => onTransfer(job, mode === "history" ? "rolling" : "history")}>{mode === "history" ? "用此参数跑滚动回测" : "用此参数跑历史定投"}</Button>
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
          <span>每期 <b>{job.parameters.base_amount?.toLocaleString("zh-CN") ?? "—"}</b> 原币 · {formatScheduleSummary(job.parameters)}</span>
          <span>{strategyLabel(strategy, referenceSymbol)}</span>
          {!currency && POOL_AMOUNT_FIELDS.includes(sort) && <span className="dca-pools-sort-note" role="note"><InfoCircleOutlined aria-hidden />按原币数值排序 · 未换汇</span>}
        </div> : <p className="dca-pools-snapshot-meta">选择历史任务查看结果，或新建计算开始比较。</p>}
        {job && isPoolActive(job.status) && <div className="dca-pools-task-progress"><Progress percent={Math.round(job.progress_pct)} size="small" />
          <span>{job.completed} / {job.total} 只已处理 · 后台计算会在离开页面后继续，结束后可删除。</span></div>}
        {deleteError && <Alert type="error" showIcon title={deleteError} />}
      </div>
      {rows.data && <DcaPoolInsightsBand results={rows.data} mode={mode} onDetail={openSymbol} />}
      <div className="dca-pools-results-toolbar">
        <Segmented aria-label="对比策略" value={strategy} onChange={value => {
          setStrategy(value); setPage(1); setDetailSelection(undefined);
          if (!poolSortOptions(mode, value).some(option => option.value === sort)) { setSort(mode === "history" ? "return_pct" : "win_rate_pct"); setDescending(true); }
        }} options={DCA_STRATEGIES.map(value => ({ value, label: strategyLabel(value, referenceSymbol) }))} />
        {mode === "rolling" && <div className="dca-weekday-pills" aria-label="滚动持有期限">
          {POOL_MONTH_PRESETS.map(([value, label]) => <Button key={value} size="small" type={months === value ? "primary" : "default"} onClick={() => chooseMonths(value)}>{label}</Button>)}
          <label>持有月数 <InputNumber variant="filled" aria-label="持有月数" min={3} max={1200} precision={0} value={monthDraft}
            onChange={setMonthDraft} onBlur={() => chooseMonths(monthDraft)} onPressEnter={() => chooseMonths(monthDraft)} /></label>
        </div>}
        <Input className="dca-pools-search" aria-label="搜索股票" prefix={<SearchOutlined aria-hidden />} allowClear variant="filled" placeholder="搜索代码或名称" value={query} onChange={e => { setQuery(e.target.value); setPage(1); }} />
        <Select variant="filled" aria-label="结果币种" value={currency} onChange={v => { setCurrency(v); setPage(1); }} options={[{ value: "", label: "全部币种" }, ...(rows.data?.currencies ?? []).map(value => ({ value, label: value }))]} />
        <Select variant="filled" aria-label="结果状态" value={status} onChange={v => { setStatus(v); setPage(1); }} options={[{ value: "", label: "全部状态" }, ...["succeeded", "failed", "insufficient", "pending", "running", "cancelled"].map(value => ({ value, label: POOL_STATUS[value] }))]} />
        <div className="dca-pools-extra-sort"><Select variant="filled" aria-label="更多指标排序" placeholder="更多指标排序" showSearch optionFilterProp="label" virtual={false}
          popupMatchSelectWidth={false} styles={{ popup: { root: { minWidth: 240 } } }}
          optionRender={option => <DcaPoolSortOption label={option.data.label} hint={option.data.hint} />}
          popupRender={menu => <>{menu}<p className="dca-pool-sort-note">未保存或无法计算的值不参与排序，始终排在最后。</p></>}
          value={extraSortOptions.some(option => option.value === sort) ? sort : undefined} options={extraSortOptions}
          onChange={value => { setSort(value); setPage(1); }} />
          <Button type="text" aria-label={descending ? "切换为升序" : "切换为降序"} title={descending ? "当前降序，点击切换" : "当前升序，点击切换"}
            icon={descending ? <SortDescendingOutlined /> : <SortAscendingOutlined />} onClick={() => { setDescending(!descending); setPage(1); }} />
        </div>
        <div className="dca-pools-toolbar-actions">
          <Segmented aria-label="列密度" size="small" value={density} onChange={setDensity}
            options={[{ value: "compact", label: "精简" }, { value: "full", label: "完整" }]} />
          {job && Boolean(rows.data?.total) && <>
            <Button type="text" size="small" icon={<DownloadOutlined aria-hidden />} loading={Boolean(exportProgress)} onClick={() => void exportAll("csv")}>
              {exportProgress ? `导出中 ${exportProgress.loaded}/${exportProgress.total}` : `导出全部 CSV（${rows.data?.total} 只）`}</Button>
            <Button type="text" size="small" icon={<DownloadOutlined aria-hidden />} disabled={Boolean(exportProgress)} onClick={() => void exportAll("md")}>导出全部 MD</Button>
          </>}
          <Popover trigger="click" placement="bottomRight" title="结果口径" content={<div className="dca-pools-result-note">
            <p>相同定投规则，比较股票池中每只股票的历史表现。</p>
            <p><strong>{strategyLabel(strategy, referenceSymbol)}</strong> · {DCA_DESCRIPTIONS[strategy]}</p>
            <p>{mode === "history" ? "区间不同需谨慎比较；资金加权年化受投入时间和金额影响。额外补资已计入本金；极值展示同日盈亏；盈亏时间按自然日统计。" : "窗口可能重叠，历史到期胜率与回本统计不代表未来表现。同一持有期限的历史样本统计，不代表未来盈利保证。"}</p>
            <p>金额按原币展示和数值排序，未做汇率换算；可选单一币种比较。表格随桌面宽度调整，窄窗口可横向滚动；点击合约打开 K 线定投复盘。</p>
            <p>主表优先展示收益与风险；「完整指标」可查看资金、波动率、回本与执行分布。更多指标排序会临时显示排序值；pp 表示百分点，缺失字段不按零处理。</p>
            {job && <p>保存的模拟费用：费率 {job.parameters.fee_rate_bps ?? "未保存"} bp，最低费用 {job.parameters.minimum_fee ?? "未保存"} 原币，滑点 {job.parameters.slippage_bps ?? "未保存"} bp。0 表示模拟未计入对应成本。</p>}
            {job && <p>任务创建于 {new Date(job.created_at * 1000).toLocaleString()}</p>}
          </div>}>
            <Button type="text" icon={<InfoCircleOutlined aria-hidden />}>口径说明</Button>
          </Popover>
        </div>
      </div>
      {(!settingsOpen && error || pools.error || jobs.error || rows.error) && <Alert type="error" showIcon title={!settingsOpen && error || pools.error || jobs.error || rows.error}
        action={<Button onClick={() => setRevision(value => value + 1)}>重试读取</Button>} />}
      <Table<PoolRow> rowKey="symbol" aria-label="股票池定投对比" columns={columns} dataSource={rows.data?.items ?? []} pagination={false}
        sortDirections={["descend", "ascend", "descend"]} showSorterTooltip={{ target: "sorter-icon" }}
        scroll={{ x: density === "full" ? 1380 : 960 }} tableLayout="fixed" sticky size="small" loading={Boolean(jobId && !rows.data && !rows.error)}
        locale={{ emptyText: jobId ? "没有匹配的结果" : "选择历史任务，或点击「新建计算」开始比较。" }}
        onChange={(_, __, order) => { const value = Array.isArray(order) ? order[0] : order; if (value.columnKey && value.order) { setSort(String(value.columnKey)); setDescending(value.order === "descend"); setPage(1); } }} />
      <Pagination current={page} pageSize={20} total={rows.data?.total ?? 0} onChange={setPage} showSizeChanger={false} showTotal={total => `共 ${total} 只股票`} />
    </section>
    <Drawer rootClassName="dca-pools-settings-drawer" title="新任务设置" size={540} open={active && settingsOpen}
      destroyOnHidden onClose={() => setSettingsOpen(false)}>
      {(error || pools.error) && <Alert type="error" showIcon title={error || pools.error} />}
      <DcaConfigComposer key={draftRevision} surface={`pool-${mode}`} value={parameters} onChange={setParameters}
        currency="原币" disabled={busy} submitLabel="开始计算" onSubmit={submit} onCancel={() => setSettingsOpen(false)}
        poolSlot={{ pools: pools.data?.items ?? [], selectedPoolKey: pool, onPoolChange: setPool, onPreviewPool: setPreviewKey }}
        dateRangeSlot={mode === "history" ? { startDate: dates.start, endDate: dates.end, preset: datePreset, onChange: range => {
          setDates({ start: range.startDate, end: range.endDate }); setDatePreset(range.preset);
        } } : undefined}
        rollingSlot={mode === "rolling" ? { startStep, onStartStepChange: setStartStep } : undefined}
        sharedSyncSlot={{ shared, onSharedChange }} />
    </Drawer>
    <Drawer title="股票池成分" open={active && Boolean(previewKey)} onClose={() => setPreviewKey(undefined)} size={400}>
      {preview.error && <Alert type="error" title={preview.error} />}
      {preview.data?.members.map(item => <p key={item.symbol}>{item.symbol} · {item.name}</p>)}
    </Drawer>
    <Drawer rootClassName="dca-pools-detail-drawer" title={<div className="dca-pools-detail-title">
      <span className="dca-pools-detail-icon"><FundOutlined aria-hidden /></span>
      <div><strong>{detailSelection?.row.name || detailSelection?.row.symbol}</strong><span>{mode === "history" ? "收益明细" : "滚动回测明细"}</span></div>
      {detailSelection && <div className="dca-pool-detail-navigation">
        <Button size="small" disabled={currentIndex <= 0} onClick={() => navigate(-1)}>← 上一只</Button>
        <span>{currentIndex >= 0 ? `${currentIndex + 1} / ${currentRows.length}` : detailSelection.row.symbol}</span>
        <Button size="small" disabled={currentIndex < 0 || currentIndex >= currentRows.length - 1} onClick={() => navigate(1)}>下一只 →</Button>
        <Segmented size="small" aria-label="明细策略" value={detailSelection.strategy}
          onChange={value => setDetailSelection({ ...detailSelection, strategy: value })}
          options={DCA_STRATEGIES.map(value => ({ value, label: strategyLabel(value, referenceSymbol) }))} />
        {mode === "rolling" && <div className="dca-weekday-pills" aria-label="明细持有期限">
          {POOL_MONTH_PRESETS.map(([value, label]) => <Button size="small" key={value} type={detailSelection.months === value ? "primary" : "default"}
            onClick={() => setDetailSelection({ ...detailSelection, months: value })}>{label}</Button>)}
        </div>}
      </div>}
    </div>} open={active && Boolean(detailSelection)} onClose={() => setDetailSelection(undefined)} size={1120} destroyOnHidden>
      {detailSelection && <DcaPoolDetail key={`${detailSelection.job.id}:${detailSelection.row.symbol}`} job={detailSelection.job} symbol={detailSelection.row.symbol} strategy={detailSelection.strategy} months={detailSelection.months} summary={detailSelection.row} initialStrategy={strategy} initialMonths={months} onMonthsChange={value => setDetailSelection({ ...detailSelection, months: value })} />}
    </Drawer>
  </div>;
}
