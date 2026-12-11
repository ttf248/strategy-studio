"use client";

// 合约自动补全：
//   1. 输入时同时匹配库内已落库合约与 Yahoo 联想；
//   2. 主点击仍是"选中当前合约"，不打断表单流程；
//   3. 可选开启右侧"查看行情研究"快捷动作，直接跳到行情研究页；
//   4. 库内与 Yahoo 都没有精确命中时，保留"新建标的"兜底入口。
//
// 视觉统一：本组件不再自己渲染面板壳，分组列表 / meta / kbd footer /
// 滚动行为全部交给 SearchPopover；行容器使用统一的 .search-popover-row
// 类，遵循 v4 暖米设计语言。

import {
  AreaChartOutlined,
  CalendarOutlined,
  LoadingOutlined,
  PlusOutlined,
  SearchOutlined,
  WarningOutlined,
} from "@ant-design/icons";
import { Input, Tag, type InputRef } from "antd";
import { useRouter } from "next/navigation";
import {
  useCallback,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
  type KeyboardEvent,
  type ReactNode,
} from "react";
import { useApiResource } from "@/lib/api-resource";
import { apiFetchSafe } from "@/lib/api";
import type { SymbolLookupResult } from "@/lib/api-types/market-data";
import { SearchPopover, type SearchPopoverGroup } from "@/components/search-popover";
import {
  enrichInstrumentAliases,
  fuzzyHighlightRanges,
  fuzzyMatchScore,
  shouldTriggerRemoteLookup,
} from "@/lib/fuzzy-search";

const DEBOUNCE_MS = 250;
const RECENT_LIMIT = 8;

type KnownInstrument = {
  symbol: string;
  name?: string | null;
  exchange?: string | null;
  intervals?: string[] | null;
  aliases?: string[] | null;
};

export type InstrumentAutocompleteProps = {
  value?: string;
  onChange?: (next: string) => void;
  onSelect?: (result: { symbol: string; name: string; exchange: string; quoteType: string }) => void;
  knownInstruments?: KnownInstrument[];
  lookupLocal?: boolean;
  placeholder?: string;
  disabled?: boolean;
  onSubmit?: (raw: string) => void;
  enableChartLink?: boolean;
  onOpenChart?: (symbol: string, interval?: string) => void;
  size?: "middle" | "large";
  style?: CSSProperties;
  id?: string;
  onBlur?: () => void;
  "aria-invalid"?: boolean;
  allowRemoteLookup?: boolean;
  allowCreateFallback?: boolean;
  emptyText?: string;
  idleText?: string;
};

type LookupState = {
  status: "idle" | "loading" | "ok" | "error" | "empty";
  message?: string;
};

type EntryTone = "neutral" | "warning";

type VisibleEntry = {
  key: string;
  title: string;
  subtitle?: string;
  tagLabel: string;
  tagTone: string;
  tone: EntryTone;
  action: () => void;
  chartAction?: () => void;
};

const QUOTE_TYPE_TAG: Record<string, { label: string; tone: string }> = {
  EQUITY: { label: "股票", tone: "tone-info" },
  ETF: { label: "ETF", tone: "tone-brand" },
  MUTUALFUND: { label: "基金", tone: "tone-accent" },
  INDEX: { label: "指数", tone: "tone-warning" },
  FUTURE: { label: "期货", tone: "tone-warning" },
  CURRENCY: { label: "外汇", tone: "tone-info" },
  CRYPTOCURRENCY: { label: "加密币", tone: "tone-warning" },
};

function quoteTypeMeta(value: string): { label: string; tone: string } {
  return QUOTE_TYPE_TAG[value?.toUpperCase()] ?? { label: value || "其他", tone: "tone-info" };
}

function normalize(value: string): string {
  return value.trim().toUpperCase();
}

function pickPreferredInterval(intervals: string[]): string | undefined {
  const order = ["1d", "15m", "1m"];
  for (const item of order) {
    if (intervals.includes(item)) return item;
  }
  return intervals[0];
}

