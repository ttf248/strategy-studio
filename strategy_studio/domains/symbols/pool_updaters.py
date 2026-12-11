from __future__ import annotations

"""CLI 合约池在线更新器。"""

from datetime import date
from html.parser import HTMLParser
from typing import Any

import requests

from strategy_studio.domains.symbols.service import load_symbol_pool_snapshot
from strategy_studio.persistence.repositories.symbol_pools import replace_symbol_pool_from_payload
from strategy_studio.persistence.session import managed_session


EASTMONEY_INDEX_TYPES = {
    "csi_300": {
        "type": "1",
        "name": "沪深 300 指数成分股",
        "description": "沪深 300 指数成分股，代码为 Yahoo Finance A 股格式。",
        "source_url": "https://datacenter-web.eastmoney.com/api/data/v1/get?reportName=RPT_INDEX_TS_COMPONENT",
        "expected_min_count": 250,
    },
    "sse_50": {
        "type": "2",
        "name": "上证 50 指数成分股",
        "description": "上证 50 指数成分股，代码为 Yahoo Finance A 股格式。",
        "source_url": "https://datacenter-web.eastmoney.com/api/data/v1/get?reportName=RPT_INDEX_TS_COMPONENT",
        "expected_min_count": 45,
    },
    "star_50": {
        "type": "4",
        "name": "科创 50 指数成分股",
        "description": "上证科创板 50 成份指数成分股，代码为 Yahoo Finance A 股格式。",
        "source_url": "https://datacenter-web.eastmoney.com/api/data/v1/get?reportName=RPT_INDEX_TS_COMPONENT",
        "expected_min_count": 45,
    },
    "csi_a500": {
        "type": "6",
        "name": "中证 A500 指数成分股",
        "description": "中证 A500 指数成分股，代码为 Yahoo Finance A 股格式。",
        "source_url": "https://datacenter-web.eastmoney.com/api/data/v1/get?reportName=RPT_INDEX_TS_COMPONENT",
        "expected_min_count": 450,
    },
}

SINA_INDEX_POOLS = {
    "chi_next_50": {
        "index_code": "399673",
        "name": "创业板 50 指数成分股",
        "description": "创业板 50 指数成分股，代码为 Yahoo Finance A 股格式。",
        "source_url": "https://vip.stock.finance.sina.com.cn/corp/go.php/vII_NewestComponent/indexid/399673.phtml",
        "expected_min_count": 45,
        "index_provider": "CNINDEX",
        "source_name": "新浪财经指数最新成分页",
    },
}

SUPPORTED_POOL_UPDATE_KEYS = ("csi_300", "sse_50", "star_50", "csi_a500", "chi_next_50", "hstech")


def update_symbol_pool(pool_key: str) -> dict[str, object]:
    """按 pool_key 更新托管合约池。"""

    normalized_key = str(pool_key or "").strip().lower()
    if normalized_key in EASTMONEY_INDEX_TYPES:
        pool_payload = _fetch_eastmoney_index_pool(normalized_key)
        source_mode = "online"
    elif normalized_key in SINA_INDEX_POOLS:
        pool_payload = _fetch_sina_index_pool(normalized_key)
        source_mode = "online"
    elif normalized_key == "hstech":
        pool_payload, source_mode = _fetch_hstech_pool()
    else:
        raise ValueError(f"暂不支持更新合约池：{pool_key}。可选：{', '.join(SUPPORTED_POOL_UPDATE_KEYS)}")

    with managed_session() as session:
        result = replace_symbol_pool_from_payload(session, pool_payload)
        session.commit()
    return {
        **result,
        "pool_name": pool_payload["name"],
        "source_date": pool_payload.get("source_date") or "",
        "source_mode": source_mode,
        "source_url": pool_payload.get("source_url") or "",
    }


