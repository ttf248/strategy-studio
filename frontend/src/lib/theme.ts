import type { ThemeConfig } from "antd";

export type ThemeId = "cool-blue" | "classic-warm";
export const DEFAULT_THEME: ThemeId = "cool-blue";
export const THEME_STORAGE_KEY = "strategy-studio.theme.v1";

const coolColors = {
  "bg-canvas": "#f4f6f9", "bg-sunken": "#edf1f6", "bg-soft": "#f7f9fc", "bg-surface": "#ffffff", "bg-surface-2": "#edf3ff",
  line: "#dce2eb", "line-soft": "#e9edf3", "line-strong": "#8593a8",
  "ink-1": "#1f2329", "ink-2": "#414854", "ink-3": "#626c7a", "ink-4": "#687180", "ink-inverse": "#ffffff",
  brand: "#2962ff", "brand-soft": "#edf3ff", "brand-ink": "#1746c2",
  accent: "#946200", "accent-soft": "#fff5df", "accent-ink": "#795000",
  success: "#00796b", "success-soft": "#e5f5f1", warning: "#946200", "warning-soft": "#fff5df",
  danger: "#c62828", "danger-soft": "#fdecec", info: "#2456d3", "info-soft": "#edf3ff", "neutral-soft": "#edf1f6",
  up: "#c62828", "up-soft": "#fdecec", down: "#00796b", "down-soft": "#e5f5f1",
  "chart-canvas": "#ffffff", "chart-toolbar": "#f8fafb", "chart-grid": "#f0f3f5", "chart-axis": "#e0e3eb", "chart-text": "#5d606b", "chart-cross": "#9598a1",
  "chart-up": "#ef5350", "chart-down": "#26a69a", "chart-last-up": "#d32f2f", "chart-last-down": "#008577", "chart-last-flat": "#626c7a",
  "series-blue": "#2962ff", "series-amber": "#946200", "series-purple": "#8556b2", "series-teal": "#0b7d75", "series-slate": "#626f83", "series-pink": "#b14269",
  "shadow-color": "#0f172a", "log-bg": "#17202d", "log-text": "#d4dce8", "log-muted": "#a4afbf", "log-error": "#ffaaa2", "log-warning": "#ffd090", "log-success": "#8de0bf",
  "tooltip-bg": "#303642", "tooltip-text": "#ffffff", "provider-yahoo": "#6001d2", "provider-yahoo-dark": "#4d00a8",
};

type ColorRole = keyof typeof coolColors;
const warmColors: Record<ColorRole, string> = {
  "bg-canvas": "#f6f1e7", "bg-sunken": "#efe7db", "bg-soft": "#f8f4ec", "bg-surface": "#fdfaf1", "bg-surface-2": "#fff7e8",
  line: "#e4ddd1", "line-soft": "#efe8dc", "line-strong": "#cdbfae",
  "ink-1": "#17221c", "ink-2": "#2f3c33", "ink-3": "#5e675e", "ink-4": "#90978e", "ink-inverse": "#ffffff",
  brand: "#2f6b57", "brand-soft": "#d8e8df", "brand-ink": "#234f41",
  accent: "#a7743d", "accent-soft": "#f4e7d6", "accent-ink": "#7d4f1f",
  success: "#2f6b57", "success-soft": "#d8e8df", warning: "#a7743d", "warning-soft": "#f7e7d0",
  danger: "#c2382f", "danger-soft": "#f8dad6", info: "#4d7d6b", "info-soft": "#dde9e2", "neutral-soft": "#f0ebe2",
  up: "#c2382f", "up-soft": "#fde7e4", down: "#2f6b57", "down-soft": "#d8e8df",
  "chart-canvas": "#fefcf4", "chart-toolbar": "#f4ecdd", "chart-grid": "#e8e1d2", "chart-axis": "#cdbfae", "chart-text": "#64748b", "chart-cross": "#90978e",
  "chart-up": "#d14a61", "chart-down": "#0d8a7a", "chart-last-up": "#2547d0", "chart-last-down": "#2547d0", "chart-last-flat": "#2547d0",
  "series-blue": "#406e9c", "series-amber": "#a7743d", "series-purple": "#765ca8", "series-teal": "#4b7e7c", "series-slate": "#88958b", "series-pink": "#bb4360",
  "shadow-color": "#2f3226", "log-bg": "#1f2a23", "log-text": "#cbd9cd", "log-muted": "#9aa99d", "log-error": "#ff8b80", "log-warning": "#ffcb87", "log-success": "#88dfb4",
  "tooltip-bg": "#30382e", "tooltip-text": "#ffffff", "provider-yahoo": "#6001d2", "provider-yahoo-dark": "#4d00a8",
};

