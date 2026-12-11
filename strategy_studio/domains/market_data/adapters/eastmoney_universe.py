"""东方财富码表适配器（A 股 + 港股主板）。"""

from __future__ import annotations

from collections.abc import Iterable
import time

import requests

# ``push2`` 在部分代理出口会稳定返回 502；同源的 delay 入口更适合分页码表。
EASTMONEY_CLIST_URL = "https://push2delay.eastmoney.com/api/qt/clist/get"
EASTMONEY_PAGE_SIZE = 100
EASTMONEY_HEADERS = {"Referer": "https://quote.eastmoney.com/", "User-Agent": "Mozilla/5.0"}
EASTMONEY_RETRY_DELAYS_SECONDS = (1.0, 2.0, 4.0)
EASTMONEY_PAGE_PAUSE_SECONDS = 0.15
# 沪市主板、科创板、深市主板、创业板、北交所普通股。
CN_A_SHARE_BOARD_FILTERS = ("m:1+t:2", "m:1+t:23", "m:0+t:6", "m:0+t:80", "m:0+t:81+s:2048")
# HK 主板：m:128+t:3 实测可用，约 2614 条几乎全中文名；
# HK 创业板 m:124+t:2 在东财接口上稳定返回 data: null，不支持。
HK_MAIN_BOARD_FILTER = "m:128+t:3"


def _yahoo_symbol(code: str, board_filter: str) -> tuple[str, str] | None:
    normalized = str(code or "").strip()
    if not normalized.isdigit() or len(normalized) != 6:
        return None
    if board_filter.startswith("m:1"):
        return f"{normalized}.SS", "SH"
    if "t:81" in board_filter:
        return f"{normalized}.BJ", "BJ"
    return f"{normalized}.SZ", "SZ"


def _yahoo_symbol_for_hk(code: str) -> str | None:
    """HK 主板 f12 是 5 位数字代码（含前导 0），转成 Yahoo 代码时去掉前导 0。

    项目内部 HK 符号约定（instruments、symbol_pools_snapshot、Yahoo 同步历史）
    都是无前导 0 的 4 位形式（如 ``0700.HK``）。东方财富 ``f12`` 返回
    ``00700``，直接拼 ``.HK`` 会得到 ``00700.HK``，与既有 instruments /
    symbol_pools 对不上，propagation 也无效。这里去掉前导 0、保留 4 位数字，
    与 Yahoo screener / yfinance Ticker 接受的格式一致。
    """

    normalized = str(code or "").strip()
    if not normalized.isdigit() or len(normalized) != 5:
        return None
    compact = normalized[1:] if normalized.startswith("0") else normalized
    return f"{compact}.HK"


def _listing_status_from_market_cap(value: object) -> str:
    """按东方财富列表的总市值字段推断 Yahoo 可下载状态。"""

    try:
        return "active" if float(value) > 0 else "delisted"
    except (TypeError, ValueError):
        return "delisted"


def _iter_board_rows(
    board_filter: str,
    *,
    proxy: str | None = None,
    session=requests,
) -> Iterable[dict[str, object]]:
    # 东方财富直连可用时不复用 Yahoo 的默认代理，避免代理出口带来的 502 / 长尾超时；
    # 只有任务明确给出 proxy 时才走代理。
    normalized_proxy = str(proxy or "").strip()
    proxies = {"http": normalized_proxy, "https": normalized_proxy} if normalized_proxy else None
    page = 1
    while True:
        payload: dict[str, object] | None = None
        last_error: BaseException | None = None
        for retry_index, delay in enumerate(EASTMONEY_RETRY_DELAYS_SECONDS):
            try:
                response = session.get(
                    EASTMONEY_CLIST_URL,
                    params={"pn": page, "pz": EASTMONEY_PAGE_SIZE, "po": 1, "np": 1,
                            "ut": "bd1d9ddb04089700cf9c27f6f7426281", "fltt": 2, "invt": 2,
                            "fid": "f3", "fs": board_filter, "fields": "f12,f13,f14,f20"},
                    headers=EASTMONEY_HEADERS,
                    proxies=proxies,
                    timeout=30,
                )
                response.raise_for_status()
                candidate = response.json()
                if not isinstance(candidate, dict):
                    raise ValueError("响应不是对象")
                payload = candidate
                break
            except (requests.RequestException, ValueError) as exc:
                last_error = exc
                if retry_index < len(EASTMONEY_RETRY_DELAYS_SECONDS) - 1:
                    time.sleep(delay)
        if payload is None:
            raise RuntimeError(f"东方财富码表拉取失败（{board_filter} 第 {page} 页）：{last_error}") from last_error
        data = payload.get("data") if isinstance(payload, dict) else None
        rows = data.get("diff") if isinstance(data, dict) else None
        if not isinstance(rows, list):
            raise RuntimeError(f"东方财富码表响应格式异常（{board_filter} 第 {page} 页）。")
        if not rows:
            return
        yield from (row for row in rows if isinstance(row, dict))
        total = int(data.get("total") or 0)
        if len(rows) < EASTMONEY_PAGE_SIZE or page * EASTMONEY_PAGE_SIZE >= total:
            return
        page += 1
        time.sleep(EASTMONEY_PAGE_PAUSE_SECONDS)


