"""统一股票代码、中文、英文模糊搜索与跨语种别名匹配。"""

from __future__ import annotations

import re
import unicodedata
from typing import Iterable

_SEPARATOR_RE = re.compile(r"[\s._\-/·・,，()（）\[\]【】]+")
_WHITESPACE_RE = re.compile(r"\s+")

# 常见跨语种标的词典：每条为 (代码/前缀集合, 别名列表)，用于本地模糊检索与远程联想跨语种补全。
CROSS_LANGUAGE_ALIAS_GROUPS: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...] = (
    (("AAPL",), ("苹果", "apple")),
    (("MSFT",), ("微软", "microsoft")),
    (("NVDA",), ("英伟达", "辉达", "nvidia")),
    (("TSLA",), ("特斯拉", "tesla")),
    (("GOOG", "GOOGL"), ("谷歌", "字母表", "google", "alphabet")),
    (("AMZN",), ("亚马逊", "amazon")),
    (("META",), ("脸书", "元宇宙", "meta", "facebook")),
    (("NFLX",), ("奈飞", "网飞", "netflix")),
    (("AMD",), ("超威", "超微", "amd")),
    (("INTC",), ("英特尔", "intel")),
    (("TSM", "2330.TW"), ("台积电", "tsmc", "taiwan semiconductor")),
    (("AVGO",), ("博通", "broadcom")),
    (("QCOM",), ("高通", "qualcomm")),
    (("ORCL",), ("甲骨文", "oracle")),
    (("BRK-B", "BRK.B", "BRK-A"), ("伯克希尔", "巴菲特", "berkshire")),
    (("SPY", "VOO", "IVV", "^GSPC"), ("标普500", "标普", "sp500", "s&p500", "s&p 500")),
    (("QQQ", "QQQM", "^NDX", "^IXIC"), ("纳斯达克100", "纳斯达克", "纳指", "nasdaq", "nasdaq100")),
    (("DIA", "^DJI"), ("道琼斯", "道指", "dow jones")),
    (("IWM", "^RUT"), ("罗素2000", "russell")),
    (("GLD", "IAU", "518880.SS"), ("黄金", "黄金etf", "gold")),
    (("TLT",), ("美债", "20年美债", "treasury")),
    (("0700.HK", "TCEHY"), ("腾讯", "腾讯控股", "tencent")),
    (("9988.HK", "BABA"), ("阿里", "阿里巴巴", "alibaba")),
    (("1810.HK",), ("小米", "小米集团", "xiaomi")),
    (("3690.HK",), ("美团", "meituan")),
    (("9618.HK", "JD"), ("京东", "jd.com", "jingdong")),
    (("PDD",), ("拼多多", "pinduoduo", "temu")),
    (("9888.HK", "BIDU"), ("百度", "baidu")),
    (("9999.HK", "NTES"), ("网易", "netease")),
    (("1211.HK", "002594.SZ"), ("比亚迪", "byd")),
    (("9866.HK", "NIO"), ("蔚来", "nio")),
    (("9868.HK", "XPEV"), ("小鹏", "xpeng")),
    (("2015.HK", "LI"), ("理想", "理想汽车", "li auto")),
    (("0981.HK", "688981.SS"), ("中芯国际", "中芯", "smic")),
    (("3033.HK", "513180.SS", "513130.SS", "^HSTECH"), ("恒生科技", "恒科", "hstech", "hang seng tech")),
    (("2800.HK", "^HSI"), ("恒生指数", "盈富基金", "恒指", "hsi", "hang seng")),
    (("510300.SS", "159919.SZ", "000300.SS"), ("沪深300", "csi300", "csi 300", "hs300", "huatai")),
    (("510500.SS", "159922.SZ", "000905.SS"), ("中证500", "csi500", "csi 500", "zz500")),
    (("510050.SS", "000016.SS"), ("上证50", "sse50", "sz50")),
    (("159915.SZ", "399006.SZ"), ("创业板", "创业板etf", "chinext")),
    (("588000.SS", "000688.SS"), ("科创50", "科创板", "star50", "star 50")),
    (("512050.SS", "159338.SZ"), ("中证a500", "a500", "csi a500")),
    (("600519.SS",), ("贵州茅台", "茅台", "moutai", "maotai")),
    (("300750.SZ",), ("宁德时代", "宁王", "catl")),
    (("601318.SS", "2318.HK"), ("中国平安", "平安", "ping an")),
    (("600036.SS", "3968.HK"), ("招商银行", "招行", "cmb")),
    (("601138.SS",), ("工业富联", "foxconn industrial")),
    (("002475.SZ",), ("立讯精密", "luxshare")),
)

_SYMBOL_ALIAS_MAP: dict[str, tuple[str, ...]] = {}
for _symbols, _aliases in CROSS_LANGUAGE_ALIAS_GROUPS:
    for _sym in _symbols:
        _SYMBOL_ALIAS_MAP[_sym.upper()] = _aliases


def normalize_search_text(text: str | None) -> str:
    """全角转半角、小写化、折叠空白。"""
    if not text:
        return ""
    normalized = unicodedata.normalize("NFKC", str(text)).lower().strip()
    return _WHITESPACE_RE.sub(" ", normalized)


