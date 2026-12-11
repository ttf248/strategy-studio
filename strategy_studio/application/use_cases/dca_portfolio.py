"""多标的组合定投应用用例。"""

from __future__ import annotations

from datetime import date
from typing import Sequence

from strategy_studio.domains.dca.engine import DcaSettings
from strategy_studio.domains.dca.portfolio import PortfolioAssetInput, PortfolioDcaSettings, run_portfolio_dca
from strategy_studio.persistence.repositories.market_data import get_active_market_data_series_for_symbol
from strategy_studio.persistence.repositories.smart_dca import load_dca_prices
from strategy_studio.persistence.session import open_session


def run_portfolio_dca_backtest(
    *,
    allocations: Sequence[tuple[str, float]],
    settings: PortfolioDcaSettings,
) -> dict[str, object]:
    probe_settings = DcaSettings(
        start_date=settings.start_date,
        end_date=settings.end_date,
        frequency=settings.frequency,
        weekdays=settings.weekdays,
        month_day=settings.month_day,
    )
    asset_inputs: list[PortfolioAssetInput] = []
    with open_session() as session:
        for raw_symbol, weight in allocations:
            symbol = raw_symbol.strip().upper()
            series = get_active_market_data_series_for_symbol(session, symbol=symbol, interval="1d")
            if series is None:
                raise ValueError(f"{symbol} 缺少本地日线行情，请先同步行情后再纳入组合定投。")
            prices = load_dca_prices(session, symbol, probe_settings)
            asset_inputs.append(PortfolioAssetInput(
                symbol=symbol,
                weight=weight,
                prices=prices["target"],
                corporate_actions=prices["corporate_actions"],
                currency=str(prices.get("currency") or ""),
                name=series.instrument.name or symbol,
            ))
    return run_portfolio_dca(asset_inputs, settings)
