import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync, readdirSync } from "node:fs";
import { resolve } from "node:path";
import { runInNewContext } from "node:vm";
// @ts-expect-error Node 原生类型擦除需要显式扩展名。
import { DEFAULT_THEME, STUDIO_THEMES, THEME_BOOTSTRAP_SCRIPT, THEME_STORAGE_KEY, getAntdTheme, resolveChartTheme, resolveThemeId, resolveThemeValue, seriesThemeColor } from "../../src/lib/theme.ts";
// @ts-expect-error Node 原生类型擦除需要显式扩展名。
import { buildEchartsThemeOption, preserveChartInteraction } from "../../src/lib/chart-theme.ts";
// @ts-expect-error Node 原生类型擦除需要显式扩展名。
import { buildChartStyles } from "../../src/lib/kline-chart-styles.ts";
// @ts-expect-error Node 原生类型擦除需要显式扩展名。
import { getThemeSnapshot, setStudioTheme, subscribeTheme } from "../../src/lib/theme-store.ts";

const cool = STUDIO_THEMES["cool-blue"];
const warm = STUDIO_THEMES["classic-warm"];

test("两套主题提供相同语义，默认蓝灰并完整保留暖白页面与 K 线配色", () => {
  assert.equal(DEFAULT_THEME, "cool-blue");
  assert.deepEqual(Object.keys(cool.tokens).sort(), Object.keys(warm.tokens).sort());
  assert.equal(cool.tokens.brand, "#2962ff");
  assert.equal(warm.tokens["bg-canvas"], "#f6f1e7");
  assert.equal(warm.tokens["chart-canvas"], "#fefcf4");
  assert.equal(warm.tokens["chart-up"], "#d14a61");
  assert.equal(warm.tokens["chart-down"], "#0d8a7a");
  for (const value of [undefined, null, "invalid", {}, "constructor"]) assert.equal(resolveThemeId(value), DEFAULT_THEME);
});

test("主题引导在应用脚本前恢复偏好，无效值及存储异常回落默认", () => {
  for (const stored of ["classic-warm", "cool-blue", null, "invalid", "throws"]) {
    const document = { documentElement: { dataset: {} as Record<string, string> } };
    runInNewContext(THEME_BOOTSTRAP_SCRIPT, { document, localStorage: { getItem: (key: string) => {
      assert.equal(key, THEME_STORAGE_KEY);
      if (stored === "throws") throw new Error("blocked");
      return stored;
    } } });
    assert.equal(document.documentElement.dataset.theme, stored === "classic-warm" ? "classic-warm" : DEFAULT_THEME);
  }
});

test("切换在存储失败时仍生效，跨标签同步只处理主题键并能解除订阅", () => {
  const originalWindow = Object.getOwnPropertyDescriptor(globalThis, "window");
  const originalDocument = Object.getOwnPropertyDescriptor(globalThis, "document");
  const fakeWindow = Object.assign(new EventTarget(), { localStorage: { setItem: () => { throw new Error("blocked"); } } });
  Object.defineProperty(globalThis, "window", { configurable: true, value: fakeWindow });
  Object.defineProperty(globalThis, "document", { configurable: true, value: { documentElement: { dataset: { theme: DEFAULT_THEME } } } });
  try {
    let updates = 0;
    const unsubscribe = subscribeTheme(() => { updates += 1; });
    setStudioTheme("classic-warm");
    assert.equal(getThemeSnapshot(), "classic-warm");
    assert.equal(updates, 1);
    fakeWindow.dispatchEvent(Object.assign(new Event("storage"), { key: "unrelated", newValue: "cool-blue" }));
    assert.equal(getThemeSnapshot(), "classic-warm");
    fakeWindow.dispatchEvent(Object.assign(new Event("storage"), { key: THEME_STORAGE_KEY, newValue: "invalid" }));
    assert.equal(getThemeSnapshot(), DEFAULT_THEME);
    assert.equal(updates, 2);
    unsubscribe();
    setStudioTheme("classic-warm");
    assert.equal(updates, 2);
  } finally {
    if (originalWindow) Object.defineProperty(globalThis, "window", originalWindow); else Reflect.deleteProperty(globalThis, "window");
    if (originalDocument) Object.defineProperty(globalThis, "document", originalDocument); else Reflect.deleteProperty(globalThis, "document");
  }
});

test("Antd 与原生图表使用同一配色，Canvas 不接收未解析变量", () => {
  for (const theme of [cool, warm]) {
    assert.equal(getAntdTheme(theme).token?.colorPrimary, theme.tokens.brand);
    const styles = buildChartStyles("candlestick", theme);
    assert.equal(styles.candle?.bar?.upColor, theme.tokens["chart-up"]);
    assert.equal(styles.candle?.priceMark?.last?.upColor, theme.tokens["chart-last-up"]);
    assert.equal(JSON.stringify(styles).includes("var(--"), false);
  }
});

test("曲线颜色按稳定标识分配，筛选和主题切换不影响分类身份", () => {
  const currencies = ["USD", "HKD", "CNY"];
  const before = new Map(currencies.map(key => [key, seriesThemeColor(key)]));
  assert.equal(new Set(before.values()).size, currencies.length);
  for (const key of [...currencies].reverse().slice(1)) assert.equal(seriesThemeColor(key), before.get(key));
  for (const color of before.values()) {
    assert.ok(!resolveThemeValue(color, cool).includes("var("));
    assert.ok(!resolveThemeValue(color, warm).includes("var("));
  }
});

