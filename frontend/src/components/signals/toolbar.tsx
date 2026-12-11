"use client";

import {
  BookOutlined,
  CheckOutlined,
  ClearOutlined,
  DeleteOutlined,
  PlusOutlined,
} from "@ant-design/icons";
import {
  Button,
  DatePicker,
  Select,
  Slider,
} from "antd";
import dayjs from "dayjs";
import { memo, useEffect, useMemo, useRef, useState } from "react";
import type { SignalSegmentDirection, SignalSegmentFilterPayload } from "@/lib/api-types/signals";
import {
  buildScopeOptions,
  CAPITAL_LIMIT_OPTIONS,
  CLOSED_FILTER_OPTIONS,
  dateToMs,
  DAY_OPTIONS,
  defaultDateRange,
  DIRECTION_OPTIONS,
  DIRECTION_RETURN_PRESETS,
  HOLDING_DAYS_PRESETS,
  MAX_DATE_MS,
  MIN_DATE_MS,
  msToDate,
  SORT_OPTIONS,
  SIGNAL_COUNT_UNLIMITED,
  WIN_RATE_UNLIMITED,
  WIN_RATE_PRESETS,
  SIGNAL_COUNT_PRESETS,
  type ScopeFilterValue,
  type SignalClosedFilter,
} from "./utils";

export type SignalToolbarSidebarMode = "full" | "toolbar-collapsed" | "hidden";

export type SignalToolbarProps = {
  // 父容器持有的侧栏三态，三态轮转由父容器驱；本组件只渲染 current 状态。
  sidebarMode: SignalToolbarSidebarMode;
  onCycleSidebarMode: () => void;
  days: number;
  startYear: number | null;
  endYear: number | null;
  // 日级窗口（YYYY-MM-DD）：signals 工具栏从年份 Select 升级到 Slider.Range 后，
  // 用 start_date/end_date 替代年份窗口；与 start_year/end_year 并存，
  // K 线面板等其他入口继续走年份路径。
  startDate: string | null;
  endDate: string | null;
  useDateWindow: boolean;
  useYearWindow: boolean;
  selectedSignalKey: string;
  selectedScope: ScopeFilterValue;
  closedFilter: SignalClosedFilter;
  direction: SignalSegmentDirection;
  eventTypeFilter: string;
  minHoldingDays: number | undefined;
  minReturn: number | undefined;
  minWinRate: number | undefined;
  minSignalCount: number | undefined;
  sort: string;
  signalOptions: { key: string; label: string }[];
  scopeOptions: ReturnType<typeof buildScopeOptions>;
  eventTypeOptions: { value: string; label: string }[];
  presetOptions: Array<{ value: number; label: string; payload: SignalSegmentFilterPayload }>;
  activePresetId: number | null;
  selectedPresetName: string | undefined;
  savingPreset: boolean;
  deletingPresetId: number | null;
  capitalLimits: Record<string, number | null>;
  marketOptions: { key: string; label: string }[];
  onCapitalLimitChange: (market: string, value: number | null) => void;
  onDaysChange: (value: number) => void;
  onStartYearChange: (value: number | null) => void;
  onEndYearChange: (value: number | null) => void;
  onStartDateChange: (value: string | null) => void;
  onEndDateChange: (value: string | null) => void;
  onClearDateRange: () => void;
  onSignalKeyChange: (value: string) => void;
  onScopeChange: (value: ScopeFilterValue) => void;
  onClosedFilterChange: (value: SignalClosedFilter) => void;
  onDirectionChange: (value: SignalSegmentDirection) => void;
  onEventTypeChange: (value: string) => void;
  onMinHoldingDaysChange: (value: number | undefined) => void;
  onMinReturnChange: (value: number | undefined) => void;
  onMinWinRateChange: (value: number | undefined) => void;
  onMinSignalCountChange: (value: number | undefined) => void;
  onSortChange: (value: string) => void;
  onSelectPreset: (id: number | null) => void;
  onSavePreset: () => void;
  onDeletePreset: (id: number, name: string) => void;
};

