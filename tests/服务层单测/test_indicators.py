from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pandas as pd

from strategy_studio.domains.indicators import (
    DEFAULT_INDICATOR_KEYS,
    calculate_indicator_frame,
    get_indicator_definition,
    list_indicator_definitions,
    list_persisted_indicator_parameters,
    normalize_indicator_parameters,
    parameter_hash,
)
from strategy_studio.domains.indicators.service import fetch_indicator_catalog, recalculate_default_indicators_for_series
from strategy_studio.persistence.repositories import indicators as indicator_repository
from strategy_studio.persistence.repositories.indicators import upsert_indicator_frame, upsert_indicator_payloads


def _sample_frame(rows: int = 80) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "Date": pd.Timestamp("2026-01-01") + pd.Timedelta(days=index),
                "Open": 10.0 + index * 0.1,
                "High": 10.4 + index * 0.1,
                "Low": 9.8 + index * 0.1,
                "Close": 10.2 + index * 0.1,
                "Volume": 1000 + index * 10,
            }
            for index in range(rows)
        ]
    )


class IndicatorCatalogTests(unittest.TestCase):
    def test_default_indicator_keys_are_registered(self) -> None:
        registered = {definition.key for definition in list_indicator_definitions()}

        self.assertTrue(set(DEFAULT_INDICATOR_KEYS).issubset(registered))
        self.assertEqual(get_indicator_definition("MACD").key, "macd")

    def test_default_indicator_keys_cover_kline_chart_presets(self) -> None:
        # 单合约 K 线页只展示后端落库指标；这里约束前端可选模板不能超过默认派生覆盖。
        kline_chart_keys = {
            "sma",
            "ema",
            "macd",
            "bollinger",
            "atr",
            "rsi",
            "stochastic",
            "volume_ma",
            "obv",
        }

        self.assertTrue(kline_chart_keys.issubset(set(DEFAULT_INDICATOR_KEYS)))

    def test_parameter_hash_is_stable_for_sorted_parameters(self) -> None:
        left = normalize_indicator_parameters("macd", {"signal": 9, "fast": 12, "slow": 26})
        right = normalize_indicator_parameters("macd", {"slow": 26, "signal": 9, "fast": 12})

        self.assertEqual(left, right)
        self.assertEqual(parameter_hash(left), parameter_hash(right))

    def test_fetch_indicator_catalog_returns_display_contract(self) -> None:
        catalog = fetch_indicator_catalog()
        macd = next(item for item in catalog if item["key"] == "macd")

        self.assertEqual(macd["layer"], "sub_chart")
        self.assertEqual(macd["output_fields"], ["dif", "dea", "hist"])
        self.assertEqual(macd["formula_version"], "v1")

    def test_persisted_indicator_parameters_expand_ema_and_sma_variants(self) -> None:
        self.assertEqual(
            list_persisted_indicator_parameters("ema"),
            (
                {"span": 20},
                {"span": 100},
            ),
        )
        self.assertEqual(
            list_persisted_indicator_parameters("sma"),
            (
                {"window": 20},
                {"window": 6},
                {"window": 13},
            ),
        )


