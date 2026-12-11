/**
 * 统一前端模糊搜索：支持股票代码、中文、英文、跨语种别名、多词空格分词与有序子序列匹配。
 */

const SEPARATOR_RE = /[\s._\-/·・,，()（）[\]【】]+/g;
const WHITESPACE_RE = /\s+/g;
const CJK_RE = /[\u3400-\u9fff]/;

const CROSS_LANGUAGE_ALIAS_GROUPS: readonly (readonly [readonly string[], readonly string[]])[] = [
  [["AAPL"], ["苹果", "apple"]],
  [["MSFT"], ["微软", "microsoft"]],
  [["NVDA"], ["英伟达", "辉达", "nvidia"]],
  [["TSLA"], ["特斯拉", "tesla"]],
  [["GOOG", "GOOGL"], ["谷歌", "字母表", "google", "alphabet"]],
  [["AMZN"], ["亚马逊", "amazon"]],
  [["META"], ["脸书", "元宇宙", "meta", "facebook"]],
  [["NFLX"], ["奈飞", "网飞", "netflix"]],
  [["AMD"], ["超威", "超微", "amd"]],
  [["INTC"], ["英特尔", "intel"]],
  [["TSM", "2330.TW"], ["台积电", "tsmc", "taiwan semiconductor"]],
  [["AVGO"], ["博通", "broadcom"]],
  [["QCOM"], ["高通", "qualcomm"]],
  [["ORCL"], ["甲骨文", "oracle"]],
  [["BRK-B", "BRK.B", "BRK-A"], ["伯克希尔", "巴菲特", "berkshire"]],
  [["SPY", "VOO", "IVV", "^GSPC"], ["标普500", "标普", "sp500", "s&p500", "s&p 500"]],
  [["QQQ", "QQQM", "^NDX", "^IXIC"], ["纳斯达克100", "纳斯达克", "纳指", "nasdaq", "nasdaq100"]],
  [["DIA", "^DJI"], ["道琼斯", "道指", "dow jones"]],
  [["IWM", "^RUT"], ["罗素2000", "russell"]],
  [["GLD", "IAU", "518880.SS"], ["黄金", "黄金etf", "gold"]],
  [["TLT"], ["美债", "20年美债", "treasury"]],
  [["0700.HK", "TCEHY"], ["腾讯", "腾讯控股", "tencent"]],
  [["9988.HK", "BABA"], ["阿里", "阿里巴巴", "alibaba"]],
  [["1810.HK"], ["小米", "小米集团", "xiaomi"]],
  [["3690.HK"], ["美团", "meituan"]],
  [["9618.HK", "JD"], ["京东", "jd.com", "jingdong"]],
  [["PDD"], ["拼多多", "pinduoduo", "temu"]],
  [["9888.HK", "BIDU"], ["百度", "baidu"]],
  [["9999.HK", "NTES"], ["网易", "netease"]],
  [["1211.HK", "002594.SZ"], ["比亚迪", "byd"]],
  [["9866.HK", "NIO"], ["蔚来", "nio"]],
  [["9868.HK", "XPEV"], ["小鹏", "xpeng"]],
  [["2015.HK", "LI"], ["理想", "理想汽车", "li auto"]],
  [["0981.HK", "688981.SS"], ["中芯国际", "中芯", "smic"]],
  [["3033.HK", "513180.SS", "513130.SS", "^HSTECH"], ["恒生科技", "恒科", "hstech", "hang seng tech"]],
  [["2800.HK", "^HSI"], ["恒生指数", "盈富基金", "恒指", "hsi", "hang seng"]],
  [["510300.SS", "159919.SZ", "000300.SS"], ["沪深300", "csi300", "csi 300", "hs300", "huatai"]],
  [["510500.SS", "159922.SZ", "000905.SS"], ["中证500", "csi500", "csi 500", "zz500"]],
  [["510050.SS", "000016.SS"], ["上证50", "sse50", "sz50"]],
  [["159915.SZ", "399006.SZ"], ["创业板", "创业板etf", "chinext"]],
  [["588000.SS", "000688.SS"], ["科创50", "科创板", "star50", "star 50"]],
  [["512050.SS", "159338.SZ"], ["中证a500", "a500", "csi a500"]],
  [["600519.SS"], ["贵州茅台", "茅台", "moutai", "maotai"]],
  [["300750.SZ"], ["宁德时代", "宁王", "catl"]],
  [["601318.SS", "2318.HK"], ["中国平安", "平安", "ping an"]],
  [["600036.SS", "3968.HK"], ["招商银行", "招行", "cmb"]],
  [["601138.SS"], ["工业富联", "foxconn industrial"]],
  [["002475.SZ"], ["立讯精密", "luxshare"]],
];

