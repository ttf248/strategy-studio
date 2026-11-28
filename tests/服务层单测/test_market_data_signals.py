from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pandas as pd
from fastapi.testclient import TestClient
from sqlalchemy.dialects import postgresql

from strategy_studio.domains.market_data.derivatives import (
    DERIVATIVE_RECALCULATION_JOB_TYPE,
    calculate_derivative_payload_for_series,
    enqueue_derivative_recalculation,
    recalculate_all_derivatives_for_series,
    validate_incremental_derivative_capabilities,
)
from strategy_studio.domains.market_data.runtime_config import MarketDataRuntimeConfig
from strategy_studio.domains.signals.service import DEFAULT_SIGNAL_KEYS, fetch_signal_batch, recalculate_default_signals_for_series
from strategy_studio.domains.signals.query_cache import list_signal_definitions
from strategy_studio.domains.signals.calculation import _build_binary_signal_segments, calculate_bollinger_reversion_signal, calculate_composite_daily_signal, calculate_ema_cross_signal, calculate_filtered_ema_cross_signal, calculate_oscillation_filtered_ema_cross_signal, calculate_trend_filtered_ema_cross_signal, calculate_merla_trend_sma_signal, calculate_macd_cross_signal, calculate_signal_payload, normalize_signal_parameters
from strategy_studio.persistence.repositories import signals as signal_repository
from strategy_studio.persistence.repositories.signals import purge_default_signal_history
from strategy_studio.persistence.repositories.signals import upsert_signal_payload
from strategy_studio.domains.indicators.catalog import parameter_hash
from strategy_studio.api.app import create_app


def _signal_frame(values: list[float], volumes: list[float] | None = None) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "Date": pd.Timestamp("2026-01-01") + pd.Timedelta(days=index),
                "Open": value,
                "High": value + 1,
                "Low": value - 1,
                "Close": value,
                "Volume": volumes[index] if volumes is not None else 1000 + index,
            }
            for index, value in enumerate(values)
        ]
    )


def _series_values(payload: dict[str, object], field: str) -> list[float]:
    series = next(item for item in payload["series"] if item["field"] == field)
    return [point["value"] for point in series["points"] if point["value"] is not None]


class _ExecuteCaptureSession:
    def __init__(self, rowcounts: list[int]) -> None:
        self.rowcounts = list(rowcounts)
        self.statements: list[object] = []

    def execute(self, statement: object, params: dict[str, object] | None = None) -> object:
        self.statements.append(statement)
        sql_text = str(statement)
        if "FROM pg_sequences" in sql_text:
            return SimpleNamespace(mappings=lambda: SimpleNamespace(one_or_none=lambda: {"last_value": 100, "max_value": 2147483647}))
        if 'MAX("id")' in sql_text:
            return SimpleNamespace(scalar_one=lambda: 90)
        return SimpleNamespace(rowcount=self.rowcounts.pop(0))