export type StudioTheme = { id: ThemeId; label: string; tokens: Readonly<Record<string, string>>; series: readonly string[] };

function createTheme(id: ThemeId, label: string, colors: Record<ColorRole, string>): StudioTheme {
  const tokens: Record<string, string> = { ...colors };
  for (const [key, value] of Object.entries(colors)) {
    tokens[`${key}-rgb`] = [1, 3, 5].map(offset => parseInt(value.slice(offset, offset + 2), 16)).join(", ");
  }
  const alpha = (role: string, opacity: number) => `rgba(${tokens[`${role}-rgb`]}, ${opacity})`;
  Object.assign(tokens, {
    "bg-overlay": alpha("shadow-color", .48), "surface-rgb": tokens["bg-surface-rgb"], "shadow-rgb": tokens["shadow-color-rgb"],
    "line-emphasis": alpha("brand", .32), "brand-tint": alpha("brand", .05), "brand-tint-2": alpha("brand", .1), "brand-tint-3": alpha("brand", .18),
    "brand-border-soft": alpha("brand", .16), "brand-border": alpha("brand", .22), "brand-shadow": alpha("brand", .22),
    "success-tint-alpha": alpha("success", .06), "success-border": alpha("success", .25), "danger-border": alpha("danger", .22),
    "shadow-1": `0 6px 20px ${alpha("shadow-color", .06)}, 0 1px 0 ${alpha("shadow-color", .04)}`,
    "shadow-2": `0 12px 32px ${alpha("shadow-color", .08)}, 0 2px 8px ${alpha("shadow-color", .04)}`,
    "shadow-3": `0 20px 48px ${alpha("shadow-color", .12)}, 0 6px 16px ${alpha("shadow-color", .06)}`,
    "grad-topbar": `linear-gradient(180deg, ${alpha("bg-surface", .96)}, ${colors["bg-soft"]})`,
    "grad-brand-mark": `linear-gradient(135deg, ${colors["brand-ink"]}, ${colors.brand})`,
    "grad-brand-avatar": `linear-gradient(135deg, ${colors.brand}, ${colors["brand-ink"]})`,
  });
  for (const direction of ["up", "down"]) {
    for (const [level, opacity] of [["strong", .42], ["mid", .2], ["soft", .06]] as const) tokens[`chart-fill-${direction}-${level}`] = alpha(direction, opacity);
  }
  return { id, label, tokens, series: ["series-blue", "series-amber", "series-purple", "series-teal", "series-slate", "series-pink"].map(key => tokens[key]) };
}

export const STUDIO_THEMES: Record<ThemeId, StudioTheme> = {
  "cool-blue": createTheme("cool-blue", "清爽蓝灰", coolColors),
  "classic-warm": createTheme("classic-warm", "经典暖白", warmColors),
};

export function resolveThemeId(value: unknown): ThemeId {
  return value === "classic-warm" ? value : DEFAULT_THEME;
}

/** CSS/SVG 直接消费变量；Canvas/ECharts 将同一语义变量解析为实际颜色。 */
export function resolveThemeValue(value: string, theme: StudioTheme): string {
  let result = value;
  for (let iteration = 0; iteration < 8 && result.includes("var(--"); iteration += 1) {
    result = result.replace(/var\(--([\w-]+)\)/g, (expression, role: string) => theme.tokens[role] ?? expression);
  }
  return result;
}

/** 不遍历行情点和日期数组；只解析图表配置、样式回调和提示框中的主题变量。 */
export function resolveChartTheme<T>(value: T, theme: StudioTheme): T {
  const styleData = new Set(["markArea", "markLine", "markPoint", "legend"]);
  const visit = (node: unknown, parent: string): unknown => {
    if (typeof node === "string") return resolveThemeValue(node, theme);
    if (typeof node === "function") {
      const callback = node as (...args: unknown[]) => unknown;
      return function(this: unknown, ...args: unknown[]) { return visit(callback.apply(this, args), parent); };
    }
    if (Array.isArray(node)) return node.map(item => visit(item, parent));
    if (!node || typeof node !== "object") return node;
    const result = Object.create(Object.getPrototypeOf(node)) as Record<string, unknown>;
    for (const [key, child] of Object.entries(node)) {
      result[key] = key === "points" || (key === "data" && !styleData.has(parent)) ? child : visit(child, key);
    }
    return result;
  };
  return visit(value, "") as T;
}

