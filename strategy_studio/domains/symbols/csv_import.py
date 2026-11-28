from __future__ import annotations

"""Yahoo 富报价 CSV 到合约池成员的解析与代码归一化。"""

import csv
from collections import Counter
from dataclasses import dataclass
from pathlib import Path


_HEADER_ALIASES = {
    "symbol": ("代码", "symbol", "ticker"),
    "name": ("名称", "name"),
    "market": ("市场", "market"),
}


@dataclass(frozen=True, slots=True)
class SymbolPoolCsvParseResult:
    members: tuple[dict[str, object], ...]
    source_row_count: int
    skipped_index_count: int
    skipped_duplicate_count: int
    skipped_unsupported_count: int
    market_counts: dict[str, int]
    converted_symbol_count: int
    skipped_index_samples: tuple[str, ...]
    skipped_duplicate_samples: tuple[str, ...]
    skipped_unsupported_samples: tuple[str, ...]


def parse_symbol_pool_csv(path: str | Path, *, strict: bool = False) -> SymbolPoolCsvParseResult:
    """解析富报价 CSV，输出符合项目 Yahoo 代码约定的合约池成员。"""

    csv_path = Path(path).expanduser().resolve()
    if not csv_path.is_file():
        raise ValueError(f"CSV 文件不存在：{csv_path}")

    with csv_path.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        field_names = list(reader.fieldnames or [])
        symbol_header = _resolve_header(field_names, "symbol")
        if symbol_header is None:
            raise ValueError("CSV 缺少「代码」列（也接受 symbol / ticker）。")
        name_header = _resolve_header(field_names, "name")
        market_header = _resolve_header(field_names, "market")
        source_rows = list(reader)

    members: list[dict[str, object]] = []
    seen_symbols: set[str] = set()
    market_counts: Counter[str] = Counter()
    skipped_indexes: list[str] = []
    skipped_duplicates: list[str] = []
    skipped_unsupported: list[str] = []
    converted_symbol_count = 0

    for row in source_rows:
        source_symbol = str(row.get(symbol_header) or "").strip().upper()
        if not source_symbol:
            skipped_unsupported.append("<empty>")
            continue
        if source_symbol.startswith("."):
            skipped_indexes.append(source_symbol)
            continue

        normalized = normalize_csv_symbol(
            source_symbol,
            market_label=str(row.get(market_header) or "") if market_header else "",
        )
        if normalized is None:
            skipped_unsupported.append(source_symbol)
            continue
        symbol, market_code, exchange = normalized
        if symbol in seen_symbols:
            skipped_duplicates.append(source_symbol)
            continue
        seen_symbols.add(symbol)
        if symbol != source_symbol:
            converted_symbol_count += 1
        name = str(row.get(name_header) or "").strip() if name_header else ""
        members.append(
            {
                "symbol": symbol,
                "source_symbol": source_symbol,
                "name": name or symbol,
                "market_code": market_code,
                "exchange": exchange,
                "rank": len(members) + 1,
            }
        )
        market_counts[market_code] += 1

    if strict and skipped_unsupported:
        samples = ", ".join(skipped_unsupported[:5])
        raise ValueError(
            f"CSV 包含 {len(skipped_unsupported)} 个不支持的代码：{samples}"
        )
    if not members:
        raise ValueError("CSV 没有可导入的合约；指数行和不支持的代码不会进入合约池。")

    return SymbolPoolCsvParseResult(
        members=tuple(members),
        source_row_count=len(source_rows),
        skipped_index_count=len(skipped_indexes),
        skipped_duplicate_count=len(skipped_duplicates),
        skipped_unsupported_count=len(skipped_unsupported),
        market_counts=dict(sorted(market_counts.items())),
        converted_symbol_count=converted_symbol_count,
        skipped_index_samples=tuple(skipped_indexes[:10]),
        skipped_duplicate_samples=tuple(skipped_duplicates[:10]),
        skipped_unsupported_samples=tuple(skipped_unsupported[:10]),
    )


def normalize_csv_symbol(
    source_symbol: str,
    *,
    market_label: str = "",
) -> tuple[str, str, str] | None:
    """把富报价代码转换为项目统一的 Yahoo Finance 代码。"""

    symbol = str(source_symbol or "").strip().upper()
    market = str(market_label or "").strip().lower()
    if not symbol or symbol.startswith("."):
        return None
    if symbol.endswith(".SH"):
        return f"{symbol[:-3]}.SS", "CN", "SH"
    if symbol.endswith(".SS"):
        return symbol, "CN", "SH"
    if symbol.endswith(".SZ"):
        return symbol, "CN", "SZ"
    if symbol.endswith(".BJ"):
        return symbol, "CN", "BJ"
    if symbol.endswith(".HK"):
        code = symbol[:-3]
        if not code.isdigit() or not 0 < int(code) <= 99_999:
            return None
        return f"{int(code):04d}.HK", "HK", "HKEX"
    if symbol.endswith(".US"):
        ticker = symbol[:-3]
        return (ticker, "US", "") if ticker else None
    if symbol.endswith(".JP"):
        ticker = symbol[:-3]
        return (f"{ticker}.T", "JP", "TSE") if ticker else None
    if "." not in symbol and market in {"美股", "us", "usa", "united states"}:
        return symbol, "US", ""
    return None


def _resolve_header(field_names: list[str], field: str) -> str | None:
    aliases = set(_HEADER_ALIASES[field])
    for field_name in field_names:
        if str(field_name or "").strip().lower() in aliases:
            return field_name
    return None
