import type { EChartsOption } from "echarts";
import { apiFetch } from "./api";
import type { PoolMode, PoolResults, PoolResultsSummary, PoolRow, PoolStrategy } from "./dca-pools";

const finite = (value: unknown): value is number => typeof value === "number" && Number.isFinite(value);
function percentile(values: number[], fraction: number) {
  if (!values.length) return null;
  const ordered = values.toSorted((a, b) => a - b);
  const position = (ordered.length - 1) * fraction;
  const low = Math.floor(position);
  return Number((ordered[low] + (ordered[Math.ceil(position)] - ordered[low]) * (position - low)).toFixed(4));
}

export function summarizePoolRows(rows: PoolRow[], mode: PoolMode): PoolResultsSummary {
  const history = mode === "history";
  const primary = history ? "return_pct" : "win_rate_pct";
  const risk = history ? "max_drawdown" : "drawdown_p90";
  const ranked = rows.flatMap(row => {
    const value = row[primary];
    return row.status === "succeeded" && finite(value) ? [{ row, value }] : [];
  }).sort((a, b) => b.value - a.value || a.row.symbol.localeCompare(b.row.symbol));
  const values = ranked.map(item => item.value);
  const count = values.length;
  const positive = history ? values.filter(value => value > 0).length : 0;
  const high = history ? 0 : values.filter(value => value >= 80).length;
  const identity = ({ symbol, name, currency }: PoolRow) => ({ symbol, name, currency });
  const extreme = ({ row, value }: (typeof ranked)[number]) => {
    const secondary = row[history ? "max_drawdown" : "median_return_pct"];
    return { ...identity(row), primary_value: value, secondary_value: finite(secondary) ? secondary : null };
  };
  const points = ranked.flatMap(({ row, value }) => {
    const x = row[risk];
    return finite(x) ? [{ ...identity(row), x: Math.abs(x), y: value }] : [];
  });
  const ratio = (part: number) => count ? Number((100 * part / count).toFixed(4)) : null;
  return {
    mode, valid_count: count, currency_count: new Set(rows.map(row => row.currency).filter(Boolean)).size,
    median_return_pct: history ? percentile(values, .5) : null,
    p25_return_pct: history ? percentile(values, .25) : null, p75_return_pct: history ? percentile(values, .75) : null,
    positive_return_count: positive, positive_return_ratio_pct: history ? ratio(positive) : null,
    median_max_drawdown_pct: history ? percentile(ranked.map(item => item.row.max_drawdown).filter(finite), .5) : null,
    median_win_rate_pct: history ? null : percentile(values, .5), high_win_count: high, high_win_ratio_pct: history ? null : ratio(high),
    median_recovery_days: history ? null : percentile(ranked.map(item => item.row.recovery_p50_days).filter(finite), .5),
    top_performers: ranked.slice(0, 5).map(extreme),
    bottom_performers: ranked.slice(Math.max(5, count - 5)).reverse().map(extreme),
    scatter_points: points.length <= 120 ? points : Array.from({ length: 120 }, (_, index) => points[Math.round(index * (points.length - 1) / 119)]),
  };
}