def _fetch_eastmoney_index_pool(pool_key: str) -> dict[str, object]:
    spec = EASTMONEY_INDEX_TYPES[pool_key]
    rows = _fetch_eastmoney_rows(str(spec["type"]))
    expected_min_count = int(spec["expected_min_count"])
    if len(rows) < expected_min_count:
        raise RuntimeError(f"东方财富返回 {pool_key} 成分数量异常：{len(rows)} < {expected_min_count}")
    members = []
    for rank, row in enumerate(rows, start=1):
        secucode = str(row.get("SECUCODE") or "").strip().upper()
        if not secucode:
            continue
        yahoo_symbol = _eastmoney_secucode_to_yahoo_symbol(secucode)
        exchange = "SH" if secucode.endswith(".SH") else "SZ" if secucode.endswith(".SZ") else ""
        members.append(
            {
                "symbol": yahoo_symbol,
                "source_symbol": secucode,
                "name": _repair_eastmoney_text(row.get("SECURITY_NAME_ABBR")) or secucode,
                "market_code": "CN",
                "exchange": exchange,
                "rank": rank,
            }
        )
    source_date = _source_date_from_rows(rows)
    return {
        "pool_key": pool_key,
        "name": spec["name"],
        "description": spec["description"],
        "market_code": "CN",
        "index_provider": "Eastmoney",
        "source_name": "东方财富指数成分数据中心",
        "source_url": spec["source_url"],
        "source_date": source_date,
        "members": members,
    }


def _fetch_eastmoney_rows(index_type: str) -> list[dict[str, Any]]:
    url = "https://datacenter-web.eastmoney.com/api/data/v1/get"
    response = requests.get(
        url,
        params={
            "sortColumns": "SECURITY_CODE",
            "sortTypes": "1",
            "pageSize": "500",
            "pageNumber": "1",
            "reportName": "RPT_INDEX_TS_COMPONENT",
            "columns": "SECUCODE,TYPE,SECURITY_CODE,SECURITY_NAME_ABBR,MAXTRADEDATE,WEIGHT",
            "filter": f'(TYPE="{index_type}")',
        },
        headers={"User-Agent": "Mozilla/5.0", "Referer": "https://data.eastmoney.com/"},
        timeout=30,
    )
    response.raise_for_status()
    payload = response.json()
    if not payload.get("success"):
        raise RuntimeError(f"东方财富成分接口返回失败：{payload.get('message') or payload.get('code')}")
    return list((payload.get("result") or {}).get("data") or [])


def _eastmoney_secucode_to_yahoo_symbol(secucode: str) -> str:
    """把东方财富 A 股代码转换为 Yahoo Finance 代码。

    东方财富返回上海市场为 ``.SH``，Yahoo Finance 使用 ``.SS``；深圳市场
    两边都使用 ``.SZ``。如果遇到未知后缀，保留原值，让后续错误暴露。
    """

    normalized = str(secucode or "").strip().upper()
    if normalized.endswith(".SH"):
        return f"{normalized[:-3]}.SS"
    return normalized


