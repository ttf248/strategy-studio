"use client";

// 顶栏全局搜索：聚焦弹候选列表 / 输入时实时分组过滤 / 键盘上下回车 / 点选或回车跳转。
// 数据源由 console-shell 通过 props 注入：dashboard 快照 + 模板列表。
// 模板列表可能为空（首次聚焦尚未加载），组件内自带一次懒加载，命中后写回 onTemplatesLoaded。
//
// 视觉统一：候选面板壳、分组列表、kbd footer、滚动行为全部交给 SearchPopover，
// 本组件只负责数据准备与行内容渲染。

import {
  ArrowRightOutlined,
  CalendarOutlined,
  FileTextOutlined,
  FundOutlined,
  GlobalOutlined,
  LoadingOutlined,
  PlayCircleOutlined,
  SearchOutlined,
  ThunderboltOutlined,
} from "@ant-design/icons";
import { Input, type InputRef } from "antd";
import { useRuntimeCapabilities } from "@/components/runtime-capabilities-context";
import { useRouter } from "next/navigation";
import React, {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
  type ReactNode,
} from "react";
import { apiFetchSafe } from "@/lib/api";
import type { DashboardSnapshot } from "@/lib/api-types/platform";
import type { MacroDataSeries, MarketDataInstrument, SymbolLookupResult } from "@/lib/api-types/market-data";
import type { StrategyTemplate } from "@/lib/api-types/research";
import {
  buildSearchIndex,
  CATEGORY_LABEL,
  groupByCategory,
  type SearchCategory,
  type SearchEntry,
} from "@/lib/search-index";
import { SearchPopover, type SearchPopoverGroup } from "@/components/search-popover";
import {
  enrichInstrumentAliases,
  fuzzyHighlightRanges,
  fuzzyMatchScore,
  shouldTriggerRemoteLookup,
} from "@/lib/fuzzy-search";

const REMOTE_LOOKUP_DEBOUNCE_MS = 250;
const MAX_RESULTS = 12;

// 顶栏搜索 kbd 提示文案：根据 macOS / 其他平台切换 ⌘K / Ctrl K。
// 初始渲染用中性 label（与 SSR 一致），mount 后再 swap 到平台专用文案，
// 避免 server (navigator=undefined) 与 client (navigator.platform 可读)
// 在 hydration 时输出不同字符。
const FALLBACK_SHORTCUT_LABEL = "Ctrl K";
// placeholder 文案保持简短，详细示例放 aria-label / footer；
// 实际快捷键徽标已渲染在输入框右侧，placeholder 不需要再重复。


type GlobalSearchBoxProps = {
  snapshot: DashboardSnapshot | null;
  templates: StrategyTemplate[];
  onTemplatesLoaded?: (templates: StrategyTemplate[]) => void;
};

const CATEGORY_ICON: Record<SearchCategory, ReactNode> = {
  research_entry: <SearchOutlined />,
  instrument: <FundOutlined />,
  macro_series: <GlobalOutlined />,
  report: <FileTextOutlined />,
  template: <ThunderboltOutlined />,
  job: <PlayCircleOutlined />,
};

// 给下拉条目做多词与模糊命中高亮提示。
function highlight(text: string, query: string): ReactNode {
  const ranges = fuzzyHighlightRanges(text, query);
  if (ranges.length === 0) return text;
  const parts: ReactNode[] = [];
  let cursor = 0;
  for (const [start, end] of ranges) {
    if (start > cursor) parts.push(text.slice(cursor, start));
    parts.push(<mark key={`${start}:${end}`} className="search-popover-hit">{text.slice(start, end)}</mark>);
    cursor = end;
  }
  if (cursor < text.length) parts.push(text.slice(cursor));
  return <>{parts}</>;
}

