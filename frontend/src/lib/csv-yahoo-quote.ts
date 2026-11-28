/**
 * Yahoo Finance 富报价导出 CSV → 合约池成员映射工具。
 *
 * 样例见 samples/symbol-pool-quotes.csv。实际报价文件可以包含更多列，数据
 * 行用双引号包裹，字段内逗号 / 双引号分别用 ``""`` 转义。本工具完成三件事：
 *
 * 1. 按 RFC 4180 规则把 CSV 文本解析成二维数组；
 * 2. 找出 ``代码 / 名称 / 市场`` 三列的位置（与列顺序无关）；
 * 3. 把每行映射成合约池成员草稿，附带"是否为指数"的默认过滤标记。
 *
 * 工具全程纯函数，不依赖 React / antd / 浏览器 API，方便单测与复用。
 */

export type YahooQuoteRow = {
  rowNumber: number;
  symbol: string;
  name: string;
  marketLabel: string;
};

export type YahooQuoteCsvParseError = {
  message: string;
};

export type YahooQuoteCsvParseResult = {
  rows: YahooQuoteRow[];
  codeColumnIndex: number;
  nameColumnIndex: number;
  marketColumnIndex: number;
  totalDataRows: number;
  skippedEmptyRows: number;
  error?: YahooQuoteCsvParseError;
};

const REQUIRED_COLUMN_KEYS = {
  code: ["代码", "symbol", "ticker"],
  name: ["名称", "name"],
  market: ["市场", "market"],
} as const;

/**
 * 把单个 CSV 文本行解析为字段数组。状态机处理：
 * - 普通字符：累积到当前字段
 * - 双引号：进入 / 退出 quoted 段；quoted 段内的 ``""`` 转义为单个 ``"``
 * - 逗号：quoted 段外视为字段分隔，quoted 段内属于字段内容
 * - 换行：quoted 段外视为记录结束，quoted 段内属于字段内容
 *
 * 入口处跳过 BOM（``\uFEFF``），便于直接处理 Excel / Yahoo 导出的 UTF-8 BOM 文件。
 */
export function parseCsvLine(input: string): string[] {
  let startIndex = 0;
  if (input.charCodeAt(0) === 0xfeff) startIndex = 1;
  const fields: string[] = [];
  let current = "";
  let inQuotes = false;
  const length = input.length;
  for (let index = startIndex; index < length; index += 1) {
    const char = input[index];
    if (inQuotes) {
      if (char === '"') {
        if (index + 1 < length && input[index + 1] === '"') {
          current += '"';
          index += 1;
        } else {
          inQuotes = false;
        }
      } else {
        current += char;
      }
      continue;
    }
    if (char === '"') {
      inQuotes = true;
      continue;
    }
    if (char === ",") {
      fields.push(current);
      current = "";
      continue;
    }
    current += char;
  }
  fields.push(current);
  return fields;
}

/**
 * 把整段 CSV 文本解析为二维数组；保留空行作为占位，便于定位行号。
 */
export function parseCsvText(text: string): string[][] {
  const records: string[][] = [];
  let buffer = "";
  let inQuotes = false;
  const length = text.length;
  for (let index = 0; index < length; index += 1) {
    const char = text[index];
    if (char === '"') {
      if (inQuotes && text[index + 1] === '"') {
        buffer += '""';
        index += 1;
      } else {
        inQuotes = !inQuotes;
        buffer += '"';
      }
      continue;
    }
    if ((char === "\n" || char === "\r") && !inQuotes) {
      if (char === "\r" && text[index + 1] === "\n") {
        index += 1;
      }
      if (buffer.length > 0 || records.length === 0) {
        records.push(parseCsvLine(buffer));
        buffer = "";
      }
      continue;
    }
    buffer += char;
  }
  if (buffer.length > 0 || records.length === 0) {
    records.push(parseCsvLine(buffer));
  }
  return records;
}

function normalizeHeader(header: string): string {
  return header.replace(/^\uFEFF/, "").trim().toLowerCase();
}

function findColumnIndex(headers: string[], keys: readonly string[]): number {
  for (const header of headers) {
    const normalized = normalizeHeader(header);
    if (keys.includes(normalized)) {
      return headers.indexOf(header);
    }
  }
  return -1;
}

/**
 * 解析 CSV 文本为 YahooQuoteRow 列表，自动定位关键列。
 *
 * - 必须能找到 ``代码`` 列；找不到时返回 ``error`` 不抛异常，方便上层弹 Toast
 * - 空行 / 缺代码行会被忽略并计入 ``skippedEmptyRows``
 */