export function InstrumentAutocomplete({
  value,
  onChange,
  onSelect,
  knownInstruments = [],
  lookupLocal = false,
  placeholder,
  disabled,
  onSubmit,
  enableChartLink = false,
  onOpenChart,
  size = "large",
  style,
  id,
  onBlur,
  "aria-invalid": invalid,
  allowRemoteLookup = true,
  allowCreateFallback = true,
  emptyText = "暂无候选。输入 2 个以上字符开始联想，或按回车直接提交。",
  idleText,
}: InstrumentAutocompleteProps) {
  const router = useRouter();
  const listId = `instrument-lookup-${useId()}`;
  const containerRef = useRef<HTMLDivElement | null>(null);
  const inputRef = useRef<InputRef | null>(null);
  const debounceRef = useRef<number | null>(null);
  const requestIdRef = useRef(0);
  const [open, setOpen] = useState(false);
  const [activeIndex, setActiveIndex] = useState(-1);
  const [results, setResults] = useState<SymbolLookupResult[]>([]);
  const [lookup, setLookup] = useState<LookupState>({ status: "idle" });

  const trimmed = (value ?? "").trim();
  const [localQuery, setLocalQuery] = useState(trimmed);
  useEffect(() => {
    const timer = window.setTimeout(() => setLocalQuery(trimmed), DEBOUNCE_MS);
    return () => window.clearTimeout(timer);
  }, [trimmed]);
  const localResource = useApiResource<KnownInstrument[]>(
    `instrument-search:${localQuery}`, `/api/market-data/instruments/search?q=${encodeURIComponent(localQuery)}&limit=${RECENT_LIMIT}`,
    { enabled: lookupLocal && open },
  );
  const localCandidates = localQuery === trimmed ? localResource.data : null;
  const knownIndex = useMemo(() => {
    const map = new Map<string, { symbol: string; name: string; exchange: string; intervals: string[]; aliases: string[] }>();
    for (const item of [...knownInstruments, ...(lookupLocal ? localCandidates ?? [] : [])]) {
      const symbol = normalize(item.symbol ?? "");
      if (!symbol) continue;
      const existing = map.get(symbol);
      const name = item.name?.trim() || existing?.name || symbol;
      const exchange = item.exchange?.trim() || existing?.exchange || "";
      const intervals = Array.from(
        new Set([
          ...(existing?.intervals ?? []),
          ...(Array.isArray(item.intervals) ? item.intervals.map((interval) => String(interval || "").trim()).filter(Boolean) : []),
        ]),
      );
      const aliases = enrichInstrumentAliases(symbol, name, [
        ...(existing?.aliases ?? []),
        ...(Array.isArray(item.aliases) ? item.aliases : []),
      ]);
      map.set(symbol, { symbol, name, exchange, intervals, aliases });
    }
    return map;
  }, [knownInstruments, localCandidates, lookupLocal]);

  const normalizedTrimmed = normalize(trimmed);
  const isKnown = trimmed.length > 0 && knownIndex.has(normalizedTrimmed);
  const canRemoteLookup = shouldTriggerRemoteLookup(trimmed);

  const [lastTrackedTrimmed, setLastTrackedTrimmed] = useState(trimmed);
  if (lastTrackedTrimmed !== trimmed) {
    setLastTrackedTrimmed(trimmed);
    setResults([]);
    if (!canRemoteLookup) {
      setResults([]);
      setLookup({ status: "idle" });
    } else {
      setLookup({ status: "loading" });
    }
  }

  useEffect(() => {
    if (!allowRemoteLookup || !open || isKnown) return;
    if (!canRemoteLookup) return;
    if (debounceRef.current) {
      window.clearTimeout(debounceRef.current);
      debounceRef.current = null;
    }
    const requestId = ++requestIdRef.current;
    const controller = new AbortController();
    debounceRef.current = window.setTimeout(async () => {
      const response = await apiFetchSafe<SymbolLookupResult[]>(
        `/api/market-data/symbol-lookup?q=${encodeURIComponent(trimmed)}&limit=10`,
        { signal: controller.signal },
      );
      if (requestId !== requestIdRef.current) return;
      if (!response.ok) {
        setResults([]);
        setLookup({ status: "error", message: response.error.message });
        return;
      }
      const list = response.data.filter((item) => item.symbol);
      setResults(list);
      setLookup(list.length > 0 ? { status: "ok" } : { status: "empty" });
    }, DEBOUNCE_MS);
    return () => {
      if (debounceRef.current) window.clearTimeout(debounceRef.current);
      requestIdRef.current += 1;
      controller.abort();
    };
  }, [allowRemoteLookup, canRemoteLookup, trimmed, open, isKnown]);

  const effectiveLookup = allowRemoteLookup && !isKnown
    ? lookup
    : (!canRemoteLookup ? { status: "idle" } satisfies LookupState : { status: "ok" } satisfies LookupState);

  const openChart = useCallback(
    (symbol: string, interval?: string) => {
      const normalizedSymbol = normalize(symbol);
      if (!normalizedSymbol) return;
      setOpen(false);
      if (onOpenChart) {
        onOpenChart(normalizedSymbol, interval || undefined);
        return;
      }
      const search = new URLSearchParams({ symbol: normalizedSymbol });
      if (interval) {
        search.set("interval", interval);
      }
      router.push(`/market-data/kline?${search.toString()}`);
    },
    [onOpenChart, router],
  );

  const handleSelect = useCallback(
    (result: { symbol: string; name: string; exchange: string; quoteType: string }) => {
      const symbol = normalize(result.symbol);
      if (!symbol) return;
      onChange?.(symbol);
      onSelect?.({
        symbol,
        name: result.name || symbol,
        exchange: result.exchange || "",
        quoteType: result.quoteType || "",
      });
      setOpen(false);
      setResults([]);
    },
    [onChange, onSelect],
  );

  const localItems = useMemo<VisibleEntry[]>(() => {
    const rows = Array.from(knownIndex.values());
    const source = trimmed
      ? rows
          .map((item) => ({
            item,
            score: fuzzyMatchScore(trimmed, [item.symbol, item.name, item.exchange, ...item.aliases], 1),
          }))
          .filter((candidate): candidate is { item: typeof rows[number]; score: number } => candidate.score !== null)
          .sort((left, right) => right.score - left.score || left.item.symbol.localeCompare(right.item.symbol))
          .map((candidate) => candidate.item)
      : rows.sort((left, right) => left.symbol.localeCompare(right.symbol)).slice(0, RECENT_LIMIT);

    return source.slice(0, RECENT_LIMIT).map((item) => {
      const intervalText = item.intervals.length > 0 ? item.intervals.join(" / ") : "已入库";
      return {
        key: `local:${item.symbol}`,
        title: item.name,
        subtitle: `${item.symbol}${item.exchange ? ` · ${item.exchange}` : ""} · ${intervalText}`,
        tagLabel: "库内",
        tagTone: "tone-success",
        tone: "neutral",
        action: () =>
          handleSelect({
            symbol: item.symbol,
            name: item.name,
            exchange: item.exchange,
            quoteType: "",
          }),
        chartAction: enableChartLink
          ? () => openChart(item.symbol, pickPreferredInterval(item.intervals))
          : undefined,
      };
    });
  }, [enableChartLink, handleSelect, knownIndex, openChart, trimmed]);

  const exactLocalMatch = useMemo(
    () => localItems.some((item) => normalize(item.key.replace(/^local:/, "")) === normalizedTrimmed),
    [localItems, normalizedTrimmed],
  );
  const localSymbols = useMemo(
    () => new Set(localItems.map((item) => normalize(item.key.replace(/^local:/, "")))),
    [localItems],
  );

  const remoteItems = useMemo<VisibleEntry[]>(() => {
    if (!allowRemoteLookup) {
      return [];
    }
    return results
      .filter((item) => {
        const symbol = normalize(item.symbol ?? "");
        return symbol ? !localSymbols.has(symbol) : true;
      })
      .map((item) => {
        const meta = quoteTypeMeta(item.quote_type);
        const symbol = normalize(item.symbol ?? item.shortname);
        return {
          key: `remote:${symbol || item.shortname}`,
          title: item.longname || item.shortname || item.symbol || "—",
          subtitle: `${item.symbol ?? ""} · ${item.exchange_display || item.exchange || "—"}`,
          tagLabel: meta.label,
          tagTone: meta.tone,
          tone: "neutral",
          action: () =>
            handleSelect({
              symbol: item.symbol ?? "",
              name: item.longname || item.shortname || item.symbol || "",
              exchange: item.exchange_display || item.exchange || "",
              quoteType: item.quote_type,
            }),
          chartAction: enableChartLink && item.symbol ? () => openChart(item.symbol ?? "", undefined) : undefined,
        };
      });
  }, [allowRemoteLookup, enableChartLink, handleSelect, localSymbols, openChart, results]);

  const exactRemoteMatch = useMemo(
    () => results.some((item) => normalize(item.symbol ?? "") === normalizedTrimmed),
    [normalizedTrimmed, results],
  );
  const newSymbolEntry = useMemo<VisibleEntry[]>(
    () =>
      allowCreateFallback && (!lookupLocal || (localQuery === trimmed && !localResource.loading && !localResource.error)) && trimmed.length > 0 && effectiveLookup.status !== "loading" && !exactLocalMatch && !exactRemoteMatch
        ? [
            {
              key: "__new__",
              title: `新建标的：${normalizedTrimmed}`,
              subtitle: "库内和 Yahoo 都没有精确命中，提交后会按新合约建库同步",
              tagLabel: "新合约",
              tagTone: "tone-warning",
              tone: "warning",
              action: () => {
                onSubmit?.(trimmed);
                setOpen(false);
              },
            } satisfies VisibleEntry,
          ]
        : [],
    [allowCreateFallback, lookupLocal, localQuery, localResource.loading, localResource.error, effectiveLookup.status, exactLocalMatch, exactRemoteMatch, normalizedTrimmed, onSubmit, trimmed],
  );

  const allEntries = useMemo<VisibleEntry[]>(
    () => [...localItems, ...remoteItems, ...newSymbolEntry],
    [localItems, remoteItems, newSymbolEntry],
  );

  const [lastEntrySignature, setLastEntrySignature] = useState("");
  // allEntries 可能 20+ 条（local/remote/new symbol 三组拼接），每 render 都
  // 跑一遍 .map().join("|") 不划算——提到 useMemo，依赖只有 trimmed / allEntries。
  const entrySignature = useMemo(
    () => `${trimmed}::${allEntries.map((item) => item.key).join("|")}`,
    [trimmed, allEntries],
  );
  if (lastEntrySignature !== entrySignature) {
    setLastEntrySignature(entrySignature);
    setActiveIndex(allEntries.length > 0 ? 0 : -1);
  }

  // 暴露给 SearchPopover 的高亮 key（按全量扁平顺序）。
  const activeRowKey = activeIndex >= 0 && activeIndex < allEntries.length
    ? allEntries[activeIndex].key
    : null;

  const handleKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "ArrowDown") {
      if (allEntries.length === 0) return;
      event.preventDefault();
      setActiveIndex((prev) => (prev + 1) % allEntries.length);
      return;
    }
    if (event.key === "ArrowUp") {
      if (allEntries.length === 0) return;
      event.preventDefault();
      setActiveIndex((prev) => (prev - 1 + allEntries.length) % allEntries.length);
      return;
    }
    if (event.key === "Enter") {
      event.preventDefault();
      const target = allEntries[activeIndex];
      if (target) {
        target.action();
        return;
      }
      onSubmit?.(value ?? "");
      return;
    }
    if (event.key === "Escape") {
      setOpen(false);
      inputRef.current?.blur();
    }
  };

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

  const metaLine = useMemo<ReactNode>(() => {
    if (trimmed) {
      return (
        <>
          <span>
            搜索 “<strong>{trimmed}</strong>” ·{" "}
            {!allowRemoteLookup
              ? `库内 ${localItems.length} 条`
              : effectiveLookup.status === "loading"
              ? "Yahoo 联想中…"
              : effectiveLookup.status === "error"
                ? "Yahoo 联想失败"
                : `库内 ${localItems.length} 条 / Yahoo ${remoteItems.length} 条`}
          </span>
          {isKnown ? (
            <Tag className="tag-pill tone-success" style={{ marginInlineStart: 8 }}>
              已在库
            </Tag>
          ) : null}
        </>
      );
    }
    return (
      <span>
        {idleText || (lookupLocal ? "输入代码、名称或交易所搜索库内合约" : allowRemoteLookup
          ? `从库内 ${knownIndex.size} 个合约中选一个，或继续输入做 Yahoo 联想`
          : `从库内 ${knownIndex.size} 个合约中选择当前可用标的`)}
      </span>
    );
  }, [allowRemoteLookup, effectiveLookup, idleText, lookupLocal, isKnown, knownIndex.size, localItems.length, remoteItems.length, trimmed]);

  const groups = useMemo<SearchPopoverGroup<VisibleEntry>[]>(() => {
    return [
      {
        key: "local",
        label: trimmed ? "库内合约" : "最近活跃合约",
        rows: localItems,
      },
      {
        key: "remote",
        label: "Yahoo 联想",
        rows: remoteItems,
      },
      {
        key: "new",
        label: "其他",
        rows: newSymbolEntry,
      },
    ];
  }, [localItems, newSymbolEntry, remoteItems, trimmed]);

  const renderRow = useCallback(
    ({ row, isActive, rowKey }: { row: VisibleEntry; index: number; isActive: boolean; rowKey: string }) => (
      <InstrumentRow
        entry={row}
        query={trimmed}
        isActive={isActive}
        rowKey={rowKey}
        onMouseEnter={() => {
          const idx = allEntries.findIndex((item) => item.key === row.key);
          if (idx >= 0) setActiveIndex(idx);
        }}
      />
    ),
    [allEntries, trimmed],
  );

  return (
    <div
      className={`instrument-lookup${open ? " is-open" : ""}`}
      ref={containerRef}
      role="combobox"
      aria-expanded={open}
      aria-haspopup="listbox"
      aria-controls={listId}
      style={style}
    >
      <Input
        ref={inputRef}
        id={id}
        aria-invalid={invalid}
        value={value}
        size={size}
        disabled={disabled}
        placeholder={placeholder}
        maxLength={lookupLocal ? 128 : undefined}
        onChange={(event) => {
          onChange?.(event.target.value);
          setOpen(true);
        }}
        onFocus={() => setOpen(true)}
        onBlur={onBlur}
        onKeyDown={handleKeyDown}
        onPressEnter={() => {
          const target = allEntries[activeIndex];
          if (target) {
            target.action();
          } else {
            onSubmit?.(value ?? "");
            setOpen(false);
          }
        }}
        prefix={effectiveLookup.status === "loading" ? <LoadingOutlined spin /> : <SearchOutlined />}
        allowClear
        style={{ width: "100%" }}
      />

      <SearchPopover
        open={open}
        listId={listId}
        meta={
          <>
            <CalendarOutlined className="search-popover-meta-icon" />
            {metaLine}
          </>
        }
        groups={groups}
        activeRowKey={activeRowKey}
        renderRow={renderRow}
        maxHeight={420}
        empty={
          effectiveLookup.status === "error" ? (
            <div className="search-popover-empty is-error">
              <WarningOutlined />
              <span>
                {effectiveLookup.message || "Yahoo 联想失败"}
                <br />
                不影响提交；可继续输入代码或修改关键字重试。
              </span>
            </div>
          ) : (
            emptyText
          )
        }
        footer={
          <>
            <span className="search-popover-footer-chip">
              <kbd>↑</kbd>
              <kbd>↓</kbd> 移动
            </span>
            <span className="search-popover-footer-chip">
              <kbd>Enter</kbd> 选中 / 提交
            </span>
            <span className="search-popover-footer-chip">
              <kbd>Esc</kbd> 关闭
            </span>
          </>
        }
      />
    </div>
  );
}

