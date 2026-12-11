"""按市场拉取 Yahoo Finance screener 合约清单。

为"按市场同步"提供真实市场候选池：当前项目内部默认样本池
``nasdaq_100`` 只有 100 个手工维护的 ticker（35 US + 30 HK +
20 CN + 15 JP），远小于美股 / A 股的真实规模；这里走 yfinance 的
``screen()`` + ``EquityQuery`` 按交易所分页拉较大的候选集，再按流动性 /
可交易性过滤并重排，最终截断到 ``MAX_SYMBOLS_PER_MARKET``。

调用方约定：
- 单次调用返回的列表已按"适合研究同步"的优先级排序，而不是原始 screener 顺序；
- 网络 / 限流异常直接抛 ``RuntimeError``，由 service 层决定降级。
"""

from __future__ import annotations

import time

import yfinance as yf
from loguru import logger
from yfinance import EquityQuery
from yfinance.const import _BASE_URL_  # noqa: F401  保留 import 以确保 screener URL 注册

from strategy_studio.core.proxy import resolve_yahoo_proxy

# 市场 → yfinance 交易所代码的映射。
# NMS+NYQ 覆盖 NASDAQ 与 NYSE 两大主板的活跃股票，与 yfinance ``most_actives``
# 内置查询保持一致；ASE/PCX 等是 NYSE American / Pacific，规模有限，本期先
# 不纳入。
MARKET_EXCHANGE_MAP: dict[str, tuple[str, ...]] = {
    "US": ("NMS", "NYQ"),
    "HK": ("HKG",),
    "CN": ("SHH", "SHZ"),
    "JP": ("JPX",),
}

# Yahoo screener 单页硬上限（screener.py:132-136 ValueError 触发线）。
SCREENER_PAGE_SIZE = 250
# 翻页休眠，避免触发 Yahoo 限流。
SCREENER_PAGE_SLEEP_SEC = 2.0
# 单市场最终缓存上限；0 表示不限制，拉取 Yahoo screener 全部结果。
MAX_SYMBOLS_PER_MARKET = 0
# 先多抓一批候选，再做流动性过滤和重排；避免截断偏离真实活跃样本。
MARKET_UNIVERSE_PREFETCH_MULTIPLIER = 3
MIN_PREFETCH_SYMBOLS_PER_MARKET = 3000
MAX_PREFETCH_SYMBOLS_PER_MARKET = 6000
# 过滤明显不适合作为研究底盘的超低价 / 低流动性 / 超小市值标的。
# 各市场交易特征差异大，使用分市场阈值避免误杀活跃标的。
_DEFAULT_LIQUIDITY_THRESHOLDS: dict[str, float] = {
    "min_price": 1.0,
    "min_volume": 100_000,
    "min_dollar_volume": 1_000_000.0,
    "min_market_cap": 100_000_000.0,
}
_MARKET_LIQUIDITY_THRESHOLDS: dict[str, dict[str, float]] = {
    # 港股：过滤 0.3 HKD 以下仙股，保留合理低价股。
    "HK": {"min_price": 0.3, "min_volume": 50_000, "min_dollar_volume": 500_000.0, "min_market_cap": 50_000_000.0},
    # A 股：1 CNY 以下通常为退市风险股，严格过滤。
    "CN": {"min_price": 1.0, "min_volume": 100_000, "min_dollar_volume": 500_000.0, "min_market_cap": 100_000_000.0},
    # 日股：按手交易导致成交量偏低，放宽至 3 万；100 JPY 以下为仙股。
    "JP": {"min_price": 100.0, "min_volume": 30_000, "min_dollar_volume": 300_000.0, "min_market_cap": 30_000_000.0},
}
# 429 / 限流类异常的连续退避节拍（秒）。
RATE_LIMIT_BACKOFF_SEC = (5.0, 10.0, 20.0)


def list_supported_markets() -> tuple[str, ...]:
    """返回 screener 拉取支持的市场代码。"""

    return tuple(MARKET_EXCHANGE_MAP.keys())


def _is_rate_limit_error(exc: BaseException) -> bool:
    text = str(exc or "").lower()
    return (
        "rate limit" in text
        or "too many requests" in text
        or " 429" in text
        or "yahoo limits query" in text
    )


# 限流错误返回给前端的统一文案；提示用户代理出口或稍后重试。
RATE_LIMIT_ERROR_MESSAGE = (
    "Yahoo screener 限流（429）：当前出口 IP 被 Yahoo 临时拦截。"
    "请确认本机代理（默认 http://127.0.0.1:7897）已启动，或稍后重试。"
)


def _build_query_for_exchange(exchange: str) -> EquityQuery:
    """构造"按交易所筛全部 equity"的 screener 查询。

    yfinance 0.2.65 的 ``EquityQuery`` 不允许"无过滤全集"（必须有至少一个
    EQ/IS-IN 条件），所以按调用方传入的交易所列表构造查询：单值用 ``eq``，
    多值用 ``is-in``。合法字段名是 ``exchange``（不是 ``eq_exchange``）。
    """

    return EquityQuery("eq", ["exchange", exchange])