export function GlobalSearchBox({ snapshot, templates, onTemplatesLoaded }: GlobalSearchBoxProps) {
  const router = useRouter();
  const { enabledModules, isModuleEnabled } = useRuntimeCapabilities();
  const marketEnabled = isModuleEnabled("market_data");
  const macrosEnabled = isModuleEnabled("macro_data");
  const reportsEnabled = isModuleEnabled("reports");
  const templatesEnabled = isModuleEnabled("strategies");
  const searchEnabled = marketEnabled || macrosEnabled || reportsEnabled || templatesEnabled || isModuleEnabled("backtests");
  const searchScopes = [marketEnabled && "标的", macrosEnabled && "宏观", reportsEnabled && "报告", templatesEnabled && "模板"].filter(Boolean);
  const placeholder = searchScopes.length > 0 ? `搜索${searchScopes.join(" / ")}` : "搜索任务";
  const [noMatch, setNoMatch] = useState(false);
  const containerRef = useRef<HTMLDivElement | null>(null);
  const inputRef = useRef<InputRef | null>(null);
  const debounceRef = useRef<number | null>(null);
  const requestIdRef = useRef(0);
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState(false);
  const [activeIndex, setActiveIndex] = useState(0);
  const [templatesLoading, setTemplatesLoading] = useState(false);
  const [templateError, setTemplateError] = useState<string | null>(null);
  const [localTemplates, setLocalTemplates] = useState<StrategyTemplate[]>(templates);
  const [macroLoading, setMacroLoading] = useState(false);
  const [macroError, setMacroError] = useState<string | null>(null);
  const [macroSeries, setMacroSeries] = useState<MacroDataSeries[]>([]);
  const [remoteLookupLoading, setRemoteLookupLoading] = useState(false);
  const [remoteLookupError, setRemoteLookupError] = useState<string | null>(null);
  const [localInstrumentEntries, setLocalInstrumentEntries] = useState<SearchEntry[]>([]);
  const [remoteInstrumentEntries, setRemoteInstrumentEntries] = useState<SearchEntry[]>([]);
  // 平台相关的快捷键 label：服务端与首屏客户端都先用 FALLBACK_SHORTCUT_LABEL，
  // 避免 hydration 时输出 "Ctrl K" / "⌘K" 造成 mismatch；mount 后再换为
  // 当前平台真实文案。
  const [shortcutLabel, setShortcutLabel] = useState<string>(FALLBACK_SHORTCUT_LABEL);
  // 跟踪上一次的 templates 引用，避免 prop 变化时出现 stale state。
  const [lastTemplatesRef, setLastTemplatesRef] = useState(templates);
  if (lastTemplatesRef !== templates) {
    setLastTemplatesRef(templates);
    setLocalTemplates(templates);
  }

  // mount 后探测平台并 swap 快捷键 label：
  // 必须在客户端 useEffect 内读 navigator，不能放在模块顶层或首屏渲染期，
  // 否则 SSR / 首次 hydration 时 navigator.platform 与实际渲染不同会触发 mismatch。
  useEffect(() => {
    if (typeof navigator === "undefined") return;
    const isMac = /Mac|iPhone|iPad/i.test(navigator.platform || navigator.userAgent || "");
    // mount 后探测 navigator 属于"client-only 一次性 swap"，
    // React 19 的 set-state-in-effect 规则不适用此处。
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setShortcutLabel(isMac ? "⌘K" : "Ctrl K");
  }, []);

  // 首次聚焦时懒加载模板列表，命中后通过回调回写到顶层缓存。
  const loadTemplates = useCallback(async () => {
    if (!templatesEnabled || templatesLoading || localTemplates.length > 0) return;
    setTemplatesLoading(true);
    setTemplateError(null);
    const result = await apiFetchSafe<StrategyTemplate[]>("/api/templates");
    if (result.ok) {
      setLocalTemplates(result.data);
      onTemplatesLoaded?.(result.data);
    } else {
      setTemplateError(result.error.message);
    }
    setTemplatesLoading(false);
  }, [localTemplates.length, onTemplatesLoaded, templatesEnabled, templatesLoading]);

  // 全局快捷键 Cmd/Ctrl+K：任意页面都能拉起顶栏搜索并打开候选面板。
  // macOS 用 ⌘K，Windows/Linux 用 Ctrl+K；用 e.metaKey / e.ctrlKey 都允许
  // （部分 Mac 外接键盘把 ⌘ 映射为 ctrl，宽松一些更友好）。
  // Escape 由 Input 的 onKeyDown 处理：那里能拿到 inputRef.current。
  useEffect(() => {
    if (!searchEnabled) return;
    function handleGlobalKeyDown(event: globalThis.KeyboardEvent) {
      const isK = event.key === "k" || event.key === "K";
      if (!isK) return;
      if (!(event.metaKey || event.ctrlKey)) return;
      // 防止某些 IDE / 浏览器扩展也抢这个快捷键
      event.preventDefault();
      const target = event.target as HTMLElement | null;
      // 若焦点已经在搜索框内就不再额外触发，避免重复 setState。
      if (target && target.closest(".app-topbar-search")) return;
      inputRef.current?.focus();
      setOpen(true);
    }
    document.addEventListener("keydown", handleGlobalKeyDown);
    return () => document.removeEventListener("keydown", handleGlobalKeyDown);
  }, [searchEnabled]);

  const loadMacroSeries = useCallback(async () => {
    if (!macrosEnabled || macroLoading || macroSeries.length > 0) return;
    setMacroLoading(true);
    setMacroError(null);
    const result = await apiFetchSafe<MacroDataSeries[]>("/api/macro-data/series");
    if (result.ok) {
      setMacroSeries(result.data);
    } else {
      setMacroError(result.error.message);
    }
    setMacroLoading(false);
  }, [macroLoading, macroSeries.length, macrosEnabled]);

  // 顶栏搜索默认折叠；关闭时不预先构建整份索引，避免把无交互成本带进工作台首屏。
  const allEntries = useMemo(
    () => (open ? buildSearchIndex({ snapshot, templates: localTemplates, macroSeries, enabledModules }) : []),
    [macroSeries, localTemplates, open, snapshot, enabledModules],
  );

  useEffect(() => {
    if (!open || !marketEnabled) return;
    const trimmed = query.trim();
    if (!trimmed) return;

    if (debounceRef.current) {
      window.clearTimeout(debounceRef.current);
      debounceRef.current = null;
    }

    const requestId = ++requestIdRef.current;
    const canLookupRemote = shouldTriggerRemoteLookup(trimmed);
    debounceRef.current = window.setTimeout(async () => {
      const [localResult, remoteResult] = await Promise.all([
        apiFetchSafe<MarketDataInstrument[]>(
          `/api/market-data/instruments/search?q=${encodeURIComponent(trimmed)}&limit=8`,
        ),
        canLookupRemote
          ? apiFetchSafe<SymbolLookupResult[]>(
              `/api/market-data/symbol-lookup?q=${encodeURIComponent(trimmed)}&limit=8`,
            )
          : Promise.resolve(null),
      ]);
      if (requestId !== requestIdRef.current) return;

      const existingInstrumentSymbols = new Set(
        allEntries
          .filter((entry) => entry.category === "instrument")
          .map((entry) => (entry.key.split(":")[1] || "").toUpperCase())
          .filter(Boolean),
      );

      const nextLocalEntries: SearchEntry[] = [];
      if (localResult.ok) {
        const seenLocal = new Set<string>();
        for (const item of localResult.data) {
          const symbol = String(item.symbol ?? "").trim().toUpperCase();
          if (!symbol || existingInstrumentSymbols.has(symbol) || seenLocal.has(symbol)) continue;
          seenLocal.add(symbol);
          existingInstrumentSymbols.add(symbol);
          const name = item.name?.trim() || symbol;
          const exchange = item.exchange?.trim() || "库内";
          const intervals = Array.isArray(item.intervals) ? item.intervals : [];
          const preferredInterval = intervals.includes("1d") ? "1d" : intervals[0];
          const aliases = enrichInstrumentAliases(symbol, name, item.aliases);
          nextLocalEntries.push({
            key: `local-instrument:${symbol}`,
            category: "instrument",
            title: `${name} · ${symbol}`,
            subtitle: `${symbol} · ${exchange}${intervals.length ? ` · ${intervals.join(" / ")}` : ""}`,
            badge: "库内",
            pills: ["价格结构", "可联立观察"],
            href: `/market-data/kline?symbol=${encodeURIComponent(symbol)}${preferredInterval ? `&interval=${encodeURIComponent(preferredInterval)}` : ""}`,
            haystack: `${name} ${symbol} ${exchange} ${aliases.join(" ")}`.toLowerCase(),
            searchFields: [symbol, name, exchange, ...aliases],
          });
        }
      }
      setLocalInstrumentEntries(nextLocalEntries);

      if (!remoteResult) {
        setRemoteInstrumentEntries([]);
        setRemoteLookupError(null);
        setRemoteLookupLoading(false);
        return;
      }
      if (!remoteResult.ok) {
        setRemoteInstrumentEntries([]);
        setRemoteLookupError(remoteResult.error.message);
        setRemoteLookupLoading(false);
        return;
      }

      const seen = new Set<string>();
      const remoteEntries = remoteResult.data
        .filter((item) => item.symbol)
        .map((item) => {
          const symbol = String(item.symbol ?? "").trim().toUpperCase();
          const name = item.longname || item.shortname || symbol;
          const exchange = item.exchange_display || item.exchange || "未指定市场";
          const quoteType = item.quote_type_display || item.quote_type || "股票";
          const aliases = enrichInstrumentAliases(symbol, name);
          return {
            key: `remote-instrument:${symbol}`,
            category: "instrument" as const,
            title: `${name} · ${symbol}`,
            subtitle: `${symbol} · ${exchange} · ${quoteType} · 来自 Yahoo 联想`,
            badge: quoteType,
            pills: ["Yahoo 联想"],
            href: `/market-data/kline?symbol=${encodeURIComponent(symbol)}`,
            haystack: `${name} ${symbol} ${exchange} ${quoteType} ${aliases.join(" ")}`.toLowerCase(),
            searchFields: [symbol, name, exchange, quoteType, ...aliases],
          };
        })
        .filter((entry) => {
          const symbol = entry.key.replace("remote-instrument:", "");
          if (!symbol || existingInstrumentSymbols.has(symbol) || seen.has(symbol)) {
            return false;
          }
          seen.add(symbol);
          return true;
        });
      setRemoteInstrumentEntries(remoteEntries);
      setRemoteLookupError(null);
      setRemoteLookupLoading(false);
    }, REMOTE_LOOKUP_DEBOUNCE_MS);

    return () => {
      requestIdRef.current += 1;
      if (debounceRef.current) {
        window.clearTimeout(debounceRef.current);
        debounceRef.current = null;
      }
    };
  }, [allEntries, marketEnabled, open, query]);

  // 过滤：query 为空时给"默认建议"——优先展示最近的任务 / 报告，引导用户。
  const filteredEntries = useMemo<SearchEntry[]>(() => {
    const trimmed = query.trim();
    if (!trimmed) {
      // 空查询：每类最多 3 条，方便一眼看到活跃目标。
      const grouped = groupByCategory(allEntries);
      return [
        ...grouped.research_entry.slice(0, 3),
        ...grouped.report.slice(0, 3),
        ...grouped.job.slice(0, 3),
        ...grouped.instrument.slice(0, 3),
        ...grouped.macro_series.slice(0, 3),
        ...grouped.template.slice(0, 3),
      ];
    }
    const localScored = allEntries
      .map((entry, index) => ({
        entry,
        index,
        score: fuzzyMatchScore(trimmed, entry.searchFields ?? [entry.title, entry.subtitle, entry.haystack], entry.searchFields ? 1 : 0),
      }))
      .filter((item): item is { entry: SearchEntry; index: number; score: number } => item.score !== null)
      .sort((a, b) => b.score - a.score || a.index - b.index)
      .map((item) => item.entry);

    const seenKeys = new Set(localScored.map((entry) => entry.key));
    const mergedLocal = [
      ...localScored,
      ...(marketEnabled ? localInstrumentEntries : []).filter((entry) => !seenKeys.has(entry.key)),
    ];
    const remoteList = marketEnabled && shouldTriggerRemoteLookup(trimmed) ? remoteInstrumentEntries : [];
    return [...mergedLocal, ...remoteList].slice(0, MAX_RESULTS);
  }, [allEntries, localInstrumentEntries, marketEnabled, query, remoteInstrumentEntries]);

  const groupedResults = useMemo(() => groupByCategory(filteredEntries), [filteredEntries]);
  // 平铺的可见条目顺序与渲染顺序保持一致，用于键盘上下选择。
  const flatVisible = useMemo(
    () => [
      ...groupedResults.research_entry,
      ...groupedResults.instrument,
      ...groupedResults.macro_series,
      ...groupedResults.report,
      ...groupedResults.template,
      ...groupedResults.job,
    ],
    [groupedResults],
  );

  // query 或 results 变化时重置高亮索引：使用"渲染期间同步"模式避免 useEffect 内的 setState。
  const [trackedResultSize, setTrackedResultSize] = useState(filteredEntries.length);
  const [trackedQuery, setTrackedQuery] = useState(query);
  if (trackedQuery !== query || trackedResultSize !== filteredEntries.length) {
    setTrackedQuery(query);
    setTrackedResultSize(filteredEntries.length);
    setActiveIndex(0);
  }

  const activeRowKey = flatVisible[activeIndex]?.key ?? null;

  // 点选 / 回车时统一走 router.push；这样后续如果换成 prefetch 行为也只改这里。
  const navigateToEntry = useCallback(
    (entry: SearchEntry) => {
      setOpen(false);
      setQuery("");
      router.push(entry.href);
    },
    [router],
  );

  // 兜底回车：即便没有任何候选，也按原 console-shell 的语义跳转。
  const fallbackNavigate = useCallback(
    (raw: string) => {
      const trimmed = raw.trim();
      if (!trimmed) return;
      const target = reportsEnabled && /^\d+$/.test(trimmed) ? `/reports/${trimmed}`
        : marketEnabled && /^[A-Z0-9][A-Z0-9._-]{1,24}$/i.test(trimmed) ? `/market-data/kline?symbol=${encodeURIComponent(trimmed.toUpperCase())}`
        : reportsEnabled ? `/reports?q=${encodeURIComponent(trimmed)}` : null;
      if (!target) {
        setNoMatch(true);
        return;
      }
      setOpen(false);
      setQuery("");
      router.push(target);
    },
    [marketEnabled, reportsEnabled, router],
  );

  // 键盘交互：↑↓ 移动高亮，Enter 命中，Esc 关闭，Tab 让原生行为接管。
  const handleKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      if (flatVisible.length === 0) return;
      setActiveIndex((prev) => (prev + 1) % flatVisible.length);
      return;
    }
    if (event.key === "ArrowUp") {
      event.preventDefault();
      if (flatVisible.length === 0) return;
      setActiveIndex((prev) => (prev - 1 + flatVisible.length) % flatVisible.length);
      return;
    }
    if (event.key === "Enter") {
      event.preventDefault();
      const target = flatVisible[activeIndex];
      if (target) {
        navigateToEntry(target);
        return;
      }
      fallbackNavigate(query);
      return;
    }
    if (event.key === "Escape") {
      setOpen(false);
      inputRef.current?.blur();
    }
  };

  // 点击容器外自动关闭：避免在跳转后还残留展开。
  useEffect(() => {
    if (!open) return;
    function handleClick(event: MouseEvent) {
      if (containerRef.current && !containerRef.current.contains(event.target as Node)) {
        setOpen(false);
      }
    }
    document.addEventListener("mousedown", handleClick);
    return () => document.removeEventListener("mousedown", handleClick);
  }, [open]);

  // 首次聚焦时尝试加载模板；模板为空时再触发一次。
  const handleFocus = () => {
    setOpen(true);
    if (shouldTriggerRemoteLookup(query)) {
      setRemoteLookupLoading(true);
      setRemoteLookupError(null);
    }
    if (localTemplates.length === 0 && !templatesLoading) {
      void loadTemplates();
    }
    if (macroSeries.length === 0 && !macroLoading) {
      void loadMacroSeries();
    }
  };

  const hasQuery = query.trim().length > 0;
  const noResults = hasQuery && flatVisible.length === 0;

  const groups = useMemo<SearchPopoverGroup<SearchEntry>[]>(
    () =>
      (["research_entry", "instrument", "macro_series", "report", "template", "job"] as SearchCategory[]).map(
        (category) => ({
          key: category,
          label: CATEGORY_LABEL[category],
          rows: groupedResults[category],
        }),
      ),
    [groupedResults],
  );

  const renderRow = useCallback(
    ({ row, isActive, rowKey }: { row: SearchEntry; index: number; isActive: boolean; rowKey: string }) => (
      <SearchEntryRow
        entry={row}
        query={query.trim()}
        isActive={isActive}
        rowKey={rowKey}
        onSelect={navigateToEntry}
      />
    ),
    [navigateToEntry, query],
  );

  if (!searchEnabled) return null;
  return (
    <div
      className={`app-topbar-search${open ? " is-open" : ""}`}
      ref={containerRef}
      role="combobox"
      aria-expanded={open}
      aria-haspopup="listbox"
      aria-controls="topbar-search-listbox"
    >
      {noMatch && open && <span className="module-search-feedback" role="status">当前模式下未匹配到可用项</span>}
      <SearchOutlined />
      <Input
        ref={inputRef}
        variant="borderless"
        placeholder={enabledModules.has("dca") && !reportsEnabled && !templatesEnabled && !macrosEnabled ? "搜索标的（打开 K 线定投）" : placeholder}
        value={query}
        onChange={(event) => {
          const nextQuery = event.target.value;
          setQuery(nextQuery);
          setNoMatch(false);
          if (shouldTriggerRemoteLookup(nextQuery)) {
            setRemoteLookupLoading(true);
            setRemoteLookupError(null);
          } else {
            requestIdRef.current += 1;
            if (!nextQuery.trim()) {
              setLocalInstrumentEntries([]);
            }
            setRemoteInstrumentEntries([]);
            setRemoteLookupLoading(false);
            setRemoteLookupError(null);
          }
          setOpen(true);
        }}
        onFocus={handleFocus}
        onPressEnter={() => {
          const target = flatVisible[activeIndex];
          if (target) {
            navigateToEntry(target);
          } else {
            fallbackNavigate(query);
          }
        }}
        onKeyDown={handleKeyDown}
        aria-label="全局搜索"
        aria-keyshortcuts={shortcutLabel === "⌘K" ? "Meta+K" : "Control+K"}
        aria-autocomplete="list"
        aria-controls="topbar-search-listbox"
      />
      {/* 右侧快捷键提示：聚焦或输入时隐藏，避免占位。
          把它做成可点击按钮，点一下直接 focus 输入框，相当于 Cmd+K 的鼠标版入口。 */}
      <button
        type="button"
        className={`app-topbar-search-kbd${query ? " is-hidden" : ""}`}
        title={`快捷键 ${shortcutLabel} · 点击直接打开搜索`}
        onClick={() => {
          inputRef.current?.focus();
          setOpen(true);
        }}
      >
        <kbd>{shortcutLabel}</kbd>
      </button>

      <SearchPopover
        open={open}
        listId="topbar-search-listbox"
        meta={
          hasQuery ? (
            <span>
              匹配 “<strong>{query.trim()}</strong>” · 共 {flatVisible.length} 条
            </span>
          ) : (
            <>
              <CalendarOutlined className="search-popover-meta-icon" />
              <span>输入关键字过滤；空查询时优先显示研究入口、最新报告与活跃任务</span>
            </>
          )
        }
        groups={groups}
        activeRowKey={activeRowKey}
        renderRow={renderRow}
        maxHeight={420}
        empty={
          noResults
            ? "没有匹配项。试试输入报告 ID、标的代码或模板名；按回车直接打开 “结果” 页搜索。"
            : flatVisible.length === 0
            ? "暂无候选。聚焦或输入关键字即可搜索标的 / 宏观 / 报告 / 模板。"
            : undefined
        }
        footer={
          <>
            <span className="search-popover-footer-chip">
              <kbd>↑</kbd>
              <kbd>↓</kbd> 移动
            </span>
            <span className="search-popover-footer-chip">
              <kbd>Enter</kbd> 打开
            </span>
            <span className="search-popover-footer-chip">
              <kbd>Esc</kbd> 关闭
            </span>
            {templatesLoading ? (
              <span className="search-popover-footer-chip is-loading">
                <LoadingOutlined spin /> 加载模板中…
              </span>
            ) : null}
            {macroLoading ? (
              <span className="search-popover-footer-chip is-loading">
                <LoadingOutlined spin /> 加载宏观目录中…
              </span>
            ) : null}
            {shouldTriggerRemoteLookup(query) && remoteLookupLoading ? (
              <span className="search-popover-footer-chip is-loading">
                <LoadingOutlined spin /> 加载股票联想中…
              </span>
            ) : null}
            {templateError ? (
              <span className="search-popover-footer-chip is-error">模板加载失败：{templateError}</span>
            ) : null}
            {macroError ? (
              <span className="search-popover-footer-chip is-error">宏观目录加载失败：{macroError}</span>
            ) : null}
            {shouldTriggerRemoteLookup(query) && remoteLookupError ? (
              <span className="search-popover-footer-chip is-error">股票联想失败：{remoteLookupError}</span>
            ) : null}
          </>
        }
      />
    </div>
  );
}

