from __future__ import annotations

import unittest

from tools.backfill_unified_market_data_from_legacy import BackfillStats, merge_stats, render_stats


class MarketDataBackfillScriptTests(unittest.TestCase):
    def test_merge_stats_sums_backfill_counters(self) -> None:
        merged = merge_stats(
            [
                BackfillStats(scopes=1, legacy_rows=10, aliases_touched=1, series_touched=2, bars_touched=10),
                BackfillStats(scopes=2, legacy_rows=30, aliases_touched=2, series_touched=3, bars_touched=24),
            ]
        )

        self.assertEqual(merged.scopes, 3)
        self.assertEqual(merged.legacy_rows, 40)
        self.assertEqual(merged.aliases_touched, 3)
        self.assertEqual(merged.series_touched, 5)
        self.assertEqual(merged.bars_touched, 34)

    def test_render_stats_marks_dry_run(self) -> None:
        text = render_stats(BackfillStats(scopes=2, legacy_rows=12), dry_run=True)

        self.assertIn("DRY-RUN", text)
        self.assertIn("scopes=2", text)
        self.assertIn("legacy_rows=12", text)


if __name__ == "__main__":
    unittest.main()
