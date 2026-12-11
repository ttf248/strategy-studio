"""application.use_cases.market_data.refresh_market_universe / refresh_all_market_universes 单测。

锁住 CLI ``market-universe-refresh`` 的 use_case 薄包装：

- 单市场 ``refresh_market_universe(market, **kw)`` keyword-only 透传
  ``proxy / max_symbols / force``；
- ``refresh_all_market_universes`` keyword-only 透传；
- 两者都不暴露 ``ttl_days`` / ``create_job_record`` 内部参数。
"""

from __future__ import annotations

import unittest
from unittest.mock import patch


class RefreshMarketUniverseUseCaseTests(unittest.TestCase):
    def test_single_market_delegates_kwargs(self) -> None:
        from strategy_studio.application.use_cases import market_data

        with patch.object(
            market_data,
            "_domain_refresh_market_universe",
            return_value={"market": "cn", "fetched": 50},
        ) as domain_refresh:
            result = market_data.refresh_market_universe(
                market="cn",
                proxy="http://proxy:8080",
                max_symbols=50,
                force=True,
            )

        domain_refresh.assert_called_once_with(
            "cn",
            proxy="http://proxy:8080",
            max_symbols=50,
            force=True,
        )
        self.assertEqual(result, {"market": "cn", "fetched": 50})

    def test_single_market_defaults(self) -> None:
        from strategy_studio.application.use_cases import market_data

        with patch.object(
            market_data,
            "_domain_refresh_market_universe",
            return_value={},
        ) as domain_refresh:
            market_data.refresh_market_universe(market="hk")

        kwargs = domain_refresh.call_args.kwargs
        self.assertIsNone(kwargs["proxy"])
        self.assertEqual(kwargs["max_symbols"], 0)
        self.assertFalse(kwargs["force"])

    def test_all_markets_delegates(self) -> None:
        from strategy_studio.application.use_cases import market_data

        with patch.object(
            market_data,
            "_domain_refresh_all_universes",
            return_value=[{"market": "cn"}, {"market": "us"}],
        ) as domain_refresh_all:
            result = market_data.refresh_all_market_universes(
                proxy=None,
                max_symbols=100,
                force=False,
            )

        domain_refresh_all.assert_called_once_with(
            proxy=None,
            max_symbols=100,
            force=False,
        )
        self.assertEqual(result, [{"market": "cn"}, {"market": "us"}])


if __name__ == "__main__":
    unittest.main()
