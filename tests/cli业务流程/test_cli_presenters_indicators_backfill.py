"""_presenters.format_indicators_backfill_lines 单测。

把 ``handle_indicators_backfill`` 内的 inline print 收敛到 presenter：

- 单行汇总 ``symbol / interval / series_id / indicator_count / rows_upserted / status``；
- 字段缺失走 ``payload.get(...)`` 缺省。
"""

from __future__ import annotations

import unittest


class FormatIndicatorsBackfillLinesTests(unittest.TestCase):
    def test_renders_summary(self) -> None:
        from strategy_studio.cli._presenters import format_indicators_backfill_lines

        payload = {
            "series_id": 42,
            "indicator_count": 3,
            "rows_upserted": 128,
            "status": "succeeded",
        }
        args = {"symbol": "AAPL", "interval": "1d"}

        lines = format_indicators_backfill_lines(payload, symbol="aapl", interval="1d")

        joined = "\n".join(lines)
        self.assertIn("指标回填完成：", joined)
        self.assertIn("symbol=AAPL interval=1d", joined)
        self.assertIn("series_id=42 indicators=3 rows_upserted=128 status=succeeded", joined)

    def test_handles_missing_keys(self) -> None:
        from strategy_studio.cli._presenters import format_indicators_backfill_lines

        lines = format_indicators_backfill_lines({}, symbol="x", interval="1m")

        joined = "\n".join(lines)
        self.assertIn("series_id=None", joined)
        self.assertIn("rows_upserted=None status=None", joined)


if __name__ == "__main__":
    unittest.main()
