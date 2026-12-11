from __future__ import annotations

from datetime import datetime
import unittest

from tools.compare_market_data_tables import ScopeSummary, compare_scope_summaries, render_markdown


class MarketDataCompareScriptTests(unittest.TestCase):
    def test_compare_scope_summaries_reports_count_and_tail_diffs(self) -> None:
        legacy = {
            ("SPY", "1d"): ScopeSummary(
                symbol="SPY",
                interval="1d",
                row_count=10,
                first_bar_time=datetime(2026, 1, 1),
                last_bar_time=datetime(2026, 1, 10),
            )
        }
        unified = {
            ("SPY", "1d"): ScopeSummary(
                symbol="SPY",
                interval="1d",
                row_count=9,
                first_bar_time=datetime(2026, 1, 1),
                last_bar_time=datetime(2026, 1, 9),
            )
        }

        diffs = compare_scope_summaries(legacy, unified)

        self.assertEqual([item.issue for item in diffs], ["row_count", "last_bar_time"])
        report = render_markdown(diffs)
        self.assertIn("| SPY | 1d | row_count | 10 | 9 |", report)

    def test_compare_scope_summaries_reports_ambiguous_unified_series(self) -> None:
        legacy = {
            ("SPY", "1d"): ScopeSummary("SPY", "1d", 10, datetime(2026, 1, 1), datetime(2026, 1, 10))
        }
        unified = {
            ("SPY", "1d"): ScopeSummary("SPY", "1d", 10, datetime(2026, 1, 1), datetime(2026, 1, 10), series_count=2)
        }

        diffs = compare_scope_summaries(legacy, unified)

        self.assertEqual(len(diffs), 1)
        self.assertEqual(diffs[0].issue, "unified_ambiguous")


if __name__ == "__main__":
    unittest.main()