def compact_search_text(text: str | None) -> str:
    """移除常见分隔符与空白，便于忽略标点匹配代码或名称。"""
    normalized = normalize_search_text(text)
    if not normalized:
        return ""
    return _SEPARATOR_RE.sub("", normalized)


def enrich_instrument_aliases(
    symbol: str | None,
    name: str | None = None,
    extra_aliases: Iterable[str | None] = (),
) -> tuple[str, ...]:
    """合并数据源别名与跨语种常用别名，去重保序。"""
    normalized_symbol = str(symbol or "").strip().upper()
    seen: set[str] = set()
    result: list[str] = []

    def add(value: str | None) -> None:
        cleaned = str(value or "").strip()
        if not cleaned:
            return
        key = normalize_search_text(cleaned)
        if key and key not in seen:
            seen.add(key)
            result.append(cleaned)

    for alias in extra_aliases:
        add(alias)
    if normalized_symbol in _SYMBOL_ALIAS_MAP:
        for alias in _SYMBOL_ALIAS_MAP[normalized_symbol]:
            add(alias)
    # 若名称命中某跨语种组，也补齐对应英文/中文别名
    compact_name = compact_search_text(name)
    if compact_name:
        for _, aliases in CROSS_LANGUAGE_ALIAS_GROUPS:
            if any(compact_search_text(alias) in compact_name for alias in aliases if len(compact_search_text(alias)) >= 2):
                for alias in aliases:
                    add(alias)
    return tuple(result)


def expand_remote_lookup_queries(query: str) -> list[str]:
    """把中文/别名查询扩展为适合 Yahoo Finance 的英文或代码查询词。"""
    compact_query = compact_search_text(query)
    if not compact_query:
        return []
    expanded: list[str] = []
    seen: set[str] = {compact_query}
    for symbols, aliases in CROSS_LANGUAGE_ALIAS_GROUPS:
        matched = any(
            compact_query == compact_search_text(alias)
            or (len(compact_query) >= 2 and (compact_query in compact_search_text(alias) or compact_search_text(alias) in compact_query))
            for alias in aliases
            if compact_search_text(alias)
        )
        if not matched:
            continue
        candidates = [*symbols[:1], *(alias for alias in aliases if alias.isascii())]
        for candidate in candidates:
            key = compact_search_text(candidate)
            if key and key not in seen:
                seen.add(key)
                expanded.append(candidate)
                break
        if len(expanded) >= 3:
            break
    return expanded


def _subsequence_score(needle: str, haystack: str) -> int | None:
    """有序字符子序列模糊匹配；仅对长度 >= 2 的词启用，按紧凑度打分。"""
    if len(needle) < 2 or len(needle) > len(haystack):
        return None
    first = -1
    cursor = 0
    for index, ch in enumerate(haystack):
        if ch == needle[cursor]:
            if first < 0:
                first = index
            cursor += 1
            if cursor == len(needle):
                span = index - first + 1
                gap = span - len(needle)
                # 跨度过大的稀疏巧合过滤掉，避免长英文里随机拼出几个字母误匹配。
                if gap > max(6, len(needle) * 3):
                    return None
                return max(120, 320 - gap * 15 - min(first, 40))
    return None


def _score_token(token: str, compact_token: str, primary_fields: tuple[str, ...], other_fields: tuple[str, ...]) -> int | None:
    best: int | None = None

    def keep(score: int) -> None:
        nonlocal best
        if best is None or score > best:
            best = score

    for field in primary_fields:
        norm = normalize_search_text(field)
        comp = compact_search_text(field)
        if not norm:
            continue
        if norm == token or (compact_token and comp == compact_token):
            keep(1000)
        elif norm.startswith(token) or (compact_token and comp.startswith(compact_token)):
            keep(820)
        elif token in norm or (compact_token and compact_token in comp):
            keep(620)
        elif compact_token:
            sub = _subsequence_score(compact_token, comp)
            if sub is not None:
                keep(sub + 80)

    for field in other_fields:
        norm = normalize_search_text(field)
        comp = compact_search_text(field)
        if not norm:
            continue
        if norm == token or (compact_token and comp == compact_token):
            keep(780)
        elif norm.startswith(token) or (compact_token and comp.startswith(compact_token)):
            keep(660)
        elif token in norm or (compact_token and compact_token in comp):
            keep(500)
        elif compact_token:
            sub = _subsequence_score(compact_token, comp)
            if sub is not None:
                keep(sub)

    return best


def fuzzy_match_score(
    query: str | None,
    *fields: str | None,
    primary_count: int = 1,
) -> int | None:
    """对多字段执行支持代码/中文/英文/多词/子序列的模糊匹配并打分。

    - 未命中返回 None；
    - 空查询返回 0；
    - primary_count 指定前 N 个字段为主标识字段（如股票代码），命中时权重更高。
    """
    normalized_query = normalize_search_text(query)
    if not normalized_query:
        return 0
    tokens = [token for token in normalized_query.split(" ") if token]
    if not tokens:
        return 0
    cleaned_fields = tuple(str(field) for field in fields if field)
    if not cleaned_fields:
        return None
    primary = cleaned_fields[:max(0, primary_count)]
    others = cleaned_fields[max(0, primary_count):]

    total = 0
    for token in tokens:
        score = _score_token(token, compact_search_text(token), primary, others)
        if score is None:
            return None
        total += score
    return total
