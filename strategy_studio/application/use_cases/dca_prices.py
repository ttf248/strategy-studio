from __future__ import annotations

'定投研究共用行情加载与输入验证。'

from strategy_studio.domains.dca.engine import DcaSettings, resolve_base_quantity
from strategy_studio.domains.symbols.buy_order_rules import resolve_buy_order_rule
from strategy_studio.persistence.repositories.smart_dca import load_dca_prices
from strategy_studio.persistence.session import open_session

def load_research_prices(symbol: str, settings: DcaSettings) -> tuple[str, dict[str, object]]:
    symbol = symbol.strip().upper()
    if not symbol:
        raise ValueError("请选择定投标的。")
    with open_session() as session:
        prices = load_dca_prices(session, symbol, settings)
    resolve_base_quantity(settings, resolve_buy_order_rule(symbol, prices["asset_type"]))
    return symbol, prices