class MarketDataSignalTests(unittest.TestCase):
    def test_signal_upsert_batches_use_larger_safe_default(self) -> None:
        rows = [{"series_id": index, "bar_time": index} for index in range(5001)]

        batches = list(signal_repository._iter_batches(rows))

        self.assertEqual([len(batch) for batch in batches], [5000, 1])

    def test_signal_upsert_batches_respect_postgres_parameter_limit(self) -> None:
        wide_row = {f"column_{index}": index for index in range(100)}
        rows = [wide_row.copy() for _ in range(700)]

        batches = list(signal_repository._iter_batches(rows, batch_size=5000))

        self.assertEqual([len(batch) for batch in batches], [650, 50])

    def test_segment_extremes_use_same_adjusted_price_basis_as_entry(self) -> None:
        """复权入场价不能与原始 High/Low 混算，否则公司行动会放大浮盈。"""

        frame = pd.DataFrame(
            [
                {
                    "Date": pd.Timestamp("2026-01-01"),
                    "Open": 995.0,
                    "High": 1200.0,
                    "Low": 990.0,
                    "Close": 1000.0,
                    "AdjClose": 100.0,
                    "state": "bullish",
                },
                {
                    "Date": pd.Timestamp("2026-01-02"),
                    "Open": 1005.0,
                    "High": 1020.0,
                    "Low": 1000.0,
                    "Close": 1000.0,
                    "AdjClose": 101.0,
                    "state": "bullish",
                },
            ]
        )

        segment = _build_binary_signal_segments(
            frame,
            value_fields=(),
            price_field="AdjClose",
        )[0]

        # 第二根 K 线复权 High = 1020 * (101 / 1000) = 103.02。
        self.assertAlmostEqual(segment["max_gain"], 0.0302, places=6)
        self.assertLess(segment["max_gain"], 0.1)

    def test_short_segment_extremes_follow_position_direction(self) -> None:
        frame = pd.DataFrame(
            [
                {
                    "Date": pd.Timestamp("2026-01-01"),
                    "Open": 100.0,
                    "High": 100.0,
                    "Low": 100.0,
                    "Close": 100.0,
                    "state": "bearish",
                },
                {
                    "Date": pd.Timestamp("2026-01-02"),
                    "Open": 100.0,
                    "High": 105.0,
                    "Low": 90.0,
                    "Close": 95.0,
                    "state": "bearish",
                },
            ]
        )

        segment = _build_binary_signal_segments(
            frame,
            value_fields=(),
            include_short_segments=True,
        )[0]

        self.assertAlmostEqual(segment["max_gain"], 0.10)
        self.assertAlmostEqual(segment["max_drawdown"], -0.05)

    def test_signal_catalog_contains_default_daily_signals(self) -> None:
        catalog = list_signal_definitions()
        keys = {item["key"] for item in catalog}

        self.assertTrue(
            {
                "ema_cross_20_100",
                "ema_cross_20_100_trend_filtered",
                "ema_cross_20_100_oscillation_filtered",
                "ema_cross_20_100_filtered",
                "ema_cross_20_100_fast_rising_filtered",
                "merla_trend_sma_6_13",
                "macd_cross_12_26_9",
                "rsi_reversal_14",
                "bollinger_reversion_20_2",
                "donchian_breakout_20",
                "volume_breakout_20",
                "composite_daily_signal",
            }.issubset(keys)
        )
        ema_cross = next(item for item in catalog if item["key"] == "ema_cross_20_100")
        self.assertEqual(ema_cross["supported_intervals"], ["1d"])
        self.assertEqual(ema_cross["event_types"], ["golden_cross", "death_cross"])
        composite = next(item for item in catalog if item["key"] == "composite_daily_signal")
        self.assertEqual(composite["category"], "composite")
        self.assertEqual(composite["event_types"], ["composite_buy", "composite_sell"])
        merla = next(item for item in catalog if item["key"] == "merla_trend_sma_6_13")
        self.assertEqual(merla["default_parameters"], {"fast_window": 6, "slow_window": 13})
        self.assertEqual(merla["event_types"], ["merla_trend_up", "merla_trend_down"])
        for item in catalog:
            for field in ("logic_summary", "algorithm_basis", "usage_notes", "risk_notes", "reference_notes"):
                self.assertIsInstance(item[field], str)
                self.assertGreater(len(item[field]), 10)

    def test_default_signal_keys_cover_kline_chart_presets(self) -> None:
        # 单合约 K 线页只展示后端落库信号；这里约束前端可选信号必须在默认派生范围内。
        self.assertTrue(
            {
                "ema_cross_20_100",
                "ema_cross_20_100_trend_filtered",
                "ema_cross_20_100_oscillation_filtered",
                "ema_cross_20_100_filtered",
                "ema_cross_20_100_fast_rising_filtered",
                "merla_trend_sma_6_13",
                "macd_cross_12_26_9",
                "rsi_reversal_14",
                "bollinger_reversion_20_2",
                "donchian_breakout_20",
                "volume_breakout_20",
                "composite_daily_signal",
            }.issubset(set(DEFAULT_SIGNAL_KEYS))
        )

    def test_ema_cross_generates_buy_and_sell_events(self) -> None:
        # 先下跌再强劲上涨，最后回落，确保 EMA20/EMA100 发生上穿和下穿。
        values = [120 - index * 0.5 for index in range(120)]
        values += [60 + index * 1.3 for index in range(120)]
        values += [216 - index * 1.5 for index in range(120)]

        payload = calculate_ema_cross_signal(_signal_frame(values), limit=400)
        event_types = [item["event_type"] for item in payload["events"]]

        self.assertIn("golden_cross", event_types)
        self.assertIn("death_cross", event_types)
        self.assertEqual(payload["series"][0]["field"], "ema20")
        self.assertEqual(payload["series"][1]["field"], "ema100")
        self.assertGreater(len(payload["segments"]), 0)

    def test_merla_trend_sma_generates_closed_loop_segments(self) -> None:
        values = [100 - index * 0.7 for index in range(30)]
        values += [79 + index * 1.2 for index in range(40)]
        values += [127 - index * 1.1 for index in range(40)]
        frame = _signal_frame(values)
        frame["AdjClose"] = frame["Close"]

        payload = calculate_merla_trend_sma_signal(frame, limit=200)
        event_types = {item["event_type"] for item in payload["events"]}
        segments = payload["segments"]

        self.assertIn("merla_trend_up", event_types)
        self.assertIn("merla_trend_down", event_types)
        self.assertGreaterEqual(len(segments), 1)
        self.assertIn("start_time", segments[0])
        self.assertIn("since_ret", segments[0])
        self.assertIn("max_gain", segments[0])
        self.assertIn(segments[-1]["signal_status"], {0, 1})
        self.assertEqual({segment["signal"] for segment in segments}, {1})

    def test_merla_trend_sma_can_include_short_closed_loop_segments(self) -> None:
        values = [100 - index * 0.7 for index in range(30)]
        values += [79 + index * 1.2 for index in range(40)]
        values += [127 - index * 1.1 for index in range(40)]
        frame = _signal_frame(values)
        frame["AdjClose"] = frame["Close"]

        payload = calculate_merla_trend_sma_signal(
            frame,
            limit=200,
            include_short_segments=True,
        )
        signals = [segment["signal"] for segment in payload["segments"]]

        self.assertIn(1, signals)
        self.assertIn(0, signals)

    def test_bollinger_reversion_accepts_precomputed_indicator_columns(self) -> None:
        frame = _signal_frame([100.0 + index * 0.5 for index in range(40)])
        frame["middle"] = frame["Close"].rolling(window=20, min_periods=20).mean()
        rolling_std = frame["Close"].rolling(window=20, min_periods=20).std(ddof=0)
        frame["upper"] = frame["middle"] + rolling_std * 2
        frame["lower"] = frame["middle"] - rolling_std * 2

        payload = calculate_bollinger_reversion_signal(frame, limit=200)

        self.assertEqual(payload["series"][0]["field"], "middle")
        self.assertEqual(payload["series"][1]["field"], "upper")
        self.assertEqual(payload["series"][2]["field"], "lower")

    def test_bullish_state_does_not_repeat_buy_events(self) -> None:
        values = [100.0 for _ in range(120)] + [130.0 for _ in range(160)]

        payload = calculate_ema_cross_signal(_signal_frame(values), limit=400)
        buy_events = [item for item in payload["events"] if item["event_type"] == "golden_cross"]

        self.assertLessEqual(len(buy_events), 1)
        self.assertEqual(payload["latest_state"]["state"], "bullish")
        self.assertIn("偏多状态", payload["latest_state"]["label"])

    def test_filtered_ema_cross_opens_position_after_bearish_streak(self) -> None:
        values = [120 - index * 0.5 for index in range(120)]
        values += [60 + index * 1.3 for index in range(120)]

        payload = calculate_filtered_ema_cross_signal(
            _signal_frame(values),
            parameters={"min_slow_slope_return": 0.0, "min_bearish_bars_before_cross": 15},
            limit=320,
        )

        event_types = [item["event_type"] for item in payload["events"]]
        self.assertIn("filtered_golden_cross", event_types)
        self.assertEqual(payload["latest_state"]["state"], "bullish")
        self.assertGreaterEqual(len(payload["segments"]), 1)

    def test_all_filtered_ema_cross_event_prices_use_adjclose(self) -> None:
        values = [120 - index * 0.5 for index in range(120)]
        values += [60 + index * 1.3 for index in range(120)]
        values += [216 - index * 1.5 for index in range(40)]
        frame = _signal_frame(values)
        frame["AdjClose"] = frame["Close"] * 0.5

        signal_keys = (
            "ema_cross_20_100_trend_filtered",
            "ema_cross_20_100_oscillation_filtered",
            "ema_cross_20_100_filtered",
            "ema_cross_20_100_fast_rising_filtered",
        )
        for signal_key in signal_keys:
            with self.subTest(signal_key=signal_key):
                payload = calculate_signal_payload(
                    signal_key,
                    frame,
                    parameters={
                        "min_slow_slope_return": 0.0,
                        "min_bearish_bars_before_cross": 15,
                    },
                    limit=400,
                )
                self.assertGreaterEqual(len(payload["events"]), 2)
                for event in payload["events"]:
                    event_date = pd.Timestamp(event["bar_time"])
                    expected_price = float(frame.loc[frame["Date"].eq(event_date), "AdjClose"].iloc[0])
                    self.assertEqual(event["price"], expected_price)

    def test_filtered_ema_cross_rejects_flat_slow_trend(self) -> None:
        values = [100.0 for _ in range(130)] + [100.5 + index * 0.2 for index in range(50)]

        payload = calculate_filtered_ema_cross_signal(
            _signal_frame(values),
            parameters={"min_slow_slope_return": 0.05, "min_bearish_bars_before_cross": 15},
            limit=220,
        )

        event_types = [item["event_type"] for item in payload["events"]]
        self.assertNotIn("filtered_golden_cross", event_types)
        self.assertNotEqual(payload["latest_state"]["state"], "bullish")

    def test_fast_rising_ema_cross_ends_on_first_fast_ema_downturn(self) -> None:
        values = [120 - index * 0.5 for index in range(120)]
        values += [60 + index * 1.3 for index in range(120)]
        values += [216 - index * 0.2 for index in range(20)]
        values += [212 - index * 1.0 for index in range(10)]

        payload = calculate_signal_payload(
            "ema_cross_20_100_fast_rising_filtered",
            _signal_frame(values),
            limit=400,
        )

        events = payload["events"]
        event_types = [item["event_type"] for item in events]
        self.assertEqual(event_types, ["fast_rising_golden_cross", "fast_ema_turn_down"])
        self.assertEqual(payload["latest_state"]["state"], "bearish")
        self.assertEqual(len(payload["segments"]), 1)

        exit_event = events[-1]
        segment = payload["segments"][0]
        self.assertEqual(segment["end_time"][:10], exit_event["bar_time"][:10])
        self.assertEqual(segment["signal_status"], 0)

    def test_fast_rising_ema_cross_does_not_emit_downturn_before_entry(self) -> None:
        values = [120 - index * 0.5 for index in range(120)]
        values += [60 + index * 1.3 for index in range(120)]

        payload = calculate_signal_payload(
            "ema_cross_20_100_fast_rising_filtered",
            _signal_frame(values),
            limit=300,
        )

        self.assertEqual(
            [item["event_type"] for item in payload["events"]],
            ["fast_rising_golden_cross"],
        )
        self.assertEqual(payload["latest_state"]["state"], "bullish")

    def test_trend_filtered_ema_cross_accepts_short_bearish_streak_when_slow_trend_is_up(self) -> None:
        values = [100 + index * 0.4 for index in range(120)]
        values += [148 - (index + 1) * 10.0 for index in range(5)]
        values += [98 + (index + 1) * 5.0 for index in range(20)]
        frame = _signal_frame(values)

        trend_payload = calculate_trend_filtered_ema_cross_signal(
            frame,
            parameters={"min_slow_slope_return": 0.001},
            limit=320,
        )
        oscillation_payload = calculate_oscillation_filtered_ema_cross_signal(
            frame,
            parameters={"min_bearish_bars_before_cross": 15},
            limit=320,
        )
        full_payload = calculate_filtered_ema_cross_signal(
            frame,
            parameters={"min_slow_slope_return": 0.001, "min_bearish_bars_before_cross": 15},
            limit=320,
        )

        self.assertIn("trend_filtered_golden_cross", [item["event_type"] for item in trend_payload["events"]])
        self.assertNotIn("oscillation_filtered_golden_cross", [item["event_type"] for item in oscillation_payload["events"]])
        self.assertNotIn("filtered_golden_cross", [item["event_type"] for item in full_payload["events"]])

    def test_oscillation_filtered_ema_cross_accepts_long_bearish_streak_without_trend_filter(self) -> None:
        values = [120 - index * 0.1 for index in range(110)]
        values += [109.1 + (index + 1) * 0.3 for index in range(40)]
        frame = _signal_frame(values)

        oscillation_payload = calculate_oscillation_filtered_ema_cross_signal(
            frame,
            parameters={"min_bearish_bars_before_cross": 15},
            limit=220,
        )
        trend_payload = calculate_trend_filtered_ema_cross_signal(
            frame,
            parameters={"min_slow_slope_return": 0.05},
            limit=220,
        )
        full_payload = calculate_filtered_ema_cross_signal(
            frame,
            parameters={"min_slow_slope_return": 0.05, "min_bearish_bars_before_cross": 15},
            limit=220,
        )

        self.assertIn("oscillation_filtered_golden_cross", [item["event_type"] for item in oscillation_payload["events"]])
        self.assertNotIn("trend_filtered_golden_cross", [item["event_type"] for item in trend_payload["events"]])
        self.assertNotIn("filtered_golden_cross", [item["event_type"] for item in full_payload["events"]])

    def test_macd_cross_signal_uses_distinct_event_types(self) -> None:
        values = [100 + index * 0.2 for index in range(80)]
        values += [116 - index * 1.0 for index in range(80)]
        values += [36 + index * 1.2 for index in range(90)]

        payload = calculate_macd_cross_signal(_signal_frame(values), limit=400)
        event_types = {item["event_type"] for item in payload["events"]}

        self.assertIn("macd_golden_cross", event_types)
        self.assertIn("macd_death_cross", event_types)
        self.assertEqual([item["field"] for item in payload["series"]], ["dif", "dea", "hist"])

    def test_composite_daily_signal_generates_scored_buy_event(self) -> None:
        values = [180 - index * 0.7 for index in range(150)]
        values += [75 + index * 1.5 for index in range(140)]
        volumes = [1000 for _ in range(150)] + [5000 if index % 5 == 0 else 1000 for index in range(140)]

        payload = calculate_composite_daily_signal(_signal_frame(values, volumes), limit=400)
        event_types = [item["event_type"] for item in payload["events"]]

        self.assertIn("composite_buy", event_types)
        self.assertEqual(payload["series"][0]["field"], "score")
        self.assertIn("trend_score", {item["field"] for item in payload["series"]})
        self.assertIn("adx", {item["field"] for item in payload["series"]})
        self.assertIn(payload["latest_state"]["state"], {"bullish", "neutral"})

    def test_composite_daily_signal_uses_precalculated_adx_without_losing_previous_close(self) -> None:
        frame = _signal_frame([100 + index * 0.2 for index in range(140)])
        frame["adx"] = 25.0
        frame["plus_di"] = 20.0
        frame["minus_di"] = 10.0

        payload = calculate_composite_daily_signal(frame, limit=200)

        self.assertEqual(payload["signal_key"], "composite_daily_signal")
        self.assertGreater(len(payload["series"]), 0)

    def test_composite_signal_filters_breakout_when_adx_is_too_low(self) -> None:
        values = [100.0 + (0.15 if index % 2 == 0 else -0.15) for index in range(140)]
        values += [101.0, 101.5, 102.0]

        payload = calculate_composite_daily_signal(
            _signal_frame(values),
            parameters={"trend_adx_threshold": 1000},
            limit=200,
        )
        breakout_scores = _series_values(payload, "breakout_score")

        self.assertTrue(breakout_scores)
        self.assertEqual(max(breakout_scores), 0)

    def test_composite_signal_confirms_downside_break_with_volume(self) -> None:
        values = [180 - index * 0.25 for index in range(140)]
        values += [145, 138, 130, 122, 114]
        volumes = [1000 for _ in range(140)] + [1000, 1200, 2500, 3200, 3600]

        payload = calculate_composite_daily_signal(
            _signal_frame(values, volumes),
            parameters={"trend_adx_threshold": 0, "volume_ratio": 1.2},
            limit=220,
        )
        volume_scores = _series_values(payload, "volume_score")

        self.assertTrue(volume_scores)
        self.assertLess(min(volume_scores), 0)

    def test_generic_dispatch_calculates_each_default_signal(self) -> None:
        values = [100 + index * 0.3 for index in range(140)] + [142 - index * 0.5 for index in range(80)]

        for signal_key in DEFAULT_SIGNAL_KEYS:
            with self.subTest(signal_key=signal_key):
                payload = calculate_signal_payload(signal_key, _signal_frame(values), limit=300)
                self.assertEqual(payload["signal_key"], signal_key)
                self.assertGreater(len(payload["series"]), 0)

    def test_insufficient_samples_return_neutral_state(self) -> None:
        payload = calculate_ema_cross_signal(_signal_frame([10.0, 11.0, 12.0]), limit=10)

        self.assertEqual(payload["events"], [])
        self.assertEqual(payload["latest_state"]["state"], "neutral")
        self.assertEqual(payload["series"][0]["points"][0]["value"], None)

    def test_batch_rejects_non_daily_interval(self) -> None:
        with self.assertRaisesRegex(ValueError, "只支持 1d 周期"):
            fetch_signal_batch(
                symbol="SPY",
                interval="15m",
                signal_requests=[{"signal_key": "ema_cross_20_100"}],
            )

    def test_batch_returns_signal_payload(self) -> None:
        fake_series = MagicMock()
        fake_series.id = 7
        frame = _signal_frame([100.0, 101.0, 102.0])
        frame["ema20"] = [99.0, 100.0, 101.0]
        frame["ema100"] = [100.0, 100.0, 100.0]
        point_row = SimpleNamespace(bar_time=pd.Timestamp("2026-01-03"), state="bullish", label="偏多")
        event_row = SimpleNamespace(bar_time=pd.Timestamp("2026-01-03"), event_type="golden_cross", label="金叉", price=102.0)
        segment_row = SimpleNamespace(
            id=1,
            start_time=pd.Timestamp("2026-01-03"),
            end_time=None,
            signal=1,
            start_price=102.0,
            end_price=102.0,
            since_ret=0.0,
            max_gain=0.0,
            max_time=None,
            max_drawdown=0.0,
            max_drawdown_time=None,
            signal_status=1,
        )
        with patch("strategy_studio.domains.signals.service.open_session") as open_session, patch(
            "strategy_studio.domains.signals.service._resolve_single_series",
            return_value=fake_series,
        ), patch(
            "strategy_studio.domains.signals.service.load_market_data_frame_with_indicators",
            return_value=frame,
        ), patch(
            "strategy_studio.domains.signals.service.list_signal_points",
            side_effect=[[point_row], []],
        ), patch(
            "strategy_studio.domains.signals.service.list_signal_events",
            side_effect=[[event_row], []],
        ), patch(
            "strategy_studio.domains.signals.service.list_signal_segments",
            side_effect=[[segment_row], []],
        ), patch(
            "strategy_studio.domains.signals.service.calculate_signal_payload",
            return_value={
                "signal_key": "macd_cross_12_26_9",
                "display_name": "MACD 金叉死叉",
                "parameters": {"fast": 12, "slow": 26, "signal": 9},
                "latest_state": {"state": "neutral", "bar_time": None},
                "series": [],
                "events": [],
                "segments": [],
                "warnings": [],
            },
        ) as mock_calculate:
            open_session.return_value.__enter__.return_value = MagicMock()
            payload = fetch_signal_batch(
                symbol="spy",
                interval="1d",
                signal_requests=[{"signal_key": "ema_cross_20_100"}, {"signal_key": "macd_cross_12_26_9"}],
                limit=300,
            )

        self.assertEqual(payload["symbol"], "SPY")
        self.assertEqual(payload["interval"], "1d")
        self.assertEqual(len(payload["series"]), 2)
        self.assertEqual(payload["series"][0]["signal_key"], "ema_cross_20_100")
        self.assertEqual(payload["series"][0]["latest_state"]["state"], "bullish")
        self.assertEqual(payload["series"][0]["events"][0]["event_type"], "golden_cross")
        self.assertEqual(payload["series"][0]["segments"][0]["signal"], 1)
        self.assertEqual(payload["series"][0]["series"][0]["field"], "ema20")
        self.assertEqual(payload["series"][1]["signal_key"], "macd_cross_12_26_9")
        self.assertEqual(mock_calculate.call_count, 1)

    def test_purge_default_signal_history_deletes_old_hash_rows_and_runs(self) -> None:
        session = _ExecuteCaptureSession([2, 1, 6, 4, 3, 7, 5])

        result = purge_default_signal_history(
            session,
            series_id=7,
            active_parameter_hashes={
                "ema_cross_20_100": "hash-ema",
                "macd_cross_12_26_9": "hash-macd",
            },
        )

        self.assertEqual(result["deleted_points"], 6)
        self.assertEqual(result["deleted_events"], 4)
        self.assertEqual(result["deleted_segments"], 13)
        self.assertEqual(result["deleted_runs"], 5)
        self.assertEqual(len(session.statements), 7)
        first_params = session.statements[0].compile().params
        self.assertEqual(first_params["series_id_1"], 7)
        self.assertEqual(first_params["signal_key_1"], "ema_cross_20_100")
        self.assertEqual(first_params["parameter_hash_1"], "hash-ema")

    def test_signal_upsert_skips_unchanged_conflict_updates(self) -> None:
        session = _ExecuteCaptureSession([0, 0, 0, 1, 1, 1])
        series = SimpleNamespace(id=7)
        payload = {
            "series": [
                {
                    "field": "ema20",
                    "points": [
                        {"bar_time": "2026-01-01", "value": 10.0},
                        {"bar_time": "2026-01-02", "value": 11.0},
                    ],
                }
            ],
            "latest_state": {
                "bar_time": "2026-01-02",
                "state": "bullish",
                "label": "偏多",
            },
            "events": [
                {
                    "bar_time": "2026-01-02",
                    "event_type": "golden_cross",
                    "label": "金叉",
                    "price": 11.0,
                    "values": {"ema20": 11.0},
                }
            ],
            "segments": [
                {
                    "start_time": "2026-01-02",
                    "signal": 1,
                    "start_price": 11.0,
                    "end_price": 11.0,
                    "since_ret": 0.0,
                    "signal_status": 1,
                    "values": {"ema20": 11.0},
                }
            ],
        }

        result = upsert_signal_payload(
            session,  # type: ignore[arg-type]
            series=series,  # type: ignore[arg-type]
            signal_key="ema_cross_20_100",
            parameters={"fast_span": 20, "slow_span": 100},
            payload=payload,
        )

        # 新的语义：DELETE 旧 points（同 series+signal+hash）后 INSERT 稀疏状态点。
        # payload 里 line_values_by_time 有 2 个时间点，但只有 latest_state.bar_time 落在
        # state_by_time 中，因此只有 1 个 point_rows 条目（其余被中性/重复过滤）。
        self.assertEqual(result, (1, 1, 1))
        upsert_sql = "\n".join(
            str(statement.compile(dialect=postgresql.dialect()))
            for statement in session.statements
        )
        # 第一条 SQL 应当是按 series+signal+hash 一次性 DELETE 历史点（无 NOT IN 列表）。
        self.assertIn("DELETE FROM market_data_signal_points", upsert_sql)
        self.assertIn("market_data_signal_points", upsert_sql)
        point_delete_sql = str(session.statements[0].compile(dialect=postgresql.dialect()))
        self.assertNotIn("NOT IN", point_delete_sql)
        self.assertIn("market_data_signal_segments.start_time NOT IN", upsert_sql)
        # 修正边界之后的事件与重叠段会先清理，再走 ON CONFLICT 写入新结果。
        self.assertIn("DELETE FROM market_data_signal_events", upsert_sql)
        self.assertIn("DELETE FROM market_data_signal_segments", upsert_sql)
        self.assertIn("ON CONFLICT", upsert_sql)
        self.assertIn("IS DISTINCT FROM", upsert_sql)

    def test_incremental_signal_upsert_deletes_stale_facts_even_when_suffix_is_empty(self) -> None:
        session = _ExecuteCaptureSession([0, 0, 0])
        start = pd.Timestamp("2026-01-02").to_pydatetime()

        result = upsert_signal_payload(
            session,  # type: ignore[arg-type]
            series=SimpleNamespace(id=7),  # type: ignore[arg-type]
            signal_key="ema_cross_20_100",
            parameters={"fast_span": 20, "slow_span": 100},
            payload={"series": [], "events": [], "segments": [], "latest_state": {}},
            start=start,
        )

        self.assertEqual(result, (0, 0, 0))
        sql = "\n".join(str(statement) for statement in session.statements)
        self.assertIn("DELETE FROM market_data_signal_points", sql)
        self.assertIn("DELETE FROM market_data_signal_events", sql)
        self.assertIn("DELETE FROM market_data_signal_segments", sql)
        self.assertIn("market_data_signal_segments.end_time >=", sql)

    def test_recalculate_default_signals_purges_old_hashes_before_rebuild(self) -> None:
        session = MagicMock()
        series = SimpleNamespace(id=7, interval="1d")
        run = SimpleNamespace(id=91, status="running")
        frame = _signal_frame([100.0 + index for index in range(5)])
        frame["Date"] = frame["Date"].dt.strftime("%Y-%m-%d")
        call_order: list[str] = []

        def purge_side_effect(*args: object, **kwargs: object) -> dict[str, int]:
            call_order.append("purge")
            return {"deleted_points": 3, "deleted_events": 2, "deleted_segments": 4, "deleted_runs": 1}

        def create_run_side_effect(*args: object, **kwargs: object) -> object:
            call_order.append("create_run")
            return run

        def mark_run_succeeded(*args: object, **kwargs: object) -> None:
            run.status = "succeeded"

        signal_keys = ("ema_cross_20_100", "macd_cross_12_26_9")
        expected_hashes = {
            signal_key: parameter_hash(normalize_signal_parameters(signal_key))
            for signal_key in signal_keys
        }

        with (
            patch("strategy_studio.domains.signals.service.purge_default_signal_history", side_effect=purge_side_effect) as mock_purge,
            patch("strategy_studio.domains.signals.service.create_signal_calculation_run", side_effect=create_run_side_effect) as mock_create_run,
            patch("strategy_studio.domains.signals.service.load_market_data_frame_with_indicators") as mock_load_frame,
            patch("strategy_studio.domains.signals.service.calculate_signal_payload", return_value={"series": [], "events": [], "latest_state": {}}),
            patch("strategy_studio.domains.signals.service.upsert_signal_payload", return_value=(2, 1, 3)),
            patch("strategy_studio.domains.signals.service.mark_signal_run_succeeded", side_effect=mark_run_succeeded),
        ):
            summary = recalculate_default_signals_for_series(
                session,
                series=series,
                signal_keys=signal_keys,
                affected_start=None,
                market_data_frame=frame,
            )

        self.assertEqual(call_order[:2], ["purge", "create_run"])
        mock_load_frame.assert_not_called()
        self.assertEqual(mock_purge.call_args.kwargs["series_id"], 7)
        self.assertEqual(mock_purge.call_args.kwargs["active_parameter_hashes"], expected_hashes)
        self.assertFalse(mock_create_run.call_args.kwargs["parameter_scope"]["include_short_segments"])
        self.assertEqual(summary["deleted_points"], 3)
        self.assertEqual(summary["deleted_events"], 2)
        self.assertEqual(summary["deleted_segments"], 4)
        self.assertEqual(summary["segments_upserted"], 6)
        self.assertEqual(summary["deleted_runs"], 1)
        self.assertEqual(summary["status"], "succeeded")

    def test_recalculate_default_signals_uses_new_mark_run_signature(self) -> None:
        """perf 02d4592d 把 mark_signal_run_succeeded/_failed 改成 run-only 入参；
        service 层若仍按旧 (session, run, ...) 签名调用，运行时会以
        ``int(session.id)`` 触发 AttributeError。这里故意跑真实 mark_* 函数，
        防止再次回归。
        """

        session = MagicMock()
        series = SimpleNamespace(id=13, interval="1d")
        run = SimpleNamespace(id=314, status="running")
        frame = _signal_frame([100.0 + index for index in range(3)])

        with (
            patch("strategy_studio.domains.signals.service.purge_default_signal_history", return_value={"deleted_points": 0, "deleted_events": 0, "deleted_segments": 0, "deleted_runs": 0}),
            patch("strategy_studio.domains.signals.service.create_signal_calculation_run", return_value=run),
            patch("strategy_studio.domains.signals.service.load_market_data_frame_with_indicators"),
            patch("strategy_studio.domains.signals.service.calculate_signal_payload", return_value={"series": [], "events": [], "latest_state": {}}),
            patch("strategy_studio.domains.signals.service.upsert_signal_payload", return_value=(1, 0, 0)),
        ):
            recalculate_default_signals_for_series(
                session,
                series=series,
                signal_keys=("ema_cross_20_100",),
                affected_start=None,
                market_data_frame=frame,
            )

        with (
            patch("strategy_studio.domains.signals.service.purge_default_signal_history", return_value={"deleted_points": 0, "deleted_events": 0, "deleted_segments": 0, "deleted_runs": 0}),
            patch("strategy_studio.domains.signals.service.create_signal_calculation_run", return_value=run),
            patch("strategy_studio.domains.signals.service.load_market_data_frame_with_indicators"),
            patch("strategy_studio.domains.signals.service.calculate_signal_payload", side_effect=RuntimeError("boom")),
        ):
            with self.assertRaises(RuntimeError):
                recalculate_default_signals_for_series(
                    session,
                    series=series,
                    signal_keys=("ema_cross_20_100",),
                    affected_start=None,
                    market_data_frame=frame,
                )

    def test_derivative_recalculate_endpoint_enqueues_job(self) -> None:
        client = TestClient(create_app())
        with patch(
            "strategy_studio.api.routes.market_data.enqueue_derivative_recalculation",
            return_value={
                "ingestion_job_id": 88,
                "status": "queued",
                "symbol": "SPY",
                "interval": "1d",
                "provider": "yahoo",
                "adjustment_kind": "raw",
            },
        ) as mocked:
            response = client.post(
                "/api/market-data/derivatives/recalculate",
                json={"symbol": "spy", "interval": "1d", "mode": "full"},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["ingestion_job_id"], 88)
        self.assertEqual(mocked.call_args.kwargs["symbol"], "spy")
        self.assertEqual(mocked.call_args.kwargs["interval"], "1d")

    def test_derivative_recalculation_job_type_fits_ingestion_column(self) -> None:
        self.assertLessEqual(len(DERIVATIVE_RECALCULATION_JOB_TYPE), 32)

    def test_derivative_recalculation_enqueue_uses_short_job_type(self) -> None:
        provider = SimpleNamespace(id=1, provider_key="yahoo")
        captured: dict[str, object] = {}

        def create_job(_session: object, **kwargs: object) -> object:
            captured.update(kwargs)
            return SimpleNamespace(id=89, workflow_type="", targets_total=0, summary_json={})

        with patch("strategy_studio.domains.market_data.derivatives.open_session") as open_session, patch(
            "strategy_studio.domains.market_data.derivatives._ensure_yahoo_provider",
            return_value=provider,
        ), patch(
            "strategy_studio.domains.market_data.derivatives.create_data_ingestion_job",
            side_effect=create_job,
        ):
            session = MagicMock()
            open_session.return_value.__enter__.return_value = session
            result = enqueue_derivative_recalculation(symbol="spy", interval="1d", requested_by="tester")

        self.assertEqual(result["ingestion_job_id"], 89)
        self.assertEqual(captured["job_type"], DERIVATIVE_RECALCULATION_JOB_TYPE)
        self.assertLessEqual(len(str(captured["job_type"])), 32)

    def test_derivative_recalculate_skips_when_freshness_matches(self) -> None:
        session = MagicMock()
        series = SimpleNamespace(id=7, symbol="SPY", interval="1d")
        frame = _signal_frame([10.0, 11.0])
        runtime_config = MarketDataRuntimeConfig(
            download_intervals=("1d",),
            period_by_interval=(("1d", ""),),
            indicator_keys=("ema",),
            signal_keys=("ema_cross_20_100",),
            include_short_segments=False,
            source_path="unit.yaml",
        )

        with (
            patch("strategy_studio.domains.market_data.derivatives._ensure_derivative_storage_ready"),
            patch("strategy_studio.domains.market_data.derivatives._is_derivative_fresh", return_value=True),
            patch("strategy_studio.domains.market_data.derivatives.calculate_derivative_payload_for_series") as mock_calculate,
            patch("strategy_studio.domains.market_data.derivatives.persist_calculated_derivatives_for_series") as mock_persist,
        ):
            result = recalculate_all_derivatives_for_series(
                session,
                series=series,  # type: ignore[arg-type]
                market_data_frame=frame,
                expected_source_revision=1,
                runtime_config=runtime_config,
            )

        self.assertEqual(result["status"], "skipped")
        self.assertEqual(result["skip_reason"], "derivative_freshness_hit")
        mock_calculate.assert_not_called()
        mock_persist.assert_not_called()

    def test_derivative_recalculate_marks_freshness_after_success(self) -> None:
        session = MagicMock()
        series = SimpleNamespace(id=7, symbol="SPY", interval="1d")
        frame = _signal_frame([10.0, 11.0])
        runtime_config = MarketDataRuntimeConfig(
            download_intervals=("1d",),
            period_by_interval=(("1d", ""),),
            indicator_keys=("ema",),
            signal_keys=("ema_cross_20_100",),
            include_short_segments=False,
            source_path="unit.yaml",
        )

        with (
            patch("strategy_studio.domains.market_data.derivatives._ensure_derivative_storage_ready"),
            patch("strategy_studio.domains.market_data.derivatives._is_derivative_fresh", return_value=False),
            patch(
                "strategy_studio.domains.market_data.derivatives.calculate_derivative_payload_for_series",
                return_value={"timing": {"indicator_seconds": 0.2, "signal_seconds": 0.3}},
            ),
            patch(
                "strategy_studio.domains.market_data.derivatives.persist_calculated_derivatives_for_series",
                return_value={
                    "indicator_calculation": {"status": "succeeded", "rows_upserted": 2},
                    "signal_calculation": {"status": "succeeded", "points_upserted": 1, "events_upserted": 1},
                    "indicator_rows_upserted": 2,
                    "signal_points_upserted": 1,
                    "signal_events_upserted": 1,
                },
            ) as mock_persist,
        ):
            result = recalculate_all_derivatives_for_series(
                session,
                series=series,  # type: ignore[arg-type]
                market_data_frame=frame,
                expected_source_revision=1,
                runtime_config=runtime_config,
            )

        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(result["rows_upserted"], 4)
        self.assertEqual(mock_persist.call_args.kwargs["series"].id, 7)
        self.assertEqual(
            mock_persist.call_args.kwargs["freshness_summary"]["runtime_config_hash"],
            runtime_config.fingerprint(),
        )

    def test_derivative_payload_timing_breaks_down_by_indicator_and_signal_key(self) -> None:
        """``calculate_derivative_payload_for_series`` 必须在 timing 中暴露 per-key 耗时，
        便于 CLI 在多 signal_keys / indicator_keys 任务下识别哪个算法最慢。"""
        series = SimpleNamespace(id=7, symbol="SPY", interval="1d")
        frame = _signal_frame([float(10 + i) for i in range(30)])
        runtime_config = MarketDataRuntimeConfig(
            download_intervals=("1d",),
            period_by_interval=(("1d", ""),),
            indicator_keys=("ema",),
            signal_keys=("merla_trend_sma_6_13", "ema_cross_20_100"),
            include_short_segments=False,
            source_path="unit.yaml",
        )

        payload = calculate_derivative_payload_for_series(
            series=series,
            runtime_config=runtime_config,
            market_data_frame=frame,
        )

        timing = payload["timing"]
        self.assertIn("indicator_seconds_by_key", timing)
        self.assertIn("signal_seconds_by_key", timing)
        # signal_seconds_by_key 应覆盖所有被支持的 signal_keys；merla 与 ema_cross 都支持 1d。
        self.assertEqual(
            set(timing["signal_seconds_by_key"].keys()),
            {"merla_trend_sma_6_13", "ema_cross_20_100"},
        )
        # indicator_seconds_by_key 应至少覆盖 ema。
        self.assertIn("ema", timing["indicator_seconds_by_key"])
        # 各 key 耗时非负且总和不超过 indicator_seconds / signal_seconds 上限（含 float 抖动）。
        self.assertGreaterEqual(timing["signal_seconds"], 0.0)
        for key, value in timing["signal_seconds_by_key"].items():
            self.assertGreaterEqual(float(value), 0.0, f"{key} 耗时不应为负")

    def test_seeded_ema_suffix_matches_full_history_exactly(self) -> None:
        values = [100.0 + index * 0.08 + ((index % 17) - 8) * 0.35 for index in range(320)]
        frame = _signal_frame(values)
        series = SimpleNamespace(id=7, symbol="SPY", interval="1d")
        runtime = MarketDataRuntimeConfig(
            download_intervals=("1d",),
            period_by_interval=(("1d", ""),),
            indicator_keys=("ema",),
            signal_keys=("ema_cross_20_100",),
            include_short_segments=False,
            source_path="unit.yaml",
        )
        full = calculate_derivative_payload_for_series(
            series=series,
            runtime_config=runtime,
            market_data_frame=frame,
        )
        full_by_span = {
            int(item["parameters"]["span"]): item["values"]
            for item in full["indicator_payloads"]
        }
        suffix_index = 180
        seeds = {
            span: float(values_frame.iloc[suffix_index - 1]["ema"])
            for span, values_frame in full_by_span.items()
        }
        incremental = calculate_derivative_payload_for_series(
            series=series,
            runtime_config=runtime,
            market_data_frame=frame.iloc[suffix_index:].reset_index(drop=True),
            ema_seed_by_span=seeds,
        )

        for item in incremental["indicator_payloads"]:
            span = int(item["parameters"]["span"])
            expected = full_by_span[span].iloc[suffix_index:]
            pd.testing.assert_series_equal(
                item["values"]["ema"],
                expected["ema"],
                check_names=True,
                check_exact=False,
                rtol=1e-13,
                atol=1e-13,
            )

        affected_time = frame.iloc[suffix_index + 2]["Date"].isoformat(sep=" ")
        full_events = [
            event for event in full["signal_payloads"][0]["payload"]["events"]
            if str(event["bar_time"]) >= affected_time
        ]
        incremental_events = [
            event for event in incremental["signal_payloads"][0]["payload"]["events"]
            if str(event["bar_time"]) >= affected_time
        ]
        self.assertEqual(incremental_events, full_events)

    def test_incremental_capability_rejects_unseeded_ema_parameters(self) -> None:
        runtime = MarketDataRuntimeConfig(
            download_intervals=("1d",),
            period_by_interval=(("1d", ""),),
            indicator_keys=("ema",),
            signal_keys=("ema_cross_20_100",),
            signal_parameters_by_key=(("ema_cross_20_100", (("fast_span", 12), ("slow_span", 26))),),
            source_path="unit.yaml",
        )

        with self.assertRaisesRegex(ValueError, "EMA 种子列未覆盖"):
            validate_incremental_derivative_capabilities(runtime)


