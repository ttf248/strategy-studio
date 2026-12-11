export type DcaSchedulePreset = "daily" | "weekly_single" | "weekly_custom" | "monthly";

export type DcaScheduleFields = {
  frequency: "weekly" | "monthly";
  weekdays: number[];
  month_day: number;
};

export const TRADING_WEEKDAYS = [1, 2, 3, 4, 5] as const;
export const WEEKDAY_LABELS = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"] as const;

export const DCA_SCHEDULE_PRESET_OPTIONS: { value: DcaSchedulePreset; label: string; description: string }[] = [
  { value: "daily", label: "按天", description: "每个交易日（周一至周五）投入" },
  { value: "weekly_single", label: "按周", description: "每周固定 1 个买入日" },
  { value: "weekly_custom", label: "按周几", description: "自定义每周多个买入日" },
  { value: "monthly", label: "按月", description: "每月固定日期（短月按月末）" },
];

function normalizeWeekdays(weekdays: number[]): number[] {
  return Array.from(new Set(weekdays.filter((day) => Number.isInteger(day) && day >= 1 && day <= 7))).sort((a, b) => a - b);
}

export function detectSchedulePreset(fields: Pick<DcaScheduleFields, "frequency" | "weekdays">): DcaSchedulePreset {
  if (fields.frequency === "monthly") return "monthly";
  const days = normalizeWeekdays(fields.weekdays);
  if (days.length === TRADING_WEEKDAYS.length && TRADING_WEEKDAYS.every((day, index) => days[index] === day)) {
    return "daily";
  }
  if (days.length === 1) return "weekly_single";
  return "weekly_custom";
}

export function applySchedulePreset<T extends DcaScheduleFields>(fields: T, preset: DcaSchedulePreset): T {
  const currentDays = normalizeWeekdays(fields.weekdays);
  if (preset === "daily") {
    return { ...fields, frequency: "weekly", weekdays: [...TRADING_WEEKDAYS] };
  }
  if (preset === "weekly_single") {
    const picked = currentDays.length === 1 ? currentDays[0] : currentDays.includes(3) ? 3 : currentDays[0] ?? 3;
    return { ...fields, frequency: "weekly", weekdays: [picked] };
  }
  if (preset === "weekly_custom") {
    const isDaily = currentDays.length === TRADING_WEEKDAYS.length && TRADING_WEEKDAYS.every((day, index) => currentDays[index] === day);
    const nextDays = !isDaily && currentDays.length >= 2 ? currentDays : [3, 5];
    return { ...fields, frequency: "weekly", weekdays: nextDays };
  }
  const monthDay = Number.isInteger(fields.month_day) && fields.month_day >= 1 && fields.month_day <= 31 ? fields.month_day : 1;
  return { ...fields, frequency: "monthly", month_day: monthDay };
}

export function formatScheduleSummary(fields: DcaScheduleFields): string {
  const preset = detectSchedulePreset(fields);
  if (preset === "monthly") return `按月 · 每月 ${fields.month_day} 日`;
  if (preset === "daily") return "按天 · 每个交易日（周一至周五）";
  const days = normalizeWeekdays(fields.weekdays);
  if (preset === "weekly_single") return `按周 · 每${WEEKDAY_LABELS[(days[0] ?? 3) - 1]}`;
  return `按周几 · 每${days.map((day) => WEEKDAY_LABELS[day - 1]).join("、")}`;
}