const percent = (value: number) => `${value.toFixed(2)}%`;
const escapeHtml = (text: string) => text.replace(/[&<>"]/g, character => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[character] ?? character);
/** 提示框回调可能是单项或数组，统一定位到数据下标。 */
function tooltipDataIndex(params: unknown) {
  const first = Array.isArray(params) ? params[0] : params;
  return typeof first === "object" && first !== null && "dataIndex" in first && typeof first.dataIndex === "number" ? first.dataIndex : -1;
}

/** 洞察带默认展示名称，代码只在悬停提示里出现；名称缺失或与代码相同时退回代码。 */
export function poolIdentityLabel(item: { symbol: string; name?: string | null }) {
  return item.name?.trim() || item.symbol;
}
export function poolIdentityTitle(item: { symbol: string; name?: string | null }) {
  const name = item.name?.trim();
  return name && name !== item.symbol ? `${name} · 代码 ${item.symbol}` : item.symbol;
}
/** 图表提示：第一行名称，第二行代码与数值；名称即代码时不重复。 */
function identityTooltip(item: { symbol: string; name?: string | null }, detail: string) {
  const label = poolIdentityLabel(item);
  const code = label === item.symbol ? "" : `代码 ${escapeHtml(item.symbol)} · `;
  return `${escapeHtml(label)}<br/>${code}${detail}`;
}

export function buildPoolRankingOption(summary: PoolResultsSummary, up: string, down: string): EChartsOption {
  const entries = [...summary.top_performers, ...summary.bottom_performers.toReversed()].filter(item => finite(item.primary_value));
  return {
    grid: { top: 8, right: 56, bottom: 26, left: 148 }, legend: { show: false },
    tooltip: { trigger: "item", formatter: (params: unknown) => {
      const item = entries[tooltipDataIndex(params)];
      return item ? identityTooltip(item, percent(item.primary_value)) : "";
    } },
    xAxis: { type: "value", axisLabel: { formatter: "{value}%", hideOverlap: true } },
    yAxis: { type: "category", data: entries.map(poolIdentityLabel), inverse: true, axisLabel: { width: 136, overflow: "truncate" } },
    series: [{ type: "bar", data: entries.map(item => ({ name: item.symbol, value: item.primary_value,
      itemStyle: { color: item.primary_value < 0 ? down : up } })),
      label: { show: true, position: "right", formatter: (params: { value: unknown }) => percent(Number(params.value)) } }],
    // 窄容器收窄名称列，避免绘图区被名称挤掉。
    media: [{ query: { maxWidth: 520 }, option: { grid: { left: 100, right: 48 }, yAxis: { axisLabel: { width: 88 } } } }],
  };
}

export function buildPoolScatterOption(summary: PoolResultsSummary, highlight?: string): EChartsOption {
  const points = summary.scatter_points.filter(point => finite(point.x) && finite(point.y));
  const x = percentile(points.map(point => point.x), .5);
  const y = summary.median_return_pct ?? summary.median_win_rate_pct ?? percentile(points.map(point => point.y), .5);
  const yName = summary.mode === "history" ? "收益率" : "到期胜率";
  return {
    grid: { top: 16, right: 20, bottom: 50, left: 60 }, legend: { show: false },
    tooltip: { trigger: "item", formatter: (params: unknown) => {
      const point = points[tooltipDataIndex(params)];
      return point ? identityTooltip(point, `净值回撤 ${percent(point.x)} · ${yName} ${percent(point.y)}`) : "";
    } },
    xAxis: { type: "value", name: "净值回撤 (%)", nameLocation: "middle", nameGap: 28 },
    yAxis: { type: "value", axisLabel: { formatter: "{value}%" } },
    series: [{ type: "scatter", name: `${yName} (%)`,
      data: points.map(point => ({ name: point.symbol, value: [point.x, point.y] })),
      markLine: x == null || y == null ? undefined : { silent: true, symbol: "none", label: { show: false },
        lineStyle: { type: "dashed" }, data: [{ xAxis: x }, { yAxis: y }] },
      markArea: x == null || y == null ? undefined : { silent: true, itemStyle: { color: highlight, opacity: .16 },
        data: [[{ name: "高收益/低回撤", xAxis: 0, yAxis: y }, { xAxis: x, yAxis: "max" }]] } }],
  };
}

export async function fetchAllPoolRows({ jobId, strategy, months, query, currency, status, sort, descending, signal, onProgress }: {
  jobId: string; strategy: PoolStrategy; months: number; query: string; currency: string; status: string;
  sort: string; descending: boolean; signal?: AbortSignal; onProgress?: (loaded: number, total: number) => void;
}): Promise<PoolRow[]> {
  const controller = new AbortController();
  const abort = () => controller.abort(signal?.reason);
  signal?.throwIfAborted();
  signal?.addEventListener("abort", abort, { once: true });
  const pageSize = 100;
  const read = (page: number) => {
    const params = new URLSearchParams({ strategy, months: String(months), page: String(page), page_size: String(pageSize),
      query, currency, status, sort, descending: String(descending) });
    return apiFetch<PoolResults>(`/api/dca-pools/jobs/${encodeURIComponent(jobId)}/results?${params}`,
      { signal: controller.signal, retries: 0, timeoutMs: 60000 });
  };
  try {
    const first = await read(1);
    controller.signal.throwIfAborted();
    const rows = [...first.items];
    const total = first.total;
    onProgress?.(rows.length, total);
    const pages = Math.ceil(total / pageSize);
    for (let page = 2; page <= pages; page += 2) {
      controller.signal.throwIfAborted();
      const batch = await Promise.all(page === pages ? [read(page)] : [read(page), read(page + 1)]);
      controller.signal.throwIfAborted();
      for (const result of batch) {
        if (result.total !== total) throw new Error("导出期间结果总数已变化，请重试。");
        rows.push(...result.items);
        onProgress?.(rows.length, total);
      }
    }
    controller.signal.throwIfAborted();
    if (rows.length !== total || new Set(rows.map(row => row.symbol)).size !== total) throw new Error("导出期间结果已变化，请重试。");
    return rows;
  } finally {
    controller.abort();
    signal?.removeEventListener("abort", abort);
  }
}