class PoolDerivativePersistBucketTests(unittest.TestCase):
    """A3：persist 并发分桶行为单元验证。helper 内整桶事务隔离，单桶失败
    不扩散到其它桶，与 _run_pool_derivative_batch 上层汇总契约一致。"""

    def _make_successful_payload(self, series_id: int) -> dict[str, object]:
        return {
            "computed_intervals": [
                {
                    "series_id": series_id,
                    "interval": "1d",
                    "calculation_payload": {"indicator_payloads": [], "signal_payloads": []},
                }
            ],
        }

    def test_persist_bucket_success_counts_rows_and_symbols(self) -> None:
        from strategy_studio.domains.market_data.derivative_batches import _persist_pool_derivative_bucket

        captured: dict[str, object] = {}

        class _FakeSession:
            def get(self, model_cls, pk):
                return SimpleNamespace(id=pk, interval="1d")

            def commit(self):
                captured["commit_count"] = int(captured.get("commit_count") or 0) + 1

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

        payloads = {
            "AAA": self._make_successful_payload(11),
            "BBB": self._make_successful_payload(12),
        }
        with (
            patch("strategy_studio.domains.market_data.derivative_batches.managed_session", return_value=_FakeSession()),
            patch("strategy_studio.domains.market_data.derivative_batches.lock_derivative_sources"),
            patch(
                "strategy_studio.domains.market_data.derivative_batches.persist_calculated_derivatives_for_series",
                return_value={"rows_upserted": 5},
            ) as mock_persist,
        ):
            result = _persist_pool_derivative_bucket(
                runtime_config=MarketDataRuntimeConfig(download_intervals=("1d",), period_by_interval=(("1d", ""),), indicator_keys=("ema",), signal_keys=("ema_cross_20_100",)),
                bucket_id=1,
                bucket_symbols=["AAA", "BBB"],
                successful_payloads=payloads,
            )

        self.assertEqual(result["persisted_symbols"], 2)
        self.assertEqual(result["rows_upserted"], 10)
        self.assertEqual(mock_persist.call_count, 2)
        self.assertEqual(captured["commit_count"], 1)
        self.assertEqual(result["failed_symbols"], [])

    def test_persist_bucket_passes_freshness_summary_only_after_successful_calculation(self) -> None:
        from strategy_studio.domains.market_data.derivative_batches import _persist_pool_derivative_bucket

        class _FakeSession:
            def commit(self):
                return None

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

        payload = self._make_successful_payload(11)
        payload["computed_intervals"][0]["freshness_summary"] = {  # type: ignore[index]
            "series_id": 11,
            "runtime_config_hash": "runtime-hash",
            "frame_fingerprint": "frame-hash",
        }
        payload["computed_intervals"][0]["skip_unchanged_read_model_rebuild"] = True  # type: ignore[index]
        with (
            patch("strategy_studio.domains.market_data.derivative_batches.managed_session", return_value=_FakeSession()),
            patch("strategy_studio.domains.market_data.derivative_batches.lock_derivative_sources"),
            patch(
                "strategy_studio.domains.market_data.derivative_batches.persist_calculated_derivatives_for_series",
                return_value={"rows_upserted": 3},
            ) as mock_persist,
        ):
            result = _persist_pool_derivative_bucket(
                runtime_config=MarketDataRuntimeConfig(download_intervals=("1d",), period_by_interval=(("1d", ""),), indicator_keys=("ema",), signal_keys=("ema_cross_20_100",)),
                bucket_id=1,
                bucket_symbols=["AAA"],
                successful_payloads={"AAA": payload},
            )

        self.assertEqual(result["persisted_symbols"], 1)
        self.assertEqual(
            mock_persist.call_args.kwargs["freshness_summary"]["frame_fingerprint"],
            "frame-hash",
        )
        self.assertTrue(mock_persist.call_args.kwargs["skip_unchanged_read_model_rebuild"])


