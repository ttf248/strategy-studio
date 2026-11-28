from __future__ import annotations

import unittest
from datetime import UTC, date, datetime
from types import SimpleNamespace
from unittest.mock import patch

from strategy_studio.domains.market_data.download_window import _build_yahoo_download_window
from strategy_studio.domains.watermarks.service import (
    current_processing_business_date,
    list_already_processed_entities,
    success_date_for_business_date,
)


class SyncFullRefreshWindowTests(unittest.TestCase):
    """覆盖 Yahoo 同步的全量可用窗口。"""

    def test_daily_uses_max_period_when_local_data_exists(self) -> None:
        window = _build_yahoo_download_window(
            interval="1d",
            last_local_bar_time=datetime(2026, 6, 8),
            requested_period=None,
            force=False,
            now=datetime(2026, 6, 10, tzinfo=UTC),
        )

        self.assertEqual(window.mode, "full_period")
        self.assertEqual(window.period, "max")
        self.assertIsNone(window.start_date)
        self.assertEqual(window.overlap_days, 0)

    def test_15m_uses_full_yahoo_window_period(self) -> None:
        window = _build_yahoo_download_window(
            interval="15m",
            last_local_bar_time=datetime(2026, 6, 9, 10, 30),
            requested_period="60d",
            force=False,
            now=datetime(2026, 6, 10, 12, 0, tzinfo=UTC),
        )

        self.assertEqual(window.mode, "full_period")
        self.assertEqual(window.period, "60d")
        self.assertIsNone(window.start_date)
        self.assertEqual(window.overlap_days, 0)

    def test_1m_uses_full_yahoo_window_even_when_local_gap_is_old(self) -> None:
        window = _build_yahoo_download_window(
            interval="1m",
            last_local_bar_time=datetime(2026, 5, 20, 10, 30),
            requested_period="7d",
            force=False,
            now=datetime(2026, 6, 10, 12, 0, tzinfo=UTC),
        )

        self.assertEqual(window.mode, "full_period")
        self.assertEqual(window.period, "7d")
        self.assertIsNone(window.start_date)
        self.assertEqual(window.fallback_reason, "")

    def test_force_uses_same_full_period_window(self) -> None:
        window = _build_yahoo_download_window(
            interval="15m",
            last_local_bar_time=datetime(2026, 6, 9, 10, 30),
            requested_period="60d",
            force=True,
            now=datetime(2026, 6, 10, 12, 0, tzinfo=UTC),
        )

        self.assertEqual(window.mode, "full_period")
        self.assertEqual(window.period, "60d")
        self.assertIsNone(window.start_date)

    def test_daily_uses_action_lookback_window_when_schema_and_audit_are_current(self) -> None:
        window = _build_yahoo_download_window(
            interval="1d",
            last_local_bar_time=datetime(2026, 6, 10),
            requested_period=None,
            force=False,
            daily_overlap_days=5,
            daily_action_lookback_days=45,
            daily_audit_interval_days=31,
            daily_schema_current=True,
            last_full_audit_at=datetime(2026, 6, 1, tzinfo=UTC),
            now=datetime(2026, 6, 10, tzinfo=UTC),
        )

        self.assertEqual(window.mode, "incremental_actions")
        self.assertEqual(window.start_date, "2026-04-26")
        self.assertEqual(window.overlap_days, 45)

    def test_old_daily_schema_forces_full_history_despite_recent_audit(self) -> None:
        window = _build_yahoo_download_window(
            interval="1d",
            last_local_bar_time=datetime(2026, 6, 10),
            requested_period=None,
            force=False,
            daily_schema_current=False,
            last_full_audit_at=datetime(2026, 6, 9, tzinfo=UTC),
            now=datetime(2026, 6, 10, tzinfo=UTC),
        )
        self.assertEqual(window.mode, "full_period")
        self.assertEqual(window.period, "max")
        self.assertIsNone(window.start_date)


class ProcessingWatermarkDateTests(unittest.TestCase):
    """覆盖同步处理水位的业务日期口径。"""

    def test_friday_success_date_covers_weekend(self) -> None:
        self.assertEqual(success_date_for_business_date(date(2026, 6, 26)), date(2026, 6, 28))

    def test_processing_business_date_uses_scheduler_timezone(self) -> None:
        business_date = current_processing_business_date(datetime(2026, 6, 25, 18, 30, tzinfo=UTC))

        self.assertEqual(business_date, date(2026, 6, 26))

    def test_processed_entities_require_matching_summary_when_provided(self) -> None:
        rows = {
            "SPY": SimpleNamespace(success_date=date(2026, 6, 26), summary_json={"runtime_config_hash": "new"}),
            "QQQ": SimpleNamespace(success_date=date(2026, 6, 26), summary_json={"runtime_config_hash": "old"}),
        }

        with patch("strategy_studio.domains.watermarks.service.list_processing_watermarks", return_value=rows):
            processed = list_already_processed_entities(
                object(),  # type: ignore[arg-type]
                domain="market_data",
                process_key="pipeline",
                entity_keys=["SPY", "QQQ"],
                summary_matches={"runtime_config_hash": "new"},
                now=datetime(2026, 6, 25, 18, 30, tzinfo=UTC),
            )

        self.assertEqual(processed, {"SPY"})


if __name__ == "__main__":
    unittest.main()
