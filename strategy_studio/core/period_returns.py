"""复权持有收益的统一口径；收益用百分数，超额用百分点，不依赖服务层。"""

from datetime import date
from decimal import Decimal, InvalidOperation
from math import isfinite


def period_return(
    symbol: str, endpoints: list[tuple[date, object]],
    *, required_dates: tuple[date, date] | None = None,
) -> dict[str, object]:
    result: dict[str, object] = {
        "symbol": symbol, "price_basis": "adj_close", "first_bar_date": None,
        "last_bar_date": None, "start_price": None, "end_price": None,
        "return_pct": None, "status": "unavailable", "reason": f"区间没有 {symbol} 日线。",
    }
    if not endpoints:
        return result
    first_date, first_value = endpoints[0]
    last_date, last_value = endpoints[-1]
    result.update(first_bar_date=first_date.isoformat(), last_bar_date=last_date.isoformat())
    if required_dates and (first_date, last_date) != required_dates:
        result["reason"] = "基准缺少对应起止交易日的日线，无法计算同期超额。"
        return result
    try:
        first, last = Decimal(str(first_value)), Decimal(str(last_value))
        if not first.is_finite() or not last.is_finite() or first <= 0 or last <= 0:
            raise ValueError("区间首尾日线缺少有效复权收盘价。")
        value = float((last / first - 1) * 100)
        if not isfinite(value):
            raise ValueError("区间收益超出可靠数值范围。")
    except (InvalidOperation, ValueError) as exc:
        result["reason"] = str(exc) if isinstance(exc, ValueError) else "区间首尾日线缺少有效复权收盘价。"
        return result
    result.update(status="ok", reason=None, start_price=float(first), end_price=float(last), return_pct=value)
    return result