class _SinaComponentTableParser(HTMLParser):
    """解析新浪指数成分页里的简单 HTML 表格。"""

    def __init__(self) -> None:
        super().__init__()
        self._in_cell = False
        self._cell_parts: list[str] = []
        self._current_row: list[str] = []
        self.rows: list[list[str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() in {"td", "th"}:
            self._in_cell = True
            self._cell_parts = []

    def handle_data(self, data: str) -> None:
        if self._in_cell:
            text = data.strip()
            if text:
                self._cell_parts.append(text)

    def handle_endtag(self, tag: str) -> None:
        normalized_tag = tag.lower()
        if normalized_tag in {"td", "th"} and self._in_cell:
            value = _repair_eastmoney_text("".join(self._cell_parts))
            if value:
                self._current_row.append(value)
            self._cell_parts = []
            self._in_cell = False
        elif normalized_tag == "tr":
            if self._current_row:
                self.rows.append(self._current_row)
            self._current_row = []


def _fetch_sina_index_pool(pool_key: str) -> dict[str, object]:
    spec = SINA_INDEX_POOLS[pool_key]
    response = requests.get(
        str(spec["source_url"]),
        headers={"User-Agent": "Mozilla/5.0", "Referer": "https://vip.stock.finance.sina.com.cn/"},
        timeout=30,
    )
    response.raise_for_status()
    response.encoding = response.apparent_encoding or response.encoding or "gbk"
    parser = _SinaComponentTableParser()
    parser.feed(response.text)

    members: list[dict[str, object]] = []
    source_dates: list[str] = []
    for row in parser.rows:
        if len(row) < 2:
            continue
        stock_code = str(row[0]).strip()
        if not stock_code.isdigit() or len(stock_code) != 6:
            continue
        source_date = str(row[2]).strip() if len(row) >= 3 else ""
        if source_date:
            source_dates.append(source_date[:10])
        members.append(
            {
                "symbol": _a_share_code_to_yahoo_symbol(stock_code),
                "source_symbol": f"{stock_code}.SZ",
                "name": row[1],
                "market_code": "CN",
                "exchange": "SZ",
                "rank": len(members) + 1,
            }
        )
    expected_min_count = int(spec["expected_min_count"])
    if len(members) < expected_min_count:
        raise RuntimeError(f"新浪财经返回 {pool_key} 成分数量异常：{len(members)} < {expected_min_count}")
    return {
        "pool_key": pool_key,
        "name": spec["name"],
        "description": spec["description"],
        "market_code": "CN",
        "index_provider": spec["index_provider"],
        "source_name": spec["source_name"],
        "source_url": spec["source_url"],
        "source_date": max(source_dates) if source_dates else date.today().isoformat(),
        "members": members,
    }


def _a_share_code_to_yahoo_symbol(stock_code: str) -> str:
    normalized = str(stock_code or "").strip()
    if normalized.startswith(("5", "6", "9")):
        return f"{normalized}.SS"
    return f"{normalized}.SZ"


def _fetch_hstech_pool() -> tuple[dict[str, object], str]:
    try:
        payload = _fetch_hstech_from_hsi()
        if len(payload.get("members") or []) >= 20:
            return payload, "online"
    except Exception:
        pass
    return _pool_from_snapshot("hstech"), "snapshot_fallback"


def _fetch_hstech_from_hsi() -> dict[str, object]:
    url = "https://www.hsi.com.hk/api/wsit-hsil-hiip-ea-public-proxy/v1/dataretrieval/e/constituents/v1"
    response = requests.get(
        url,
        params={"language": "eng", "indexCode": "23100-0"},
        headers={"User-Agent": "Mozilla/5.0", "Referer": "https://www.hsi.com.hk/eng/indexes/all-indexes/hstech"},
        timeout=30,
    )
    response.raise_for_status()
    data = (response.json().get("data") or {}).get("indexConstituents") or []
    members = []
    for rank, item in enumerate(data, start=1):
        code = str(item.get("constituentCode") or item.get("stockCode") or "").strip()
        if not code:
            continue
        members.append(
            {
                "symbol": f"{code.zfill(4)}.HK",
                "source_symbol": code.zfill(4),
                "name": str(item.get("constituentName") or item.get("name") or code).strip(),
                "market_code": "HK",
                "exchange": "HKEX",
                "rank": rank,
            }
        )
    return {
        "pool_key": "hstech",
        "name": "恒生科技指数成分股",
        "description": "恒生科技指数成分股，代码为 Yahoo Finance 港股格式。",
        "market_code": "HK",
        "index_provider": "Hang Seng Indexes",
        "source_name": "Hang Seng Indexes constituents API",
        "source_url": url,
        "source_date": date.today().isoformat(),
        "members": members,
    }


def _pool_from_snapshot(pool_key: str) -> dict[str, object]:
    snapshot = load_symbol_pool_snapshot()
    for pool in snapshot.get("pools") or []:
        if isinstance(pool, dict) and str(pool.get("pool_key") or "") == pool_key:
            return dict(pool)
    raise RuntimeError(f"仓库快照缺少合约池：{pool_key}")


def _repair_eastmoney_text(value: object) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    try:
        return text.encode("latin1").decode("gbk")
    except Exception:
        return text


def _source_date_from_rows(rows: list[dict[str, Any]]) -> str:
    for row in rows:
        raw = str(row.get("MAXTRADEDATE") or "").strip()
        if raw:
            return raw[:10]
    return date.today().isoformat()