export function parseYahooQuoteCsv(text: string): YahooQuoteCsvParseResult {
  const records = parseCsvText(text);
  const isEffectivelyEmpty = records.length === 0
    || (records.length === 1 && records[0].length === 1 && records[0][0].length === 0);
  if (isEffectivelyEmpty) {
    return {
      rows: [],
      codeColumnIndex: -1,
      nameColumnIndex: -1,
      marketColumnIndex: -1,
      totalDataRows: 0,
      skippedEmptyRows: 0,
      error: { message: "CSV 内容为空，请确认文件编码为 UTF-8。" },
    };
  }
  const headers = records[0];
  const codeColumnIndex = findColumnIndex(headers, REQUIRED_COLUMN_KEYS.code);
  if (codeColumnIndex < 0) {
    return {
      rows: [],
      codeColumnIndex: -1,
      nameColumnIndex: -1,
      marketColumnIndex: -1,
      totalDataRows: 0,
      skippedEmptyRows: 0,
      error: { message: "找不到「代码」列，请使用 Yahoo Finance 富报价导出。" },
    };
  }
  const nameColumnIndex = findColumnIndex(headers, REQUIRED_COLUMN_KEYS.name);
  const marketColumnIndex = findColumnIndex(headers, REQUIRED_COLUMN_KEYS.market);

  const rows: YahooQuoteRow[] = [];
  let skippedEmptyRows = 0;
  for (let index = 1; index < records.length; index += 1) {
    const fields = records[index];
    const symbol = (fields[codeColumnIndex] ?? "").trim();
    const name = nameColumnIndex >= 0 ? (fields[nameColumnIndex] ?? "").trim() : "";
    const marketLabel = marketColumnIndex >= 0 ? (fields[marketColumnIndex] ?? "").trim() : "";
    if (!symbol) {
      skippedEmptyRows += 1;
      continue;
    }
    rows.push({
      rowNumber: index + 1,
      symbol,
      name,
      marketLabel,
    });
  }

  return {
    rows,
    codeColumnIndex,
    nameColumnIndex,
    marketColumnIndex,
    totalDataRows: rows.length,
    skippedEmptyRows,
  };
}

const SUFFIX_TO_MARKET: Array<{ suffix: string; market: string; exchange: string }> = [
  { suffix: ".HK", market: "HK", exchange: "HKG" },
  { suffix: ".SH", market: "CN", exchange: "SHH" },
  { suffix: ".SZ", market: "CN", exchange: "SHZ" },
  { suffix: ".BJ", market: "CN", exchange: "BSE" },
  { suffix: ".US", market: "US", exchange: "NMS" },
  { suffix: ".KR", market: "KR", exchange: "KSC" },
  { suffix: ".JP", market: "JP", exchange: "JPX" },
];

export function mapSymbolToMarket(symbol: string): { marketCode: string; exchange: string } {
  const upper = symbol.toUpperCase();
  for (const entry of SUFFIX_TO_MARKET) {
    if (upper.endsWith(entry.suffix)) {
      return { marketCode: entry.market, exchange: entry.exchange };
    }
  }
  return { marketCode: "", exchange: "" };
}

/**
 * 判定是否为指数代码（以 ``.`` 开头，例如 ``.SPX.US``、``.KOSPI.KR``）。
 *
 * 指数行通常不能直接作为同步标的，默认在导入预览里取消勾选。
 */
export function isIndexSymbol(symbol: string): boolean {
  return symbol.trim().startsWith(".");
}

export type MappedMember = {
  symbol: string;
  sourceSymbol: string;
  name: string;
  marketCode: string;
  exchange: string;
  rank: number;
  rowNumber: number;
  isIndex: boolean;
  hasName: boolean;
  duplicateOf?: string;
};

/**
 * 把 ``YahooQuoteRow`` 数组映射为合约池成员草稿，并附带重复 / 指数标记。
 *
 * - ``rank`` 倒序：第一行 rank 最大（方便排序时让原文件靠前的标的排前）
 * - 重复 ``symbol`` 保留首次出现的行，后续行 ``duplicateOf`` 指向首发 symbol
 */
export function mapYahooQuoteToMembers(rows: YahooQuoteRow[]): MappedMember[] {
  const seen = new Map<string, number>();
  const total = rows.length;
  return rows.map((row, index) => {
    const symbol = row.symbol.toUpperCase();
    const { marketCode, exchange } = mapSymbolToMarket(symbol);
    const isIndex = isIndexSymbol(symbol);
    const fallbackName = symbol;
    const name = row.name || fallbackName;
    const firstIndex = seen.get(symbol);
    const duplicateOf = firstIndex === undefined ? undefined : rows[firstIndex].symbol;
    if (firstIndex === undefined) {
      seen.set(symbol, index);
    }
    return {
      symbol,
      sourceSymbol: row.symbol,
      name,
      marketCode,
      exchange,
      rank: total - index,
      rowNumber: row.rowNumber,
      isIndex,
      hasName: Boolean(row.name),
      duplicateOf,
    };
  });
}

export type CsvMemberDraft = {
  symbol: string;
  source_symbol: string;
  name: string;
  market_code: string;
  exchange: string;
  rank: number;
};

/**
 * 把勾选中的 ``MappedMember`` 列表过滤并转换成 ``SymbolPoolMemberCreateModel``
 * 同构的草稿（snake_case 字段名，与 ``POST /api/symbol-pools/{key}/members``
 * 接收的字段一致），方便直接拼到 ``POST /api/symbol-pools`` 的 ``members`` 字段。
 */
export function buildCsvMembersPayload(
  rows: MappedMember[],
  include: boolean[],
): CsvMemberDraft[] {
  const payload: CsvMemberDraft[] = [];
  const includedSymbols = new Set<string>();
  rows.forEach((row, index) => {
    if (!include[index]) return;
    const normalizedSymbol = row.symbol.trim().toUpperCase();
    if (!normalizedSymbol || includedSymbols.has(normalizedSymbol)) return;
    includedSymbols.add(normalizedSymbol);
    payload.push({
      symbol: normalizedSymbol,
      source_symbol: row.sourceSymbol,
      name: row.name,
      market_code: row.marketCode,
      exchange: row.exchange,
      rank: row.rank,
    });
  });
  return payload;
}
