/**
 * 回测验证窗口预设与工具函数。
 *
 * 回测页升级"验证窗口"控件后，需要把"最近 1 / 3 / 5 / 10 年"等预设写成可复用
 * 的纯函数，方便单标的与批量表单共享同一份时间口径。
 *
 * 约定：
 * - 锚点统一使用 `dayjs()`，与现有 AntD `DatePicker` / `dayjs` 配套；
 * - 日期字符串统一 `YYYY-MM-DD`，后端 `pd.Timestamp` 可以直接解析；
 * - "custom" 预设表示用户手动填写，`resolvePresetRange` 返回 `undefined`。
 */

import dayjs, { type Dayjs } from "dayjs";

export type BacktestRangePresetKey =
  | "custom"
  | "last_6m"
  | "last_1y"
  | "last_3y"
  | "last_5y"
  | "last_10y";

export type BacktestRangePreset = {
  key: BacktestRangePresetKey;
  label: string;
  description: string;
  resolve: (anchor: Dayjs) => { start?: string; end: string };
};

export const BACKTEST_RANGE_PRESETS: BacktestRangePreset[] = [
  {
    key: "custom",
    label: "自定义",
    description: "手动选择起止日期",
    resolve: () => ({ start: undefined, end: "" }),
  },
  {
    key: "last_6m",
    label: "最近半年",
    description: "结束 = 今天，开始 = 半年前",
    resolve: (anchor) => ({
      start: anchor.subtract(6, "month").format("YYYY-MM-DD"),
      end: anchor.format("YYYY-MM-DD"),
    }),
  },
  {
    key: "last_1y",
    label: "最近一年",
    description: "结束 = 今天，开始 = 一年前",
    resolve: (anchor) => ({
      start: anchor.subtract(1, "year").format("YYYY-MM-DD"),
      end: anchor.format("YYYY-MM-DD"),
    }),
  },
  {
    key: "last_3y",
    label: "最近三年",
    description: "结束 = 今天，开始 = 三年前",
    resolve: (anchor) => ({
      start: anchor.subtract(3, "year").format("YYYY-MM-DD"),
      end: anchor.format("YYYY-MM-DD"),
    }),
  },
  {
    key: "last_5y",
    label: "最近五年",
    description: "结束 = 今天，开始 = 五年前",
    resolve: (anchor) => ({
      start: anchor.subtract(5, "year").format("YYYY-MM-DD"),
      end: anchor.format("YYYY-MM-DD"),
    }),
  },
  {
    key: "last_10y",
    label: "最近十年",
    description: "结束 = 今天，开始 = 十年前",
    resolve: (anchor) => ({
      start: anchor.subtract(10, "year").format("YYYY-MM-DD"),
      end: anchor.format("YYYY-MM-DD"),
    }),
  },
];

// 给 antd Select 用的 {label,value} 形状，模块级预计算避免每 render
// 重新 .map() 出新数组。
export const BACKTEST_RANGE_PRESET_OPTIONS: Array<{ label: string; value: BacktestRangePresetKey }> = BACKTEST_RANGE_PRESETS.map(
  (preset) => ({ label: preset.label, value: preset.key }),
);

export function getBacktestRangePreset(
  key: BacktestRangePresetKey | string | null | undefined,
): BacktestRangePreset {
  const preset = BACKTEST_RANGE_PRESETS.find((item) => item.key === key);
  return preset ?? BACKTEST_RANGE_PRESETS[0];
}

/**
 * 计算预设对应的起止日期字符串。
 *
 * 锚点默认是当前本地时间；调用方可显式传入，方便 smoke 测试冻结时间。
 */
export function resolvePresetRange(
  key: BacktestRangePresetKey | string | null | undefined,
  anchor: Dayjs = dayjs(),
): { start?: string; end: string } {
  return getBacktestRangePreset(key).resolve(anchor);
}

/**
 * 把表单里 dayjs 对象转成 ``YYYY-MM-DD``，与后端 ``pd.Timestamp`` 解析口径一致。
 *
 * - ``undefined`` / 空字符串 / 非 dayjs 直接返回 ``undefined``，让上游走"默认到
 *   库内最新 K 线"的默认行为；
 * - 非法对象走 ``dayjs(...)`` 兜底解析，解析失败仍返回 ``undefined``。
 */
export function formatBacktestDate(value: unknown): string | undefined {
  if (value === null || value === undefined || value === "") {
    return undefined;
  }
  if (dayjs.isDayjs(value)) {
    return value.isValid() ? value.format("YYYY-MM-DD") : undefined;
  }
  const parsed = dayjs(value as dayjs.ConfigType);
  return parsed.isValid() ? parsed.format("YYYY-MM-DD") : undefined;
}

/**
 * 把 ``YYYY-MM-DD`` / ``YYYY-MM-DD HH:MM:SS`` 字符串还原成 dayjs 对象；
 * 解析失败返回 ``undefined``，方便表单用 ``null`` 表示空值。
 */
export function parseBacktestDate(value: string | null | undefined): Dayjs | undefined {
  if (!value) return undefined;
  const parsed = dayjs(value);
  return parsed.isValid() ? parsed : undefined;
}