const SYMBOL_ALIAS_MAP = new Map<string, readonly string[]>();
for (const [symbols, aliases] of CROSS_LANGUAGE_ALIAS_GROUPS) {
  for (const sym of symbols) {
    SYMBOL_ALIAS_MAP.set(sym.toUpperCase(), aliases);
  }
}

export function normalizeSearchText(value: string | number | null | undefined): string {
  if (value == null) return "";
  return String(value).normalize("NFKC").toLowerCase().trim().replace(WHITESPACE_RE, " ");
}

export function compactSearchText(value: string | number | null | undefined): string {
  const normalized = normalizeSearchText(value);
  return normalized ? normalized.replace(SEPARATOR_RE, "") : "";
}

export function hasCjk(value: string): boolean {
  return CJK_RE.test(value);
}

/** 中文单字即可触发远端联想，纯英文/数字至少 2 个字符。 */
export function shouldTriggerRemoteLookup(query: string): boolean {
  const trimmed = query.trim();
  if (!trimmed) return false;
  return hasCjk(trimmed) ? trimmed.length >= 1 : trimmed.length >= 2;
}

export function enrichInstrumentAliases(
  symbol: string | null | undefined,
  name?: string | null,
  extraAliases?: readonly (string | null | undefined)[] | null,
): string[] {
  const normalizedSymbol = String(symbol ?? "").trim().toUpperCase();
  const seen = new Set<string>();
  const result: string[] = [];

  const add = (candidate: string | null | undefined) => {
    const cleaned = String(candidate ?? "").trim();
    if (!cleaned) return;
    const key = normalizeSearchText(cleaned);
    if (key && !seen.has(key)) {
      seen.add(key);
      result.push(cleaned);
    }
  };

  if (extraAliases) {
    for (const item of extraAliases) add(item);
  }
  const bySymbol = SYMBOL_ALIAS_MAP.get(normalizedSymbol);
  if (bySymbol) {
    for (const item of bySymbol) add(item);
  }
  const compactName = compactSearchText(name);
  if (compactName) {
    for (const [, aliases] of CROSS_LANGUAGE_ALIAS_GROUPS) {
      if (aliases.some((alias) => {
        const comp = compactSearchText(alias);
        return comp.length >= 2 && compactName.includes(comp);
      })) {
        for (const alias of aliases) add(alias);
      }
    }
  }
  return result;
}

function subsequenceScore(needle: string, haystack: string): number | null {
  if (needle.length < 2 || needle.length > haystack.length) return null;
  let first = -1;
  let cursor = 0;
  for (let i = 0; i < haystack.length; i += 1) {
    if (haystack[i] === needle[cursor]) {
      if (first < 0) first = i;
      cursor += 1;
      if (cursor === needle.length) {
        const span = i - first + 1;
        const gap = span - needle.length;
        if (gap > Math.max(6, needle.length * 3)) return null;
        return Math.max(120, 320 - gap * 15 - Math.min(first, 40));
      }
    }
  }
  return null;
}