def _build_query_for_exchanges(exchanges: tuple[str, ...]) -> EquityQuery:
    """按多个交易所筛全部 equity（US=NMS+NYQ 等场景）。"""

    if len(exchanges) == 1:
        return _build_query_for_exchange(exchanges[0])
    return EquityQuery("is-in", ["exchange", *exchanges])


def _fetch_page(
    exchanges: tuple[str, ...],
    *,
    offset: int,
    proxy: str | None,
) -> list[dict[str, object]]:
    """拉 screener 单页（最多 250 条），不做重试。"""

    proxy_resolution = resolve_yahoo_proxy(proxy)
    yf.set_config(proxy=proxy_resolution.proxy)
    response = yf.screen(
        query=_build_query_for_exchanges(exchanges),
        offset=offset,
        size=SCREENER_PAGE_SIZE,
    )
    quotes = response.get("quotes") or []
    return list(quotes)


def _to_positive_float(value: object) -> float | None:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed > 0 else None


def _normalize_quote(
    quote: dict[str, object],
    *,
    exchanges: tuple[str, ...],
    order_index: int,
) -> dict[str, object] | None:
    symbol = str(quote.get("symbol") or "").strip().upper()
    if not symbol:
        return None
    exchange = (
        str(quote.get("exchange") or "").strip()
        or (exchanges[0] if len(exchanges) == 1 else ",".join(exchanges))
    )
    effective_volume = max(
        _to_positive_float(quote.get("regularMarketVolume")) or 0.0,
        _to_positive_float(quote.get("averageDailyVolume3Month")) or 0.0,
    ) or None
    price = _to_positive_float(
        quote.get("regularMarketPrice")
        or quote.get("regularMarketPreviousClose")
        or quote.get("postMarketPrice")
        or quote.get("preMarketPrice")
    )
    market_cap = _to_positive_float(quote.get("marketCap"))
    dollar_volume = price * effective_volume if price is not None and effective_volume is not None else None
    quote_type = str(quote.get("quoteType") or "EQUITY").strip().upper() or "EQUITY"
    return {
        "symbol": symbol,
        "name": str(quote.get("longName") or quote.get("shortName") or "").strip(),
        "exchange": exchange,
        "quote_type": quote_type,
        "price": price,
        "effective_volume": effective_volume,
        "market_cap": market_cap,
        "dollar_volume": dollar_volume,
        "order_index": order_index,
    }


def _liquidity_thresholds(market_code: str) -> dict[str, float]:
    """返回指定市场的流动性过滤阈值，未配置的市场使用默认值。"""
    return _MARKET_LIQUIDITY_THRESHOLDS.get(market_code, _DEFAULT_LIQUIDITY_THRESHOLDS)


def _is_liquidity_candidate(entry: dict[str, object], *, market_code: str = "US") -> bool:
    thresholds = _liquidity_thresholds(market_code)
    quote_type = str(entry.get("quote_type") or "EQUITY").strip().upper()
    if quote_type and quote_type != "EQUITY":
        return False
    price = _to_positive_float(entry.get("price"))
    if price is not None and price < thresholds["min_price"]:
        return False
    volume = _to_positive_float(entry.get("effective_volume"))
    if volume is not None and volume < thresholds["min_volume"]:
        return False
    market_cap = _to_positive_float(entry.get("market_cap"))
    if market_cap is not None and market_cap < thresholds["min_market_cap"]:
        return False
    dollar_volume = _to_positive_float(entry.get("dollar_volume"))
    if dollar_volume is not None and dollar_volume < thresholds["min_dollar_volume"]:
        return False
    return True


def _score_liquidity_candidate(entry: dict[str, object]) -> tuple[int, float, float, float, int]:
    dollar_volume = _to_positive_float(entry.get("dollar_volume")) or 0.0
    market_cap = _to_positive_float(entry.get("market_cap")) or 0.0
    volume = _to_positive_float(entry.get("effective_volume")) or 0.0
    price = _to_positive_float(entry.get("price")) or 0.0
    has_liquidity_metrics = int(dollar_volume > 0 or market_cap > 0 or volume > 0 or price > 0)
    order_index = int(entry.get("order_index") or 0)
    return (has_liquidity_metrics, dollar_volume, market_cap, volume, -order_index)


def _prefetch_symbol_cap(max_symbols: int) -> int:
    """预取上限：0 表示不限制，返回 0 让调用方跳过截断判断。"""
    target = max(0, int(max_symbols))
    if target == 0:
        return 0
    if target < SCREENER_PAGE_SIZE:
        return target
    return min(
        MAX_PREFETCH_SYMBOLS_PER_MARKET,
        max(target * MARKET_UNIVERSE_PREFETCH_MULTIPLIER, MIN_PREFETCH_SYMBOLS_PER_MARKET),
    )