// 单行渲染：分类 icon · 标题（命中片段高亮） · pills · badge · 固定右侧跳转箭头。
const SearchEntryRow = React.memo(function SearchEntryRow({
  entry,
  query,
  isActive,
  rowKey,
  onSelect,
}: {
  entry: SearchEntry;
  query: string;
  isActive: boolean;
  rowKey: string;
  onSelect: (entry: SearchEntry) => void;
}) {
  return (
    <div
      role="option"
      aria-selected={isActive}
      data-popover-row={rowKey}
      data-popover-active={isActive ? "true" : undefined}
      tabIndex={-1}
      className={`search-popover-row${isActive ? " is-active" : ""}`}
      onClick={() => onSelect(entry)}
      onKeyDown={(event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          onSelect(entry);
        }
      }}
    >
      <span className="search-popover-row-icon" aria-hidden>
        {CATEGORY_ICON[entry.category]}
      </span>
      <span className="search-popover-row-main">
        <span className="search-popover-row-title">{highlight(entry.title, query)}</span>
        {entry.subtitle ? (
          <span className="search-popover-row-sub">{highlight(entry.subtitle, query)}</span>
        ) : null}
        {entry.pills && entry.pills.length > 0 ? (
          <span className="search-popover-row-pills">
            {entry.pills.map((pill) => (
              <span key={`${entry.key}:${pill}`} className="search-popover-row-pill">
                {pill}
              </span>
            ))}
          </span>
        ) : null}
      </span>
      {entry.badge ? <span className="search-popover-row-aside tag-pill tone-soft">{entry.badge}</span> : null}
      <span className="search-popover-row-action is-always" aria-hidden>
        <ArrowRightOutlined />
      </span>
    </div>
  );
});