class PoolDerivativeFreshnessTests(unittest.TestCase):
    @staticmethod
    def _make_successful_payload(series_id: int) -> dict[str, object]:
        return {
            "computed_intervals": [
                {
                    "series_id": series_id,
                    "interval": "1d",
                    "calculation_payload": {"indicator_payloads": [], "signal_payloads": []},
                }
            ],
        }

    def test_pool_batch_skips_unchanged_series_without_recalculating_or_persisting(self) -> None:
        from strategy_studio.domains.market_data.derivative_batches import _run_pool_derivative_batch

        runtime = MarketDataRuntimeConfig(
            download_intervals=("1d",),
            period_by_interval=(("1d", ""),),
            indicator_keys=("ema",),
            signal_keys=("ema_cross_20_100",),
            include_short_segments=False,
            source_path="unit.yaml",
        )
        events: list[dict[str, object]] = []
        series = SimpleNamespace(id=11, interval="1d", content_revision=3)

        class _FakeSession:
            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

        with (
            patch("strategy_studio.domains.market_data.derivative_batches.managed_session", return_value=_FakeSession()),
            patch("strategy_studio.domains.market_data.derivative_batches.lock_derivative_sources"),
            patch(
                "strategy_studio.domains.market_data.derivative_batches._load_pool_derivative_series_metadata",
                return_value=({"AAA": [series]}, {}),
            ),
            patch(
                "strategy_studio.domains.market_data.derivative_batches.list_fresh_derivative_series_ids",
                return_value={11},
            ),
            patch("strategy_studio.domains.market_data.derivative_batches._load_pool_derivative_frames") as mock_load_frames,
            patch("strategy_studio.domains.market_data.derivative_batches._calculate_symbol_derivative_batch") as mock_calculate,
            patch("strategy_studio.domains.market_data.derivative_batches._persist_pool_derivative_bucket") as mock_persist,
        ):
            result = _run_pool_derivative_batch(
                symbols=["AAA"],
                pool_key="unit",
                pool_name="单测池",
                runtime_config=runtime,
                on_progress=lambda _symbol, _processed, _total, details: events.append(dict(details)),
            )

        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(result["symbols_derivatives_recalculated"], 0)
        self.assertEqual(result["symbols_derivatives_skipped_fresh"], 1)
        self.assertEqual(result["rows_upserted"], 0)
        mock_calculate.assert_not_called()
        mock_persist.assert_not_called()
        mock_load_frames.assert_not_called()
        self.assertTrue(any(item.get("phase") == "derivatives_plan" for item in events))
        self.assertTrue(any(item.get("phase") == "derivatives_freshness" for item in events))

    def test_pool_batch_progress_separates_finalized_calculated_and_persisted_counts(self) -> None:
        from strategy_studio.domains.market_data.derivative_batches import _run_pool_derivative_batch

        runtime = MarketDataRuntimeConfig(
            download_intervals=("1d",),
            period_by_interval=(("1d", ""),),
            indicator_keys=("ema",),
            signal_keys=("ema_cross_20_100",),
            include_short_segments=False,
            source_path="unit.yaml",
        )
        series = SimpleNamespace(id=11, interval="1d", content_revision=3)
        events: list[dict[str, object]] = []

        class _FakeSession:
            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

        def _run_chunk(*, on_progress, **_kwargs):
            on_progress(
                "AAA",
                1,
                1,
                {
                    "phase": "derivatives_pool",
                    "symbols_calculated": 1,
                    "symbols_calculation_failed": 0,
                    "symbols_derivative_failed": 0,
                },
            )
            on_progress(
                "",
                1,
                1,
                {
                    "phase": "derivatives_persist",
                    "symbols_calculated": 1,
                    "symbols_calculation_failed": 0,
                    "symbols_derivative_failed": 0,
                    "symbols_persisted": 1,
                    "symbols_persist_completed": 1,
                    "persist_transactions_completed": 1,
                    "persist_transactions_total": 1,
                },
            )
            return {
                "symbols_derivative_failed": 0,
                "symbols_calculation_attempted": 1,
                "symbols_persisted": 1,
                "symbols_persist_completed": 1,
                "symbols_derivatives_recalculated": 1,
            }

        with (
            patch("strategy_studio.domains.market_data.derivative_batches.managed_session", return_value=_FakeSession()),
            patch("strategy_studio.domains.market_data.derivative_batches.lock_derivative_sources"),
            patch(
                "strategy_studio.domains.market_data.derivative_batches._load_pool_derivative_series_metadata",
                return_value=({"AAA": [series]}, {"BBB": ["1d"]}),
            ),
            patch("strategy_studio.domains.market_data.derivative_batches.list_fresh_derivative_series_ids", return_value=set()),
            patch("strategy_studio.domains.market_data.derivative_batches._run_pool_derivative_chunk", side_effect=_run_chunk),
        ):
            _run_pool_derivative_batch(
                symbols=["AAA", "BBB"],
                pool_key="unit",
                pool_name="单测池",
                runtime_config=runtime,
                on_progress=lambda _symbol, _processed, _total, details: events.append(dict(details)),
            )

        persist_event = next(item for item in events if item.get("phase") == "derivatives_persist")
        self.assertEqual(persist_event["symbols_finalized"], 2)
        self.assertEqual(persist_event["symbols_calculated"], 1)
        self.assertEqual(persist_event["symbols_persist_completed"], 1)
        self.assertEqual(persist_event["symbols_persisted"], 1)
        self.assertEqual(persist_event["symbols_derivative_failed"], 1)

    def test_persist_bucket_failure_marks_every_symbol_in_bucket_failed(self) -> None:
        from strategy_studio.domains.market_data.derivative_batches import _persist_pool_derivative_bucket

        class _FakeSession:
            def get(self, model_cls, pk):
                return SimpleNamespace(id=pk, interval="1d")

            def commit(self):
                raise RuntimeError("commit blocked")

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

        payloads = {
            "AAA": self._make_successful_payload(11),
            "BBB": self._make_successful_payload(12),
        }
        with (
            patch("strategy_studio.domains.market_data.derivative_batches.managed_session", return_value=_FakeSession()),
            patch("strategy_studio.domains.market_data.derivative_batches.lock_derivative_sources"),
            patch(
                "strategy_studio.domains.market_data.derivative_batches.persist_calculated_derivatives_for_series",
                return_value={"rows_upserted": 5},
            ),
        ):
            result = _persist_pool_derivative_bucket(
                runtime_config=MarketDataRuntimeConfig(download_intervals=("1d",), period_by_interval=(("1d", ""),), indicator_keys=("ema",), signal_keys=("ema_cross_20_100",)),
                bucket_id=7,
                bucket_symbols=["AAA", "BBB"],
                successful_payloads=payloads,
            )

        self.assertEqual(result["persisted_symbols"], 0)
        self.assertEqual(result["rows_upserted"], 0)
        failed_symbols = [item[0] for item in result["failed_symbols"]]
        self.assertEqual(sorted(failed_symbols), ["AAA", "BBB"])
        self.assertTrue(all("commit blocked" in item[1] for item in result["failed_symbols"]))


if __name__ == "__main__":
    unittest.main()