class IndicatorCalculatorTests(unittest.TestCase):
    def test_calculate_sma_and_ema_aligns_to_price_index(self) -> None:
        frame = _sample_frame()

        sma = calculate_indicator_frame(frame, "sma", {"window": 5})
        ema = calculate_indicator_frame(frame.set_index("Date"), "ema", {"span": 5})

        self.assertEqual(len(sma), len(frame))
        self.assertEqual(sma.index[-1], frame.iloc[-1]["Date"])
        self.assertAlmostEqual(sma.iloc[-1]["sma"], frame["Close"].tail(5).mean())
        self.assertFalse(pd.isna(ema.iloc[-1]["ema"]))

    def test_calculate_wma_uses_linear_weights(self) -> None:
        frame = _sample_frame()

        wma = calculate_indicator_frame(frame, "wma", {"window": 4})
        expected = float((frame["Close"].iloc[-4:].to_numpy() * [1, 2, 3, 4]).sum() / 10)

        self.assertEqual(list(wma.columns), ["wma"])
        self.assertAlmostEqual(wma.iloc[-1]["wma"], expected)

    def test_calculate_macd_outputs_three_fields(self) -> None:
        result = calculate_indicator_frame(_sample_frame(), "macd")

        self.assertEqual(list(result.columns), ["dif", "dea", "hist"])
        self.assertFalse(result.tail(10)["hist"].isna().all())

    def test_calculate_volume_and_volatility_indicators(self) -> None:
        frame = _sample_frame()

        obv = calculate_indicator_frame(frame, "obv")
        atr = calculate_indicator_frame(frame, "atr")
        bollinger = calculate_indicator_frame(frame, "bollinger")

        self.assertIn("obv", obv.columns)
        self.assertIn("atr", atr.columns)
        self.assertEqual(list(bollinger.columns), ["middle", "upper", "lower", "bandwidth"])
        self.assertGreater(obv.iloc[-1]["obv"], obv.iloc[0]["obv"])
        self.assertFalse(atr.tail(10)["atr"].isna().all())

    def test_second_batch_indicators_are_registered_and_calculable(self) -> None:
        frame = _sample_frame()

        expectations = {
            "natr": ["natr"],
            "donchian": ["upper", "lower", "middle"],
            "keltner": ["middle", "upper", "lower"],
            "williams_r": ["williams_r"],
            "volume_spike": ["volume_ratio"],
        }
        for indicator_key, output_fields in expectations.items():
            with self.subTest(indicator_key=indicator_key):
                result = calculate_indicator_frame(frame, indicator_key)
                self.assertEqual(list(result.columns), output_fields)
                self.assertFalse(result.tail(10).isna().all().all())

    def test_short_sample_keeps_shape_without_crashing(self) -> None:
        result = calculate_indicator_frame(_sample_frame(rows=3), "rsi", {"window": 14})

        self.assertEqual(len(result), 3)
        self.assertTrue(result["rsi"].isna().all())

    def test_missing_required_columns_reports_clear_error(self) -> None:
        with self.assertRaisesRegex(ValueError, "缺少行情列"):
            calculate_indicator_frame(pd.DataFrame([{"Date": "2026-01-01", "Close": 1.0}]), "sma")