// 进阶 / 基本面子组折叠状态保留为本地状态，因为它们是工具栏内部的二级折叠，
// 与外层三态独立。其余原 toolbarCollapsed 已被 sidebarMode 取代。
const TOOLBAR_GROUP_ADVANCED_KEY = "signals.toolbar.group.advanced";
// 起止日期范围比 进阶 更常用，但又比「核心筛选（每条信号都会看）」频率低，
// 因此单独成面板并默认收起，避免首屏一次性塞进太多组件；用户展开后调整日期窗口。
const TOOLBAR_GROUP_DATE_RANGE_KEY = "signals.toolbar.group.date-range";

function useLocalStorageCollapse(key: string, defaultOpen: boolean): [boolean, (open: boolean) => void] {
  const [open, setOpen] = useState(defaultOpen);
  const isHydratedRef = useRef(false);
  useEffect(() => {
    if (typeof window === "undefined") return;
    if (!isHydratedRef.current) {
      isHydratedRef.current = true;
      const stored = window.localStorage.getItem(key);
      if (stored !== null)
        // eslint-disable-next-line react-hooks/set-state-in-effect
        setOpen(stored === "true");
      return;
    }
    window.localStorage.setItem(key, String(open));
  }, [key, open]);
  return [open, setOpen];
}

// 工具栏内部筛选 body 是否折叠：从 sidebarMode 派生，避免维护两份独立状态。
function deriveFilterCollapsed(mode: SignalToolbarSidebarMode): boolean {
  return mode === "toolbar-collapsed";
}

