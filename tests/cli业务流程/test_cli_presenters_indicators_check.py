"""_presenters.format_indicators_check_lines 单测。

把 ``handle_indicators_check`` 内的 inline print 收敛到 presenter：

- 单行汇总 ``symbol / interval / bars / status / missing / stale``；
- ``indicators`` 列表逐行 ``- indicator_key: points=... last_bar=... version=...``；
- ``last_bar_time`` 缺位时显示 ``-``。
"""

from __future__ import annotations

import unittest


class FormatIndicatorsCheckLinesTests(unittest.TestCase):
    def test_renders_summary_and_rows(self) -> None:
        from strategy_studio.cli._presenters import format_indicators_check_lines

        payload = {
            "symbol": "AAPL",
            "interval": "1d",
            "bar_count": 250,
            "status": "ok",
            "missing_count": 0,
            "stale_count": 1,
            "indicators": [
                {
                    "indicator_key": "rsi_14",
                    "point_count": 240,
                    "last_bar_time": "2026-07-17T00:00:00Z",
                    "formula_version": "v3",
                },
                {
                    "indicator_key": "macd",
                    "point_count": 200,
                    "last_bar_time": None,
                    "formula_version": "v2",
                },
            ],
        }

        lines = format_indicators_check_lines(payload)

        joined = "\n".join(lines)
        self.assertIn("指标覆盖检查：", joined)
        self.assertIn("symbol=AAPL interval=1d bars=250 status=ok missing=0 stale=1", joined)
        self.assertIn("- rsi_14: points=240 last_bar=2026-07-17T00:00:00Z version=v3", joined)
        self.assertIn("- macd: points=200 last_bar=- version=v2", joined)

    def test_handles_missing_keys(self) -> None:
        from strategy_studio.cli._presenters import format_indicators_check_lines

        lines = format_indicators_check_lines({})

        joined = "\n".join(lines)
        self.assertIn("symbol=None interval=None bars=None", joined)
        self.assertNotIn("- ", joined)


if __name__ == "__main__":
    unittest.main()
