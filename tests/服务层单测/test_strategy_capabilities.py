from __future__ import annotations

import unittest

from strategy_studio.domains.strategies.service import list_strategy_capabilities


class StrategyCapabilitiesTests(unittest.TestCase):
    def test_strategy_capabilities_expose_ui_supported_intervals(self) -> None:
        payload = list_strategy_capabilities()
        capabilities = {str(item["strategy_kind"]): item for item in payload}

        self.assertEqual(capabilities["grid"]["supported_intervals"], ["1d", "15m", "1m"])
        self.assertEqual(capabilities["grid"]["default_interval"], "15m")
        self.assertEqual(capabilities["grid"]["interval_mode"], "multi")

        self.assertEqual(capabilities["dca"]["supported_intervals"], ["1d"])
        self.assertEqual(capabilities["dca"]["default_interval"], "1d")
        self.assertEqual(capabilities["dca"]["interval_mode"], "single")

        self.assertEqual(capabilities["minute_rebound"]["supported_intervals"], ["15m", "1m"])
        self.assertEqual(capabilities["minute_rebound"]["default_interval"], "15m")
        self.assertEqual(capabilities["minute_rebound"]["interval_mode"], "intraday_family")

        self.assertEqual(capabilities["minute_index_grid_retrace"]["supported_intervals"], ["1m"])
        self.assertEqual(capabilities["minute_index_grid_retrace"]["default_interval"], "1m")
        self.assertEqual(capabilities["minute_index_grid_retrace"]["interval_mode"], "single")


if __name__ == "__main__":
    unittest.main()
