"""行情数据域外部适配器（数据源对接）。

- :mod:`.yahoo`：Yahoo Finance 拉取、限流、复权、intraday 周期判断等。
- :mod:`.market_universe`：Yahoo screener 拉取与流动性过滤，
- :mod:`.eastmoney_universe`：东方财富沪深北普通 A 股码表拉取，
  被 :mod:`strategy_studio.domains.market_data.universe_service` 编排。
"""

from strategy_studio.domains.market_data.adapters.yahoo import (
    INTRADAY_INTERVALS,
    YahooDownloadError,
    download_price_bars,
    is_intraday_interval,
    search_symbols,
)

__all__ = [
    "INTRADAY_INTERVALS",
    "YahooDownloadError",
    "download_price_bars",
    "is_intraday_interval",
    "search_symbols",
]