def _rank_market_universe_candidates(
    aggregate: list[dict[str, object]],
    *,
    max_symbols: int,
    market_code: str = "US",
) -> list[dict[str, object]]:
    eligible = [entry for entry in aggregate if _is_liquidity_candidate(entry, market_code=market_code)]
    fallback = aggregate if not eligible else eligible
    ranked = sorted(fallback, key=_score_liquidity_candidate, reverse=True)
    # max_symbols=0 表示不限制，返回全部排序结果。
    cap = max(0, int(max_symbols))
    selected = ranked if cap == 0 else ranked[:cap]
    result: list[dict[str, object]] = []
    for index, entry in enumerate(selected):
        result.append(
            {
                "symbol": str(entry.get("symbol") or "").strip().upper(),
                "name": str(entry.get("name") or "").strip(),
                "exchange": str(entry.get("exchange") or "").strip(),
                "quote_type": str(entry.get("quote_type") or "EQUITY").strip().upper() or "EQUITY",
                "rank": index,
            }
        )
    return result


def fetch_market_universe(
    market_code: str,
    proxy: str | None = None,
    *,
    max_symbols: int = MAX_SYMBOLS_PER_MARKET,
) -> list[dict[str, object]]:
    """按市场拉 screener 全集，按 rank 升序返回，symbol 去重。

    - 不传 ``market_code`` 或不支持的 code 直接抛 ``ValueError``；
    - 单市场在 ``max_symbols`` 处截断，避免 Yahoo 全部权益页无限翻；
    - 同一 symbol 在多个交易所出现时保留第一次命中（按交易所遍历顺序）。
    """

    normalized = str(market_code or "").strip().upper()
    if normalized not in MARKET_EXCHANGE_MAP:
        raise ValueError(
            f"暂不支持的市场代码：{market_code}，支持 {list(MARKET_EXCHANGE_MAP.keys())}"
        )
    cap = max(0, int(max_symbols))
    raw_cap = _prefetch_symbol_cap(cap)
    exchanges = MARKET_EXCHANGE_MAP[normalized]

    aggregate: list[dict[str, object]] = []
    seen: set[str] = set()
    offset = 0
    while True:
        # raw_cap=0 表示不限制，持续翻页直到 Yahoo 返回空页。
        if raw_cap > 0 and len(aggregate) >= raw_cap:
            break
        try:
            page = _fetch_page_with_backoff(exchanges, offset=offset, proxy=proxy)
        except RuntimeError:
            # ``_fetch_page_with_backoff`` 内部已经把限流类错误归一为
            # "连续限流..."，原样透传以便上层走指数退避 + UI 提示。
            raise
        except Exception as exc:  # noqa: BLE001 - yfinance 异常类型多
            logger.warning(
                "Yahoo screener 拉取失败：market={} exchanges={} offset={} err={}",
                normalized,
                list(exchanges),
                offset,
                exc,
            )
            # 限流类异常给前端一条可读的中文提示，避免直接透传英文 Rate limited。
            if _is_rate_limit_error(exc):
                raise RuntimeError(RATE_LIMIT_ERROR_MESSAGE) from exc
            raise RuntimeError(
                f"Yahoo screener 拉取失败：{normalized} @ offset={offset}：{exc}"
            ) from exc

        if not page:
            break

        for quote in page:
            if raw_cap > 0 and len(aggregate) >= raw_cap:
                break
            normalized_quote = _normalize_quote(
                quote,
                exchanges=exchanges,
                order_index=len(aggregate),
            )
            if not normalized_quote:
                continue
            symbol = str(normalized_quote.get("symbol") or "").strip().upper()
            if symbol in seen:
                continue
            seen.add(symbol)
            aggregate.append(normalized_quote)

        if len(page) < SCREENER_PAGE_SIZE:
            break
        offset += SCREENER_PAGE_SIZE
        if len(aggregate) < raw_cap:
            time.sleep(SCREENER_PAGE_SLEEP_SEC)

    ranked = _rank_market_universe_candidates(aggregate, max_symbols=cap, market_code=normalized)

    logger.info(
        "Yahoo screener 拉取完成：market={} exchanges={} raw_count={} selected_count={} raw_cap={} final_cap={}",
        normalized,
        list(exchanges),
        len(aggregate),
        len(ranked),
        raw_cap,
        cap,
    )
    return ranked


def _fetch_page_with_backoff(
    exchanges: tuple[str, ...],
    *,
    offset: int,
    proxy: str | None,
) -> list[dict[str, object]]:
    """单页拉取，按 RATE_LIMIT_BACKOFF_SEC 退避 3 次后仍失败抛 RuntimeError。"""

    last_exc: BaseException | None = None
    for backoff in (0.0, *RATE_LIMIT_BACKOFF_SEC):
        if backoff:
            time.sleep(backoff)
        try:
            return _fetch_page(exchanges, offset=offset, proxy=proxy)
        except Exception as exc:  # noqa: BLE001 - yfinance 异常类型多
            last_exc = exc
            if not _is_rate_limit_error(exc):
                raise
            logger.warning(
                "Yahoo screener 触发限流：exchanges={} offset={} backoff={}s err={}",
                list(exchanges),
                offset,
                backoff,
                exc,
            )
    raise RuntimeError(
        f"{RATE_LIMIT_ERROR_MESSAGE} 已连续退避 {sum(RATE_LIMIT_BACKOFF_SEC):.0f}s 仍失败：{last_exc}"
    ) from last_exc