const SERIES_ROLES = ["series-blue", "series-amber", "series-purple", "series-teal", "series-slate", "series-pink"];
export function seriesThemeColor(key: string): string {
  const currencies: Record<string, string> = { USD: "series-blue", HKD: "series-amber", CNY: "series-purple", EUR: "series-teal", JPY: "series-slate" };
  if (Object.hasOwn(currencies, key)) return `var(--${currencies[key]})`;
  let hash = 0;
  for (const char of key) hash = (hash * 31 + char.charCodeAt(0)) >>> 0;
  return `var(--${SERIES_ROLES[hash % SERIES_ROLES.length]})`;
}

export function getAntdTheme(theme: StudioTheme): ThemeConfig {
  const c = theme.tokens;
  return {
    cssVar: { key: "css-var-studio" },
    token: {
      colorPrimary: c.brand, colorInfo: c.info, colorSuccess: c.success, colorWarning: c.warning, colorError: c.danger,
      // 深色文字角色直接交给默认算法会生成偏灰的状态背景，浅色区域显式使用同一语义色板。
      colorPrimaryBg: c["brand-soft"], colorPrimaryBgHover: c["brand-tint-2"], colorPrimaryBorder: c["brand-border"],
      colorInfoBg: c["info-soft"], colorInfoBgHover: c["info-soft"], colorInfoBorder: `rgba(${c["info-rgb"]}, .25)`,
      colorSuccessBg: c["success-soft"], colorSuccessBgHover: c["success-soft"], colorSuccessBorder: c["success-border"],
      colorWarningBg: c["warning-soft"], colorWarningBgHover: c["warning-soft"], colorWarningBorder: `rgba(${c["warning-rgb"]}, .25)`,
      colorErrorBg: c["danger-soft"], colorErrorBgHover: c["danger-soft"], colorErrorBorder: c["danger-border"],
      colorText: c["ink-1"], colorTextSecondary: c["ink-3"], colorTextTertiary: c["ink-4"], colorTextQuaternary: c["ink-4"],
      colorBorder: c.line, colorBorderSecondary: c["line-soft"], colorBgLayout: c["bg-canvas"],
      colorBgContainer: c["bg-surface"], colorBgElevated: c["bg-surface"], colorBgMask: c["bg-overlay"],
      colorFillAlter: c["bg-soft"], colorFillSecondary: c["bg-sunken"],
      borderRadius: 8, borderRadiusLG: 14,
      fontFamily: "var(--font-geist-sans), 'PingFang SC', 'Microsoft YaHei', system-ui, sans-serif",
      boxShadow: c["shadow-1"], boxShadowSecondary: c["shadow-2"], wireframe: false,
    },
    components: {
      Button: { controlHeight: 32, controlHeightLG: 40, borderRadius: 10, borderRadiusLG: 12, fontWeight: 500, primaryShadow: "0 8px 18px var(--brand-shadow)" },
      Card: { borderRadiusLG: 14, headerFontSize: 15, headerBg: "transparent", headerHeight: 52, paddingLG: 20 },
      Form: { itemMarginBottom: 14, labelFontSize: 13 },
      Input: { controlHeight: 32, borderRadius: 6 }, InputNumber: { controlHeight: 32, borderRadius: 6 },
      Select: { controlHeight: 32, borderRadius: 6 }, DatePicker: { controlHeight: 32, borderRadius: 6 },
      Table: { cellPaddingBlock: 12, cellPaddingInline: 14, headerBg: "var(--bg-soft)", headerSplitColor: "transparent", borderColor: "var(--line-soft)" },
      Tabs: { titleFontSize: 14 }, Modal: { borderRadiusLG: 14 }, Drawer: { paddingLG: 20 },
      Tag: { defaultBg: "var(--bg-soft)", defaultColor: "var(--ink-2)" }, Progress: { defaultColor: "var(--brand)" },
    },
  };
}

export const THEME_BOOTSTRAP_SCRIPT = `(()=>{let theme='${DEFAULT_THEME}';try{if(localStorage.getItem('${THEME_STORAGE_KEY}')==='classic-warm')theme='classic-warm'}catch{}document.documentElement.dataset.theme=theme})()`;
