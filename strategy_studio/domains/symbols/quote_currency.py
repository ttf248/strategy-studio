"""行情币种优先采用数据源元信息；缺失时仅推断已确认的股票/基金柜台。"""

import re


def resolve_quote_currency(symbol: str, recorded: str | None, asset_type: str) -> tuple[str, str]:
    if recorded and recorded.strip():
        return recorded.strip().upper(), "行情元数据"
    symbol = symbol.strip().upper()
    currency = ""
    if re.fullmatch(r"\d{4,5}\.HK", symbol):
        code = int(symbol.split(".")[0])
        if 80000 <= code <= 89999:
            currency = "CNY"
        elif asset_type in ("equity", "stock") or 2800 <= code <= 3199:
            currency = "HKD"
        # 港股基金还有美元柜台；未知柜台不能统一猜成港元。
    elif re.fullmatch(r"\d{6}\.(SS|SZ|BJ)", symbol):
        currency = "USD" if symbol.startswith("900") and symbol.endswith(".SS") else (
            "HKD" if symbol.startswith("200") and symbol.endswith(".SZ") else "CNY")
    elif re.fullmatch(r"[0-9A-Z]{4}\.T", symbol):
        currency = "JPY"
    elif re.fullmatch(r"[A-Z][A-Z0-9]*(?:[.-][A-Z])?", symbol):
        currency = "USD"
    return currency, "证券柜台规则推断" if currency else "币种待确认"