test("图表主题解析保留数据引用，处理回调、渐变与 markArea 内样式且不改动输入", () => {
  let pointReads = 0;
  const data = new Proxy(Array.from({ length: 1000 }, (_, index) => [index, index / 10]), {
    get(target, key, receiver) { if (typeof key === "string" && /^\d+$/.test(key)) pointReads += 1; return Reflect.get(target, key, receiver); },
  });
  const source = { series: [{ data, lineStyle: { color: "var(--series-blue)" } }],
    areaStyle: { color: { colorStops: [{ offset: 0, color: "rgba(var(--up-rgb), .2)" }] } },
    tooltip: { formatter: () => '<span style="color:var(--up)">盈利</span>' },
    markArea: { data: [[{ xAxis: 1, itemStyle: { color: "var(--down-soft)" } }, { xAxis: 3 }]] },
  };
  const result = resolveChartTheme(source, cool);
  assert.strictEqual(result.series[0].data, data);
  assert.equal(pointReads, 0, "改色不读取价格点");
  assert.equal(source.series[0].lineStyle.color, "var(--series-blue)");
  assert.equal(result.series[0].lineStyle.color, cool.tokens["series-blue"]);
  assert.ok(result.tooltip.formatter().includes(cool.tokens.up));
  assert.equal(result.markArea.data[0][0].itemStyle?.color, cool.tokens["down-soft"]);
  assert.equal(JSON.stringify(result).includes("var(--"), false);
});

test("ECharts 改色保留缩放范围和图例选择，同时更新滑块颜色", () => {
  const next = buildEchartsThemeOption({
    xAxis: { type: "category", axisLabel: { hideOverlap: true } }, yAxis: { type: "value" },
    dataZoom: [{ type: "inside", start: 0, end: 100 }, { type: "slider", handleStyle: { color: "var(--brand)" } }],
    legend: { data: ["策略", "基准"] }, series: [{ name: "策略", data: [1, 2, 3] }],
  }, cool);
  const changed = preserveChartInteraction(next, { dataZoom: [{ start: 25, end: 70 }, { start: 25, end: 70, handleStyle: { color: "old" } }], legend: [{ selected: { 策略: true, 基准: false } }] });
  assert.equal(changed.dataZoom[0].start, 25);
  assert.equal(changed.dataZoom[1].end, 70);
  assert.equal(changed.dataZoom[1].handleStyle.color, cool.tokens.brand);
  assert.equal(changed.legend[0].selected.基准, false);
  assert.equal(changed.xAxis.axisLabel.color, cool.tokens["chart-text"]);
  assert.equal(changed.xAxis.axisLabel.hideOverlap, true);
});

function contrast(foreground: string, background: string): number {
  const luminance = (hex: string) => [1, 3, 5].map(offset => parseInt(hex.slice(offset, offset + 2), 16) / 255)
    .map(value => value <= .04045 ? value / 12.92 : ((value + .055) / 1.055) ** 2.4)
    .reduce((sum, value, index) => sum + value * [.2126, .7152, .0722][index], 0);
  const [light, dark] = [luminance(foreground), luminance(background)].sort((a, b) => b - a);
  return (light + .05) / (dark + .05);
}

test("新主题正文、金融标签、按钮和最新价白字满足可读性对比度", () => {
  const ant = getAntdTheme(cool).token!;
  assert.ok(contrast(cool.tokens.warning, ant.colorWarningBg!) >= 4.5, "Antd 警告底色保持浅色和文字对比度");
  assert.equal(ant.colorSuccessBg, cool.tokens["success-soft"]);
  for (const role of ["ink-1", "ink-2", "ink-3", "ink-4", "up", "down"]) {
    for (const background of ["bg-surface", "bg-soft"]) assert.ok(contrast(cool.tokens[role], cool.tokens[background]) >= 4.5, `${role} on ${background}`);
  }
  for (const role of ["up", "down", "success", "warning", "danger", "info"]) assert.ok(contrast(cool.tokens[role], cool.tokens[`${role}-soft`]) >= 4.5, role);
  for (const background of ["brand", "chart-last-up", "chart-last-down", "chart-last-flat"]) assert.ok(contrast(cool.tokens["ink-inverse"], cool.tokens[background]) >= 4.5, background);
});

test("全站 CSS 不残留固定色值、未定义颜色变量或自循环渐变", () => {
  const styles = resolve(__dirname, "../../src/styles");
  const files = readdirSync(styles).filter(name => name.endsWith(".css"));
  const texts = files.map(name => ({ name, text: readFileSync(resolve(styles, name), "utf8").replace(/\/\*[\s\S]*?\*\//g, "") }));
  const defined = new Set([...Object.keys(cool.tokens).map(key => `--${key}`), "--font-geist-sans", "--font-geist-mono"]);
  for (const { text } of texts) for (const match of text.matchAll(/(--[\w-]+)\s*:/g)) defined.add(match[1]);
  for (const { name, text } of texts) {
    assert.doesNotMatch(text, /\ufeff/, `${name}: CSS import 内不保留 BOM 选择器前缀`);
    assert.doesNotMatch(text, /#[0-9a-fA-F]{3,8}\b|rgba?\(\s*\d/, name);
    assert.doesNotMatch(text, /(--[\w-]+):\s*var\(\1\)/, name);
    for (const rule of text.matchAll(/([^{}]+)\{([^{}]+)\}/g)) {
      if (/\.(?:value-(?:up|down|positive|negative)|positive-value|negative-value|tone-(?:up|down)|is-(?:up|down|positive|negative))\b/.test(rule[1])) {
        assert.doesNotMatch(rule[2], /var\(--(?:success|danger)(?:-soft)?\)/, `${name}: 金融方向与任务状态分离`);
      }
    }
    for (const match of text.matchAll(/var\((--[\w-]+)/g)) assert.ok(defined.has(match[1]), `${name}: ${match[1]}`);
  }
});