def fetch_cn_a_share_universe(
    *,
    max_symbols: int = 0,
    proxy: str | None = None,
    session=requests,
) -> list[dict[str, object]]:
    """返回沪深北普通 A 股的 Yahoo ticker 清单及可下载状态。

    东方财富的批量列表没有官方的上市状态字段。对仍出现在板块列表、但
    ``f20``（总市值）缺失的代码，Yahoo 不提供日 K 线；将其标为
    ``delisted``，保留在码表中供审计，但不作为市场行情下载目标。
    """

    cap = max(0, int(max_symbols or 0))
    entries: list[dict[str, object]] = []
    seen: set[str] = set()
    for board_filter in CN_A_SHARE_BOARD_FILTERS:
        for row in _iter_board_rows(board_filter, proxy=proxy, session=session):
            resolved = _yahoo_symbol(str(row.get("f12") or ""), board_filter)
            if resolved is None:
                continue
            symbol, exchange = resolved
            if symbol in seen:
                continue
            seen.add(symbol)
            entries.append(
                {
                    "symbol": symbol,
                    "name": str(row.get("f14") or "").strip(),
                    "exchange": exchange,
                    "quote_type": "EQUITY",
                    "listing_status": _listing_status_from_market_cap(row.get("f20")),
                    "rank": len(entries),
                    "source": "eastmoney",
                }
            )
            if cap and len(entries) >= cap:
                return entries
    return entries


def fetch_hk_main_board_universe(
    *,
    max_symbols: int = 0,
    proxy: str | None = None,
    session=requests,
) -> list[dict[str, object]]:
    """返回港交所主板正股的 Yahoo ticker 清单。

    数据源：东方财富 clist ``m:128+t:3``，约 2614 条，名字字段（f14）几乎全中文。
    转换规则：f12 是 5 位数字代码（含前导 0），去掉前导 0 后拼 ``.HK`` 后缀
    即与既有 instruments / 符号池 / Yahoo 历史同步一致的 Yahoo 代码
    （如 ``00700`` -> ``0700.HK``）。

    HK 主板列表相对干净：f20（总市值）始终存在，无法直接借此判定 delisted；
    退市股票会被东财从 clist 移除，因此这里统一标 ``active``。若后续发现
    Yahoo 侧无法下载某些条目，再考虑用名字缺失 / 代码格式做兜底。
    """

    cap = max(0, int(max_symbols or 0))
    entries: list[dict[str, object]] = []
    seen: set[str] = set()
    for row in _iter_board_rows(HK_MAIN_BOARD_FILTER, proxy=proxy, session=session):
        symbol = _yahoo_symbol_for_hk(str(row.get("f12") or ""))
        if symbol is None:
            continue
        if symbol in seen:
            continue
        seen.add(symbol)
        entries.append(
            {
                "symbol": symbol,
                "name": str(row.get("f14") or "").strip(),
                "exchange": "HK",
                "quote_type": "EQUITY",
                "listing_status": "active",
                "rank": len(entries),
                "source": "eastmoney",
            }
        )
        if cap and len(entries) >= cap:
            return entries
    return entries
