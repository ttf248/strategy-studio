"""市场代码归类与标识规范化。"""


def _normalized_text(value: object) -> str:
    return str(value or "").strip()


def _normalized_upper(value: object) -> str:
    return _normalized_text(value).upper()


def _normalized_lower(value: object) -> str:
    return _normalized_text(value).lower()


def infer_market_code(exchange: object, symbol: object) -> str:
    normalized_exchange = _normalized_upper(exchange)
    if normalized_exchange in {"US", "HK", "SH", "SZ", "BJ", "CN"}:
        return normalized_exchange
    # Yahoo 日股后缀为 ".T"，统一归入 "JP" 市场代码，
    # 与 sync.py 的 _normalize_sync_market 保持一致。
    if normalized_exchange == "T":
        return "JP"
    normalized_symbol = _normalized_upper(symbol)
    if "." not in normalized_symbol:
        return "US" if normalized_symbol else ""
    suffix = normalized_symbol.rsplit(".", maxsplit=1)[-1]
    if suffix in {"HK", "SH", "SZ", "BJ", "US"}:
        return suffix
    if suffix == "T":
        return "JP"
    return suffix or "US"