// 单行渲染：图标 + 标题/副标题 + tag + hover 浮现的动作。
// 整个 row 是 <div role="option">，动作按钮在右侧 hover/active 时才显形，
// 避免占用视觉重心。
function renderHighlightedText(text: string, query: string): ReactNode {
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

function InstrumentRow({
  entry,
  query,
  isActive,
  rowKey,
  onMouseEnter,
}: {
  entry: VisibleEntry;
  query: string;
  isActive: boolean;
  rowKey: string;
  onMouseEnter: () => void;
}) {
  const toneClass = entry.tone === "warning" ? "is-tone-warning" : "";
  return (
    <div
      role="option"
      aria-selected={isActive}
      data-popover-row={rowKey}
      data-popover-active={isActive ? "true" : undefined}
      tabIndex={-1}
      onMouseEnter={onMouseEnter}
      onClick={entry.action}
      onKeyDown={(event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          entry.action();
        }
      }}
      className={`search-popover-row${toneClass ? ` ${toneClass}` : ""}`}
      title={entry.subtitle ? `${entry.title} · ${entry.subtitle}` : entry.title}
    >
      <span className="search-popover-row-icon" aria-hidden>
        {entry.tone === "warning" ? <PlusOutlined /> : <SearchOutlined />}
      </span>
      <span className="search-popover-row-main">
        <span className="search-popover-row-title">{renderHighlightedText(entry.title, query)}</span>
        {entry.subtitle ? <span className="search-popover-row-sub">{renderHighlightedText(entry.subtitle, query)}</span> : null}
      </span>
      <span className="search-popover-row-aside">
        <Tag className={`tag-pill ${entry.tagTone}`}>{entry.tagLabel}</Tag>
      </span>
      {entry.chartAction ? (
        <button
          type="button"
          className="search-popover-row-action"
          aria-label={`查看 ${entry.title} 的行情研究`}
          title={`查看 ${entry.title} 的行情研究`}
          onClick={(event) => {
            event.stopPropagation();
            entry.chartAction?.();
          }}
        >
          <AreaChartOutlined />
        </button>
      ) : (
        <span className="search-popover-row-action" aria-hidden />
      )}
    </div>
  );
}