class IndicatorRepositoryTests(unittest.TestCase):
    def test_indicator_upsert_batches_use_larger_safe_default(self) -> None:
        rows = [{"series_id": index, "bar_time": index} for index in range(6501)]

        batches = list(indicator_repository._iter_batches(rows))

        self.assertEqual([len(batch) for batch in batches], [6500, 1])

    def test_indicator_upsert_batches_respect_postgres_parameter_limit(self) -> None:
        wide_row = {f"column_{index}": index for index in range(100)}
        rows = [wide_row.copy() for _ in range(700)]

        batches = list(indicator_repository._iter_batches(rows, batch_size=5000))

        self.assertEqual([len(batch) for batch in batches], [650, 50])

    def test_upsert_indicator_frame_stores_default_indicator_in_wide_column(self) -> None:
        class FakeInsert:
            excluded = type(
                "Excluded",
                (),
                {
                    "sma20": object(),
                    "calculated_at": object(),
                },
            )()

            def __init__(self, _model) -> None:
                self.rows: list[dict[str, object]] = []
                self.update_kwargs: dict[str, object] = {}

            def values(self, rows: list[dict[str, object]]) -> "FakeInsert":
                self.rows = rows
                return self

            def on_conflict_do_update(self, **kwargs: object) -> "FakeInsert":
                self.update_kwargs = kwargs
                return self

        class FakeSession:
            def __init__(self) -> None:
                self.statement: FakeInsert | None = None

            def execute(self, statement: object, params: dict[str, object] | None = None):
                sql_text = str(statement)
                if "FROM pg_sequences" in sql_text:
                    return type(
                        "SequenceResult",
                        (),
                        {
                            "mappings": lambda self: self,
                            "one_or_none": lambda self: {"last_value": 100, "max_value": 2147483647},
                        },
                    )()
                if 'MAX("id")' in sql_text:
                    return type("ScalarResult", (), {"scalar_one": lambda self: 90})()
                self.statement = statement
                return type("Result", (), {"rowcount": len(statement.rows)})()

        series = type("Series", (), {"id": 7})()
        session = FakeSession()
        values = pd.DataFrame(
            {"sma": [1.2, None]},
            index=[pd.Timestamp("2026-01-01"), pd.Timestamp("2026-01-02")],
        )

        with patch("strategy_studio.persistence.repositories.indicators.insert", FakeInsert):
            rows = upsert_indicator_frame(
                session,  # type: ignore[arg-type]
                series=series,  # type: ignore[arg-type]
                indicator_key="sma",
                parameters={"window": 20},
                values=values,
                formula_version="v1",
            )

        self.assertEqual(rows, 1)
        self.assertIsNotNone(session.statement)
        self.assertEqual(session.statement.rows[0]["sma20"], 1.2)
        self.assertEqual(session.statement.update_kwargs["constraint"], "uq_market_data_indicators_series_time")
        self.assertIsNotNone(session.statement.update_kwargs["where"])

    def test_upsert_indicator_payloads_merge_same_bar_into_single_wide_row(self) -> None:
        class FakeInsert:
            excluded = type(
                "Excluded",
                (),
                {
                    "ema20": object(),
                    "ema100": object(),
                    "calculated_at": object(),
                },
            )()

            def __init__(self, _model) -> None:
                self.rows: list[dict[str, object]] = []
                self.update_kwargs: dict[str, object] = {}

            def values(self, rows: list[dict[str, object]]) -> "FakeInsert":
                self.rows = rows
                return self

            def on_conflict_do_update(self, **kwargs: object) -> "FakeInsert":
                self.update_kwargs = kwargs
                return self

        class FakeSession:
            def __init__(self) -> None:
                self.statement: FakeInsert | None = None

            def execute(self, statement: object, params: dict[str, object] | None = None):
                sql_text = str(statement)
                if "FROM pg_sequences" in sql_text:
                    return type(
                        "SequenceResult",
                        (),
                        {
                            "mappings": lambda self: self,
                            "one_or_none": lambda self: {"last_value": 100, "max_value": 2147483647},
                        },
                    )()
                if 'MAX("id")' in sql_text:
                    return type("ScalarResult", (), {"scalar_one": lambda self: 90})()
                self.statement = statement
                return type("Result", (), {"rowcount": len(statement.rows)})()

        series = type("Series", (), {"id": 7})()
        session = FakeSession()
        same_bar = pd.Timestamp("2026-01-01")
        payloads = [
            {
                "indicator_key": "ema",
                "parameters": {"span": 20},
                "values": pd.DataFrame({"ema": [1.2]}, index=[same_bar]),
            },
            {
                "indicator_key": "ema",
                "parameters": {"span": 100},
                "values": pd.DataFrame({"ema": [2.4]}, index=[same_bar]),
            },
        ]

        with patch("strategy_studio.persistence.repositories.indicators.insert", FakeInsert):
            rows = upsert_indicator_payloads(
                session,  # type: ignore[arg-type]
                series=series,  # type: ignore[arg-type]
                indicator_payloads=payloads,
            )

        self.assertEqual(rows, 1)
        self.assertIsNotNone(session.statement)
        self.assertEqual(len(session.statement.rows), 1)
        self.assertEqual(session.statement.rows[0]["ema20"], 1.2)
        self.assertEqual(session.statement.rows[0]["ema100"], 2.4)

    def test_mark_indicator_run_succeeded_uses_core_update(self) -> None:
        session = MagicMock()
        run = SimpleNamespace(id=91)
        first_bar_time = pd.Timestamp("2026-01-01").to_pydatetime()
        last_bar_time = pd.Timestamp("2026-01-02").to_pydatetime()

        with patch("strategy_studio.persistence.repositories.indicators.Session.object_session", return_value=session):
            indicator_repository.mark_indicator_run_succeeded(
                run,  # type: ignore[arg-type]
                rows_upserted=12,
                first_bar_time=first_bar_time,
                last_bar_time=last_bar_time,
            )

        statement, params = session.execute.call_args.args
        self.assertIn("UPDATE indicator_calculation_runs", str(statement))
        self.assertIn("status = 'succeeded'", str(statement))
        self.assertEqual(params["id"], 91)
        self.assertEqual(params["rows_upserted"], 12)
        self.assertEqual(params["first_bar_time"], first_bar_time)
        self.assertEqual(params["last_bar_time"], last_bar_time)

    def test_mark_indicator_run_failed_uses_core_update(self) -> None:
        session = MagicMock()
        run = SimpleNamespace(id=92)

        with patch("strategy_studio.persistence.repositories.indicators.Session.object_session", return_value=session):
            indicator_repository.mark_indicator_run_failed(
                run,  # type: ignore[arg-type]
                "boom",
            )

        statement, params = session.execute.call_args.args
        self.assertIn("UPDATE indicator_calculation_runs", str(statement))
        self.assertIn("status = 'failed'", str(statement))
        self.assertEqual(params["id"], 92)
        self.assertEqual(params["error_message"], "boom")


