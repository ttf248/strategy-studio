"""application.use_cases.market_data.sync_market_data 单测。

锁住 CLI ``sync-now`` 的 use_case 薄包装：

- keyword-only 入参，全部传给 ``domains.market_data.sync.sync_market_data``；
- ``batch_rounds`` 默认 1（与 CLI 一致）；
- 调用顺序：必传 symbol / interval / proxy 必须落到 domain。
"""

from __future__ import annotations

import unittest
from unittest.mock import patch


class SyncMarketDataUseCaseTests(unittest.TestCase):
    def test_keyword_only_and_delegates(self) -> None:
        from strategy_studio.application.use_cases import market_data

        with patch.object(
            market_data,
            "_domain_sync_market_data",
            return_value={"status": "ok", "rows": 3},
        ) as domain_sync:
            result = market_data.sync_market_data(
                symbol="AAPL",
                interval="1d",
                proxy="http://proxy:8080",
                period="5y",
                provider="yahoo",
                mode="pipeline",
                force=True,
                limit=100,
                batch_rounds=1,
                symbol_set=None,
            )

        domain_sync.assert_called_once_with(
            symbol="AAPL",
            interval="1d",
            proxy="http://proxy:8080",
            period="5y",
            provider="yahoo",
            mode="pipeline",
            vipdoc_path=None,
            force=True,
            limit=100,
            batch_rounds=1,
            symbol_set=None,
        )
        self.assertEqual(result, {"status": "ok", "rows": 3})

    def test_defaults_match_cli(self) -> None:
        from strategy_studio.application.use_cases import market_data

        with patch.object(
            market_data,
            "_domain_sync_market_data",
            return_value={"status": "ok"},
        ) as domain_sync:
            market_data.sync_market_data(
                symbol="AAPL",
                interval="1d",
                proxy=None,
            )

        kwargs = domain_sync.call_args.kwargs
        self.assertEqual(kwargs["provider"], "yahoo")
        self.assertEqual(kwargs["mode"], "single")
        self.assertEqual(kwargs["batch_rounds"], 1)
        self.assertFalse(kwargs["force"])
        self.assertIsNone(kwargs["limit"])
        self.assertIsNone(kwargs["vipdoc_path"])
        self.assertIsNone(kwargs["symbol_set"])


if __name__ == "__main__":
    unittest.main()