export function SignalToolbarImpl(props: SignalToolbarProps) {
  const {
    sidebarMode,
    onCycleSidebarMode,
    days,
    // startYear / endYear 仍由父组件传入（K 线面板等其他入口继续用），
    // 但 signals 工具栏自身已切到日级窗口，暂不消费这两个字段。
    startDate,
    endDate,
    useDateWindow,
    useYearWindow,
    selectedSignalKey,
    selectedScope,
    closedFilter,
    direction,
    eventTypeFilter,
    minHoldingDays,
    minReturn,
    minWinRate,
    minSignalCount,
    sort,
    signalOptions,
    scopeOptions,
    eventTypeOptions,
    presetOptions,
    activePresetId,
    selectedPresetName,
    savingPreset,
    deletingPresetId,
    capitalLimits,
    marketOptions,
    onCapitalLimitChange,
    onDaysChange,
    onStartYearChange,
    onEndYearChange,
    onStartDateChange,
    onEndDateChange,
    onClearDateRange,
    onSignalKeyChange,
    onScopeChange,
    onClosedFilterChange,
    onDirectionChange,
    onEventTypeChange,
    onMinHoldingDaysChange,
    onMinReturnChange,
    onMinWinRateChange,
    onMinSignalCountChange,
    onSortChange,
    onSelectPreset,
    onSavePreset,
    onDeletePreset,
  } = props;

  const filterCollapsed = deriveFilterCollapsed(sidebarMode);
  const [advancedExpanded, setAdvancedExpanded] = useLocalStorageCollapse(TOOLBAR_GROUP_ADVANCED_KEY, false);
  const [capitalExpanded, setCapitalExpanded] = useLocalStorageCollapse("signals.toolbar.group.capital", false);
  const capitalLimitOptions = CAPITAL_LIMIT_OPTIONS;
  const [dateRangeExpanded, setDateRangeExpanded] = useLocalStorageCollapse(TOOLBAR_GROUP_DATE_RANGE_KEY, false);

  // presetOptions / signalOptions 在父组件已经 useMemo 稳定，但子组件拿到后
  // 还要再 map 成 antd Select 期望的 { value, label } 形状——把这一层 map
  // 提到 useMemo，引用稳定才能让 antd Select 在 props 比对时省掉 .map 的重生成。
  const presetOptionItems = useMemo(
    () => presetOptions.map((item) => ({ value: item.value, label: item.label })),
    [presetOptions],
  );
  const signalOptionItems = useMemo(
    () => signalOptions.map((item) => ({ value: item.key, label: item.label })),
    [signalOptions],
  );

  // toggle 按钮文案：full → 收起筛选；toolbar-collapsed → 收起整栏；hidden 不渲染。
  const toggleLabel = filterCollapsed ? "收起整栏" : "收起筛选";
  const toggleIcon = filterCollapsed ? "▸▸" : "▾";

  // —— 起止日期范围（Slider + DatePicker）派生 ——
  // 拖动滑块 / 改 DatePicker 不直接触发请求，先写本地 draft，用户点
  // 「确认日期范围」才一次性提交给父组件，避免一次拖动产生几十次请求。
  // draft 用对象统一存「start / end」，避免 startDate 和 endDate 单独 dirty
  // 状态不一致。
  const fallbackRange = useMemo(() => defaultDateRange(), []);
  type DateDraft = { start: string | null; end: string | null };
  const [dateDraft, setDateDraft] = useState<DateDraft | null>(null);
  // 父组件 startDate / endDate 变化时（应用预设 / 清空）清掉 draft。
  // 用 ref 跟踪上一次同步过的 props 值，仅当 props 真的更新时才 setState；
  // 首屏 mount 时 ref 已等于 props，跳过 setState，避免初始空渲染抖动。
  const lastSyncedStartDateRef = useRef<string | null | undefined>(startDate);
  const lastSyncedEndDateRef = useRef<string | null | undefined>(endDate);
  useEffect(() => {
    if (lastSyncedStartDateRef.current === startDate) return;
    lastSyncedStartDateRef.current = startDate;
    setDateDraft(null);
  }, [startDate]);
  useEffect(() => {
    if (lastSyncedEndDateRef.current === endDate) return;
    lastSyncedEndDateRef.current = endDate;
    setDateDraft(null);
  }, [endDate]);
  // UI 实际显示值：未修改时跟随 props，修改时使用 draft
  const effectiveStartDate = dateDraft ? dateDraft.start : startDate;
  const effectiveEndDate = dateDraft ? dateDraft.end : endDate;

  const draftStartMs = dateToMs(effectiveStartDate ?? fallbackRange.start) ?? MIN_DATE_MS;
  const draftEndMs = dateToMs(effectiveEndDate ?? fallbackRange.end) ?? MAX_DATE_MS;
  // 防御：保证 start <= end（数据脏时也允许 UI 拖动）
  const orderedDraftStartMs = Math.min(draftStartMs, draftEndMs);
  const orderedDraftEndMs = Math.max(draftStartMs, draftEndMs);
  const dateRangeSliderValue: [number, number] = [orderedDraftStartMs, orderedDraftEndMs];
  // draft 是否存在：未修改时确认/取消按钮禁用
  const draftDirty = dateDraft !== null;

  // 每 5 年标一个年份刻度，避免 marks 过密；端点附近额外标一个最近年份。
  const dateRangeMarks = useMemo(() => {
    const marks: Record<number, string> = {};
    const minYear = new Date(MIN_DATE_MS).getFullYear();
    const maxYear = new Date(MAX_DATE_MS).getFullYear();
    for (let year = minYear; year <= maxYear; year += 5) {
      const ms = new Date(year, 0, 1).getTime();
      if (ms >= MIN_DATE_MS && ms <= MAX_DATE_MS) {
        marks[ms] = String(year);
      }
    }
    // 强制包含最近一年（2026），让用户能看到当下位置
    const currentYearMs = new Date(new Date().getFullYear(), 0, 1).getTime();
    if (currentYearMs >= MIN_DATE_MS && currentYearMs <= MAX_DATE_MS) {
      marks[currentYearMs] = String(new Date().getFullYear());
    }
    return marks;
  }, []);

  const tooltipFormatter = (value: number | undefined): string => msToDate(value) ?? "";

  // Slider 拖动 / DatePicker 改值 → 只更新 draft，不调父组件。
  const handleSliderChange = (value: number | number[]) => {
    if (!Array.isArray(value) || value.length !== 2) return;
    const [nextStart, nextEnd] = value;
    const nextStartIso = msToDate(Math.min(nextStart, nextEnd));
    const nextEndIso = msToDate(Math.max(nextStart, nextEnd));
    setDateDraft({ start: nextStartIso, end: nextEndIso });
  };

  // DatePicker：start 变化时若超过当前 draft 的 end 自动收紧 draft 的 end；end 反之。
  const handleStartDatePickerChange = (value: unknown) => {
    const dateValue = value as { format?: (fmt: string) => string } | null;
    const iso = dateValue?.format?.("YYYY-MM-DD") ?? null;
    const baseEnd = (dateDraft ? dateDraft.end : endDate) as string | null;
    let nextEnd = baseEnd;
    if (iso && baseEnd) {
      const startMsLocal = dateToMs(iso);
      const endMsLocal = dateToMs(baseEnd);
      if (startMsLocal !== null && endMsLocal !== null && startMsLocal > endMsLocal) {
        nextEnd = iso;
      }
    }
    setDateDraft({ start: iso, end: nextEnd });
  };

  const handleEndDatePickerChange = (value: unknown) => {
    const dateValue = value as { format?: (fmt: string) => string } | null;
    const iso = dateValue?.format?.("YYYY-MM-DD") ?? null;
    const baseStart = (dateDraft ? dateDraft.start : startDate) as string | null;
    let nextStart = baseStart;
    if (iso && baseStart) {
      const startMsLocal = dateToMs(baseStart);
      const endMsLocal = dateToMs(iso);
      if (startMsLocal !== null && endMsLocal !== null && endMsLocal < startMsLocal) {
        nextStart = iso;
      }
    }
    setDateDraft({ start: nextStart, end: iso });
  };

  // 「确认」：把 draft 一次性提交给父组件，触发 URL 重新计算与后台请求。
  const handleConfirmDateRange = () => {
    onStartDateChange(effectiveStartDate);
    onEndDateChange(effectiveEndDate);
    setDateDraft(null);
  };

  // 「取消」：丢弃本地修改，UI 回到父组件当前值。
  const handleCancelDateRange = () => {
    setDateDraft(null);
  };

  const disableFutureDate = (current: unknown): boolean => {
    const dayValue = current as { isAfter?: (other: unknown, unit: string) => boolean } | null;
    if (!dayValue?.isAfter) return false;
    const today = new Date();
    return Boolean(dayValue.isAfter(today, "day"));
  };

  // DatePicker 受控值：DatePicker 接受 dayjs 实例或 null。
  const toDayjsOrNull = (iso: string | null): unknown => {
    if (!iso) return null;
    return dayjs(iso);
  };

  const startDatePickerValue = toDayjsOrNull(effectiveStartDate ?? fallbackRange.start);
  const endDatePickerValue = toDayjsOrNull(effectiveEndDate ?? fallbackRange.end);

  return (
    <section className="signal-toolbar" aria-label="信号筛选与方案">
      <header className="signal-toolbar-header">
        <span className="signal-toolbar-header-label">筛选条件</span>
        <button
          type="button"
          className="signal-toolbar-toggle"
          onClick={onCycleSidebarMode}
          aria-expanded={!filterCollapsed}
          aria-label={`${toggleLabel}（点击进入下一状态，full → 收起筛选 → 收起整栏 → 隐藏）`}
        >
          <span className="signal-toolbar-toggle-caret" aria-hidden>
            {toggleIcon}
          </span>
          <span>{toggleLabel}</span>
        </button>
      </header>

      {/* —— 方案区：常驻顶部，折叠筛选时仍可访问 —— */}
      <div className="signal-toolbar-actions" role="group" aria-label="筛选方案">
        <BookOutlined />
        <Select
          aria-label="应用已保存的筛选方案"
          className="signal-toolbar-preset"
          value={activePresetId ?? undefined}
          allowClear
          placeholder={
            presetOptions.length === 0
              ? "尚未保存方案，先调整筛选条件再保存"
              : "选择方案快速应用"
          }
          options={presetOptionItems}
          onChange={(value) => {
            if (value === undefined || value === null) onSelectPreset(null);
          }}
          onSelect={(value) => {
            const numericValue = typeof value === "number" ? value : Number(value);
            if (Number.isFinite(numericValue)) onSelectPreset(numericValue);
          }}
          popupMatchSelectWidth={false}
          notFoundContent={presetOptions.length === 0 ? <span>暂无方案</span> : undefined}
        />
        {activePresetId !== null && selectedPresetName ? (
          <Button
            danger
            size="small"
            icon={<DeleteOutlined />}
            loading={deletingPresetId === activePresetId}
            onClick={() => onDeletePreset(activePresetId, selectedPresetName)}
          >
            删除方案
          </Button>
        ) : null}
        <Button
          type="primary"
          icon={<PlusOutlined />}
          loading={savingPreset}
          onClick={onSavePreset}
        >
          保存为方案
        </Button>
      </div>

      {!filterCollapsed ? (
        <>
          <div className="signal-toolbar-divider is-horizontal" aria-hidden />
          <div id="signal-toolbar-body" className="signal-toolbar-body">

          {/* —— 核心筛选 默认展开 —— */}
          <div className="signal-toolbar-group-section">
            <div className="signal-toolbar-row">
              <label className="signal-field is-compact">
                <span>范围</span>
                <Select
                  aria-label="选择最近信号时间范围"
                  value={days}
                  options={DAY_OPTIONS}
                  onChange={(value) => {
                    onDaysChange(value);
                    // 选了「最近 N 天」就清空日期与年份窗口，三套字段互斥。
                    onStartYearChange(null);
                    onEndYearChange(null);
                    onClearDateRange();
                  }}
                  disabled={useYearWindow || useDateWindow}
                  popupMatchSelectWidth={false}
                />
              </label>
              <label className="signal-field is-status">
                <span>闭合状态</span>
                <Select
                  value={closedFilter}
                  aria-label="按信号是否闭合筛选最近事件"
                  options={CLOSED_FILTER_OPTIONS}
                  onChange={(value) => onClosedFilterChange(value)}
                  popupMatchSelectWidth={false}
                />
              </label>
              <label className="signal-field">
                <span>信号</span>
                <Select
                  value={selectedSignalKey}
                  aria-label="按信号筛选最近事件"
                  options={signalOptionItems}
                  onChange={(value) => onSignalKeyChange(value)}
                  popupMatchSelectWidth={false}
                />
              </label>
              <label className="signal-field is-direction">
                <span>方向</span>
                <Select
                  value={direction}
                  aria-label="按做多 / 做空方向筛选信号"
                  options={DIRECTION_OPTIONS}
                  onChange={(value) => onDirectionChange(value)}
                  popupMatchSelectWidth={false}
                />
              </label>
              <label className="signal-field">
                <span>范围</span>
                <Select
                  value={selectedScope}
                  aria-label="按市场或合约池筛选最近事件"
                  options={scopeOptions}
                  onChange={(value) => onScopeChange(value as ScopeFilterValue)}
                  popupMatchSelectWidth={false}
                />
              </label>
              <label className="signal-field is-win-rate">
                <span>胜率≥</span>
                <Select
                  value={minWinRate ?? WIN_RATE_UNLIMITED}
                  aria-label="按窗口内合约胜率下限筛选"
                  options={WIN_RATE_PRESETS}
                  onChange={(value) => onMinWinRateChange(typeof value === "number" ? value : undefined)}
                  popupMatchSelectWidth={false}
                />
              </label>
              <label className="signal-field is-signal-count">
                <span>出现次数≥</span>
                <Select
                  value={minSignalCount ?? SIGNAL_COUNT_UNLIMITED}
                  aria-label="按信号出现次数下限筛选"
                  options={SIGNAL_COUNT_PRESETS}
                  onChange={(value) => onMinSignalCountChange(typeof value === "number" ? value : undefined)}
                  popupMatchSelectWidth={false}
                />
              </label>
 <label className="signal-field is-sort">
                <span>排序</span>
                <Select
                  value={sort}
                  aria-label="选择最近信号排序方式"
                  options={SORT_OPTIONS}
                  onChange={(value) => onSortChange(value)}
                  popupMatchSelectWidth={false}
                />
              </label>
            </div>
          </div>

          {/* —— 起止日期：单独成面板，默认收起 ——
               Slider.Range 双滑块 + DatePicker 回填；选中 draft → 「确认」才提交。
               单独成面板的原因：日期控件占整行宽度，挤在核心筛选末尾会让核心筛选
               视觉重心偏左；折叠掉默认收起后，核心筛选保持紧凑排版。 */}
          <div className="signal-toolbar-group-section">
            <button
              type="button"
              className="signal-toolbar-group-header"
              onClick={() => setDateRangeExpanded(!dateRangeExpanded)}
              aria-expanded={dateRangeExpanded}
            >
              <span className="signal-toolbar-group-caret" aria-hidden>
                {dateRangeExpanded ? "▾" : "▸"}
              </span>
              <span>起止日期</span>
            </button>
            {dateRangeExpanded ? (
              <div className="signal-toolbar-group-body">
                <div className={`signal-field is-date-range${draftDirty ? " is-draft" : ""}`}>
                  <div className="signal-field-row">
                    <span>起止日期</span>
                    <span className="signal-field-hint">
                      {draftDirty
                        ? "日期已修改但未确认，点「确认」才触发查询"
                        : "拖动滑块或点日期框调整；修改后要点「确认」才触发请求"}
                    </span>
                  </div>
                  <Slider
                    range
                    min={MIN_DATE_MS}
                    max={MAX_DATE_MS}
                    step={86_400_000}
                    value={dateRangeSliderValue}
                    onChange={handleSliderChange}
                    marks={dateRangeMarks}
                    tooltip={{ formatter: tooltipFormatter }}
                    aria-label="选择信号起止日期"
                    disabled={useYearWindow}
                  />
                  <div className="signal-date-range-inputs">
                    <DatePicker
                      aria-label="信号起始日期"
                      value={startDatePickerValue}
                      onChange={handleStartDatePickerChange}
                      format="YYYY-MM-DD"
                      allowClear={false}
                      disabled={useYearWindow}
                      placeholder="起始日期"
                      disabledDate={disableFutureDate}
                    />
                    <span className="signal-date-range-separator" aria-hidden>→</span>
                    <DatePicker
                      aria-label="信号结束日期"
                      value={endDatePickerValue}
                      onChange={handleEndDatePickerChange}
                      format="YYYY-MM-DD"
                      allowClear={false}
                      disabled={useYearWindow}
                      placeholder="结束日期"
                      disabledDate={disableFutureDate}
                    />
                    <Button
                      size="small"
                      icon={<ClearOutlined />}
                      onClick={onClearDateRange}
                      disabled={!useDateWindow || useYearWindow}
                      aria-label="清空日期窗口，回到天数模式"
                    >
                      清空
                    </Button>
                  </div>
                  <div className="signal-date-range-actions">
                    <Button
                      size="small"
                      onClick={handleCancelDateRange}
                      disabled={!draftDirty}
                      aria-label="放弃本地修改，恢复到已应用的日期范围"
                    >
                      取消
                    </Button>
                    <Button
                      size="small"
                      type="primary"
                      icon={<CheckOutlined />}
                      onClick={handleConfirmDateRange}
                      disabled={!draftDirty}
                      aria-label="确认日期范围，触发查询"
                    >
                      确认
                    </Button>
                  </div>
                </div>
              </div>
            ) : null}
          </div>

          {/* —— 进阶筛选 默认收起 —— */}
          <div className="signal-toolbar-group-section">
            <button
              type="button"
              className="signal-toolbar-group-header"
              onClick={() => setAdvancedExpanded(!advancedExpanded)}
              aria-expanded={advancedExpanded}
            >
              <span className="signal-toolbar-group-caret" aria-hidden>
                {advancedExpanded ? "▾" : "▸"}
              </span>
              <span>进阶筛选</span>
            </button>
            {advancedExpanded ? (
              <div className="signal-toolbar-group-body">
                <div className="signal-toolbar-row">
                  <label className="signal-field is-event-type">
                    <span>事件类型</span>
                    <Select
                      value={eventTypeFilter}
                      aria-label="按触发事件类型筛选"
                      options={eventTypeOptions}
                      onChange={(value) => onEventTypeChange(value)}
                      popupMatchSelectWidth={false}
                    />
                  </label>
                  <label className="signal-field is-holding-days">
                    <span>持仓≥</span>
                    <Select
                      value={minHoldingDays ?? 0}
                      aria-label="按最小持仓天数筛选"
                      options={HOLDING_DAYS_PRESETS}
                      onChange={(value) => onMinHoldingDaysChange(value === 0 ? undefined : value)}
                      popupMatchSelectWidth={false}
                    />
                  </label>
                  <label className="signal-field is-return-threshold">
                    <span>收益≥</span>
                    <Select
                      value={minReturn}
                      aria-label="按最小方向收益筛选"
                      options={DIRECTION_RETURN_PRESETS}
                      onChange={(value) => onMinReturnChange(value)}
                      popupMatchSelectWidth={false}
                    />
                  </label>
                </div>
              </div>
            ) : null}
          </div>

          {/* —— 资金限制 默认收起 —— */}
          <div className="signal-toolbar-group-section">
            <button
              type="button"
              className="signal-toolbar-group-header"
              onClick={() => setCapitalExpanded(!capitalExpanded)}
              aria-expanded={capitalExpanded}
            >
              <span className="signal-toolbar-group-caret" aria-hidden>
                {capitalExpanded ? "▾" : "▸"}
              </span>
              <span>资金限制</span>
            </button>
            {capitalExpanded ? (
              <div className="signal-toolbar-group-body">
                <div className="signal-toolbar-row is-capital-limits">
                  {marketOptions.map((opt) => (
                    <label key={opt.key} className="signal-field is-capital-limit">
                      <span>{opt.label}</span>
                      <Select
                        value={capitalLimits[opt.key] ?? undefined}
                        options={capitalLimitOptions}
                        aria-label={`${opt.label}资金上限`}
                        placeholder="无限制"
                        allowClear
                        onChange={(value) => onCapitalLimitChange(opt.key, value ?? null)}
                        popupMatchSelectWidth={false}
                      />
                    </label>
                  ))}
                </div>
              </div>
            ) : null}
          </div>

        </div>
        </>
      ) : null}
    </section>
  );
}

// React.memo 包一层：父容器持有大量 state (tab/sidebar/loading/分页等)，
// 当这些 state 变化时父级会重渲染；本组件依赖 ~30 个 props，
// 全部用 React.memo + 父级 useCallback 稳定回调后，
// prop 没变就能直接跳过整个组件函数体。
export const SignalToolbar = memo(SignalToolbarImpl);