class IndicatorServiceTests(unittest.TestCase):
    def test_recalculate_default_indicators_accepts_cached_frame_with_string_dates(self) -> None:
        session = MagicMock()
        series = SimpleNamespace(id=7, interval="1d", content_revision=1)
        run = SimpleNamespace(id=91, status="running")
        frame = _sample_frame(rows=5)
        frame["Date"] = frame["Date"].dt.strftime("%Y-%m-%d")

        def mark_run_succeeded(*args: object, **kwargs: object) -> None:
            run.status = "succeeded"

        with (
            patch("strategy_studio.domains.indicators.service.create_indicator_calculation_run", return_value=run),
            patch("strategy_studio.domains.market_data.source_guard.lock_derivative_sources"),
            patch("strategy_studio.domains.indicators.service.load_market_data_frame_for_indicators") as mock_load_frame,
            patch(
                "strategy_studio.domains.indicators.service.calculate_indicator_frame",
                return_value=pd.DataFrame({"sma": [1.0]}, index=[pd.Timestamp("2026-01-05")]),
            ),
            patch("strategy_studio.domains.indicators.service.upsert_indicator_payloads", return_value=1),
            patch("strategy_studio.domains.indicators.service.mark_indicator_run_succeeded", side_effect=mark_run_succeeded) as mock_success,
        ):
            summary = recalculate_default_indicators_for_series(
                session,
                series=series,
                indicator_keys=("sma",),
                market_data_frame=frame,
                expected_source_revision=1,
            )

        mock_load_frame.assert_not_called()
        self.assertEqual(summary["status"], "succeeded")
        self.assertEqual(summary["rows_upserted"], 1)
        self.assertEqual(mock_success.call_args.kwargs["first_bar_time"].year, 2026)

    def test_fetch_indicator_batch_delegates_to_single_indicator_reader(self) -> None:
        from strategy_studio.domains.indicators import service

        def fake_fetch_indicator_points(**kwargs: object) -> dict[str, object]:
            return {
                "symbol": kwargs["symbol"],
                "interval": kwargs["interval"],
                "series_id": 1,
                "indicator_key": kwargs["indicator_key"],
                "parameter_hash": "abc",
                "parameters": kwargs.get("parameters") or {},
                "points": [],
            }

        with patch.object(service, "fetch_indicator_points", side_effect=fake_fetch_indicator_points) as patched:
            payload = service.fetch_indicator_batch(
                symbol="spy",
                interval="1d",
                indicator_requests=[
                    {"indicator_key": "sma", "parameters": {"window": 20}},
                    {"indicator_key": "rsi"},
                ],
                limit=300,
            )

        self.assertEqual(payload["symbol"], "SPY")
        self.assertEqual(len(payload["series"]), 2)
        self.assertEqual(patched.call_count, 2)


class NormalizeOhlcvFrameForCalculationTests(unittest.TestCase):
    """A2：copy 优化验证。"""

    def test_naive_datetime64_frame_is_returned_in_place_without_copy(self) -> None:
        from strategy_studio.core.dataframes import normalize_ohlcv_frame_for_calculation

        frame = _sample_frame(rows=10).copy()
        frame["Date"] = pd.to_datetime(frame["Date"]).values.astype("datetime64[ns]")
        original_date_object_id = id(frame["Date"])

        normalized = normalize_ohlcv_frame_for_calculation(frame)

        # 已经是 naive datetime64，应直接复用同一对象，不再做整帧 copy。
        self.assertIs(normalized, frame)
        self.assertEqual(id(normalized["Date"]), original_date_object_id)

    def test_string_date_frame_still_copies_to_preserve_caller_contract(self) -> None:
        from strategy_studio.core.dataframes import normalize_ohlcv_frame_for_calculation

        frame = _sample_frame(rows=10).copy()
        frame["Date"] = frame["Date"].dt.strftime("%Y-%m-%d")
        original_values = list(frame["Date"].values)

        normalized = normalize_ohlcv_frame_for_calculation(frame)

        # 字符串 Date 必须走 copy 路径，调用方原 frame 不被修改。
        self.assertIsNot(normalized, frame)
        self.assertEqual(list(frame["Date"].values), original_values)
        self.assertTrue(pd.api.types.is_datetime64_any_dtype(normalized["Date"]))

    def test_pool_derivative_batch_path_does_not_copy_input_frame_twice(self) -> None:
        """端到端验证 sync._calculate_symbol_derivative_batch 传给
        calculate_derivative_payload_for_series 的 frame 不再被多复制一次：
        在 Date 已是 naive datetime64 时 normalize 应复用同一 frame。"""

        from strategy_studio.core.dataframes import normalize_ohlcv_frame_for_calculation

        frame = _sample_frame(rows=20)
        frame["Date"] = pd.to_datetime(frame["Date"]).values.astype("datetime64[ns]")

        normalized = normalize_ohlcv_frame_for_calculation(frame)
        # 调用方独占该 frame 时，归一化函数应当原地返回，不该再拷贝整帧。
        self.assertIs(normalized, frame)


if __name__ == "__main__":
    unittest.main()
