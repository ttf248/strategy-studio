"""定投买入数量规则；普通整股/整手委托，不使用券商碎股服务。"""

from dataclasses import asdict, dataclass
import re

import requests

from .market_rules import resolve_lot_size_rule


@dataclass(frozen=True)
class BuyOrderRule:
    market: str
    minimum_quantity: int
    quantity_step: int
    maximum_quantity: int | None
    source: str
    source_url: str

    def __post_init__(self) -> None:
        if self.minimum_quantity < 1 or self.quantity_step < 1:
            raise ValueError("委托最小数量和递增单位必须为正整数。")
        if self.maximum_quantity is not None and self.maximum_quantity < self.minimum_quantity:
            raise ValueError("委托数量上限不能小于最小数量。")

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


def resolve_buy_order_rule(symbol: str, asset_type: str) -> BuyOrderRule:
    symbol = symbol.strip().upper()
    if asset_type not in ("equity", "stock", "etf", "fund") or symbol.startswith("^"):
        raise ValueError("定投整股委托仅支持股票和场内基金，当前品种不支持。")
    if re.fullmatch(r"\d{4,5}\.HK", symbol):
        try:
            lot = resolve_lot_size_rule(symbol)
        except (ValueError, requests.RequestException) as exc:
            raise ValueError("无法确认港股每手股数，请稍后重试；不使用猜测手数计算。") from exc
        return BuyOrderRule("HK", lot.lot_size, lot.lot_size, lot.lot_size * 3000,
                            lot.source, "https://www.hkex.com.hk/services/trading/securities/overview/trading-mechanism?sc_lang=en")
    if re.fullmatch(r"\d{6}\.(SS|SZ)", symbol):
        if symbol.startswith(("688", "689")) and symbol.endswith(".SS"):
            return BuyOrderRule("CN", 200, 1, 100_000, "科创板限价买入：200 股起，1 股递增",
                                "https://edu.sse.com.cn/tib/poster/c/10608218/files/9e648d342c9847c1a10be219c0850178.pdf")
        if symbol.endswith(".SZ") and symbol.startswith(("300", "301")):
            return BuyOrderRule("CN", 100, 100, 300_000, "创业板限价买入：100 股整数倍",
                                "https://www.szse.cn/www/lawrules/rule/stock/t20260424_620190.html")
        # 债券、指数等代码不套用股票/基金的整手规则。
        if not (symbol.startswith(("600", "601", "603", "605", "900", "5")) and symbol.endswith(".SS")
                or symbol.startswith(("000", "001", "002", "003", "200", "15", "16", "18")) and symbol.endswith(".SZ")):
            raise ValueError(f"尚未确认 {symbol} 的股票或场内基金买入规则。")
        return BuyOrderRule("CN", 100, 100, 1_000_000, "沪深股票 / 场内基金：100 股（份）整数倍",
                            "https://english.sse.com.cn/start/trading/mechanism/")
    if re.fullmatch(r"\d{6}\.BJ", symbol):
        return BuyOrderRule("BJ", 100, 1, 1_000_000, "北交所：100 股起，1 股递增",
                            "https://www.bse.cn/jygl_list/200028217.html")
    if re.fullmatch(r"[A-Z][A-Z0-9]*(?:[.-][A-Z])?", symbol):
        return BuyOrderRule("US", 1, 1, None, "美股普通整股委托：1 股起，不启用券商碎股",
                            "https://www.investor.gov/introduction-investing/general-resources/news-alerts/alerts-bulletins/investor-bulletins/fractional-share-investing-buying-slice-instead-whole-share")
    if re.fullmatch(r"[0-9A-Z]{4}\.T", symbol) and asset_type in ("equity", "stock"):
        return BuyOrderRule("JP", 100, 100, None, "日本普通股票：100 股整数倍（现行规则）",
                            "https://www.jpx.co.jp/english/equities/trading/domestic/03.html")
    raise ValueError(f"尚未确认 {symbol} 的最小买入数量，暂不模拟。")