function scoreToken(
  token: string,
  compactToken: string,
  primaryFields: string[],
  otherFields: string[],
): number | null {
  let best: number | null = null;
  const keep = (score: number) => {
    if (best == null || score > best) best = score;
  };

  for (const field of primaryFields) {
    const norm = normalizeSearchText(field);
    const comp = compactSearchText(field);
    if (!norm) continue;
    if (norm === token || (compactToken && comp === compactToken)) {
      keep(1000);
    } else if (norm.startsWith(token) || (compactToken && comp.startsWith(compactToken))) {
      keep(820);
    } else if (norm.includes(token) || (compactToken && comp.includes(compactToken))) {
      keep(620);
    } else if (compactToken) {
      const sub = subsequenceScore(compactToken, comp);
      if (sub != null) keep(sub + 80);
    }
  }

  for (const field of otherFields) {
    const norm = normalizeSearchText(field);
    const comp = compactSearchText(field);
    if (!norm) continue;
    if (norm === token || (compactToken && comp === compactToken)) {
      keep(780);
    } else if (norm.startsWith(token) || (compactToken && comp.startsWith(compactToken))) {
      keep(660);
    } else if (norm.includes(token) || (compactToken && comp.includes(compactToken))) {
      keep(500);
    } else if (compactToken) {
      const sub = subsequenceScore(compactToken, comp);
      if (sub != null) keep(sub);
    }
  }

  return best;
}

export function fuzzyMatchScore(
  query: string | null | undefined,
  fields: readonly (string | number | null | undefined)[],
  primaryCount = 1,
): number | null {
  const normalizedQuery = normalizeSearchText(query);
  if (!normalizedQuery) return 0;
  const tokens = normalizedQuery.split(" ").filter(Boolean);
  if (tokens.length === 0) return 0;

  const cleaned = fields
    .map((field) => (field == null ? "" : String(field)))
    .filter(Boolean);
  if (cleaned.length === 0) return null;

  const splitIndex = Math.max(0, primaryCount);
  const primary = cleaned.slice(0, splitIndex);
  const others = cleaned.slice(splitIndex);

  let total = 0;
  for (const token of tokens) {
    const score = scoreToken(token, compactSearchText(token), primary, others);
    if (score == null) return null;
    total += score;
  }
  return total;
}

export function fuzzyMatch(
  query: string | null | undefined,
  ...fields: (string | number | null | undefined)[]
): boolean {
  return fuzzyMatchScore(query, fields, 1) !== null;
}

/** 计算文本中需要高亮的字符区间（支持多词连续匹配与模糊子序列匹配）。 */
export function fuzzyHighlightRanges(text: string, query: string): [number, number][] {
  const normalizedQuery = normalizeSearchText(query);
  if (!text || !normalizedQuery) return [];
  const lower = text.toLowerCase();
  const tokens = normalizedQuery.split(" ").filter(Boolean);
  const ranges: [number, number][] = [];

  for (const token of tokens) {
    const exactIndex = lower.indexOf(token);
    if (exactIndex >= 0) {
      ranges.push([exactIndex, exactIndex + token.length]);
      continue;
    }
    const compact = compactSearchText(token);
    if (compact.length >= 2) {
      let cursor = 0;
      const matchedPositions: number[] = [];
      for (let i = 0; i < lower.length && cursor < compact.length; i += 1) {
        if (lower[i] === compact[cursor]) {
          matchedPositions.push(i);
          cursor += 1;
        }
      }
      if (cursor === compact.length && matchedPositions.length > 0) {
        const span = matchedPositions[matchedPositions.length - 1] - matchedPositions[0] + 1;
        if (span - compact.length <= Math.max(6, compact.length * 3)) {
          for (const pos of matchedPositions) {
            ranges.push([pos, pos + 1]);
          }
        }
      }
    }
  }

  if (ranges.length === 0) return [];
  ranges.sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  const merged: [number, number][] = [ranges[0]];
  for (let i = 1; i < ranges.length; i += 1) {
    const prev = merged[merged.length - 1];
    const curr = ranges[i];
    if (curr[0] <= prev[1]) {
      prev[1] = Math.max(prev[1], curr[1]);
    } else {
      merged.push(curr);
    }
  }
  return merged;
}
