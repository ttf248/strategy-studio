import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import pandas as pd

from strategy_studio.core.proxy import DEFAULT_YAHOO_ALL_PROXY, DEFAULT_YAHOO_PROXY
from strategy_studio.domains.market_data.adapters.yahoo import (
    DEFAULT_DAILY_PERIOD,
    YahooDownloadError,
    _load_from_yfinance,
    download_price_bars,
    merge_price_bars,
    normalize_ohlcv,
    save_price_bars,
)


class YahooDataTests(unittest.TestCase):
    """覆盖行情合并保存和日线默认下载口径。"""

    def test_normalize_preserves_adjusted_close_and_actions(self) -> None:
        for multi_index in (False, True):
            with self.subTest(multi_index=multi_index):
                frame = pd.DataFrame(
                    {
                        "Open": [100.0, 101.0, 102.0],
                        "High": [102.0, 103.0, 104.0],
                        "Low": [99.0, 100.0, 101.0],
                        "Close": [101.0, 102.0, 103.0],
                        "Adj Close": [90.9, None, "invalid"],
                        "Volume": [100, 200, 300],
                        "Dividends": [0.0, 1.0, 0.0],
                        "Stock Splits": [0.0, 0.0, 2.0],
                    },
                    index=pd.date_range("2026-06-01", periods=3, name="Date"),
                )
                if multi_index:
                    frame.columns = pd.MultiIndex.from_product([frame.columns, ["TEST"]])
                normalized = normalize_ohlcv(frame)
                self.assertEqual(normalized["AdjClose"].tolist(), [90.9, 102.0, 103.0])
                self.assertEqual(normalized["Close"].tolist(), [101.0, 102.0, 103.0])
                self.assertEqual(normalized["Dividends"].tolist(), [0.0, 1.0, 0.0])
                self.assertEqual(normalized["Stock Splits"].tolist(), [0.0, 0.0, 2.0])

    def test_normalize_without_adjusted_close_uses_raw_close(self) -> None:
        frame = pd.DataFrame(
            {"Open": [10.0], "High": [12.0], "Low": [9.0], "Close": [11.0], "Volume": [100]},
            index=pd.to_datetime(["2026-06-01"]),
        )
        self.assertEqual(normalize_ohlcv(frame)["AdjClose"].tolist(), [11.0])

    def test_merge_price_bars_keeps_latest_duplicate_rows(self) -> None:
        existing = pd.DataFrame(
            {
                "Date": ["2026-05-20 09:30:00", "2026-05-20 09:45:00"],
                "Open": [10.0, 10.1],
                "High": [10.2, 10.3],
                "Low": [9.9, 10.0],
                "Close": [10.1, 10.2],
                "Volume": [100, 200],
            }
        )
        incoming = pd.DataFrame(
            {
                "Date": ["2026-05-20 09:45:00", "2026-05-20 10:00:00"],
                "Open": [10.4, 10.5],
                "High": [10.5, 10.6],
                "Low": [10.3, 10.4],
                "Close": [10.45, 10.55],
                "Volume": [999, 300],
            }
        )

        merged = merge_price_bars(existing, incoming, interval="15m")

        self.assertEqual(
            list(merged["Date"]),
            ["2026-05-20 09:30:00", "2026-05-20 09:45:00", "2026-05-20 10:00:00"],
        )
        duplicate_row = merged.loc[merged["Date"] == "2026-05-20 09:45:00"].iloc[0]
        self.assertEqual(duplicate_row["Volume"], 999)
        self.assertAlmostEqual(float(duplicate_row["Close"]), 10.45)

    def test_save_price_bars_rejects_local_csv_persistence(self) -> None:
        incoming = pd.DataFrame(
            {
                "Date": ["2026-05-21", "2026-05-22"],
                "Open": [11.0, 11.5],
                "High": [11.2, 11.7],
                "Low": [10.8, 11.3],
                "Close": [11.1, 11.6],
                "Volume": [999, 300],
            }
        )

        with tempfile.TemporaryDirectory() as temp_dir:
            target = Path(temp_dir) / "daily.csv"
            with self.assertRaisesRegex(RuntimeError, "数据库优先模式"):
                save_price_bars(incoming, target, interval="1d", merge_with_existing=True)

    def test_download_price_bars_uses_max_period_for_daily_without_range(self) -> None:
        captured: dict[str, object] = {}

        def fake_loader(**kwargs: object) -> pd.DataFrame:
            captured.update(kwargs)
            return pd.DataFrame(
                {
                    "Date": ["2026-05-20"],
                    "Open": [10.0],
                    "High": [10.2],
                    "Low": [9.8],
                    "Close": [10.1],
                    "Volume": [100],
                }
            )

        with patch("strategy_studio.domains.market_data.adapters.yahoo._load_from_yfinance", side_effect=fake_loader):
            frame = download_price_bars(symbol="1810.HK", interval="1d", proxy="http://127.0.0.1:7897")

        self.assertEqual(captured["proxy"], "http://127.0.0.1:7897")
        self.assertEqual(captured["period"], DEFAULT_DAILY_PERIOD)
        self.assertIsNone(captured["start_date"])
        self.assertIsNone(captured["end_date"])
        self.assertEqual(len(frame), 1)

    def test_download_price_bars_uses_default_proxy_when_not_configured(self) -> None:
        captured: dict[str, object] = {}

        def fake_loader(**kwargs: object) -> pd.DataFrame:
            captured.update(kwargs)
            return pd.DataFrame(
                {
                    "Date": ["2026-05-20 09:30:00"],
                    "Open": [10.0],
                    "High": [10.2],
                    "Low": [9.8],
                    "Close": [10.1],
                    "Volume": [100],
                }
            )

        with (
            patch.dict("os.environ", {}, clear=True),
            patch("strategy_studio.domains.market_data.adapters.yahoo._load_from_yfinance", side_effect=fake_loader),
        ):
            frame = download_price_bars(symbol="1810.HK", interval="15m", period="60d")

        self.assertEqual(captured["proxy"], DEFAULT_YAHOO_PROXY)
        self.assertEqual(len(frame), 1)

    def test_download_price_bars_allows_intraday_start_range_for_incremental_sync(self) -> None:
        captured: dict[str, object] = {}

        def fake_loader(**kwargs: object) -> pd.DataFrame:
            captured.update(kwargs)
            return pd.DataFrame(
                {
                    "Date": ["2026-06-09 10:30:00"],
                    "Open": [10.0],
                    "High": [10.2],
                    "Low": [9.8],
                    "Close": [10.1],
                    "Volume": [100],
                }
            )

        with patch("strategy_studio.domains.market_data.adapters.yahoo._load_from_yfinance", side_effect=fake_loader):
            frame = download_price_bars(
                symbol="1810.HK",
                interval="15m",
                start_date="2026-06-07 10:30:00",
            )

        self.assertEqual(captured["start_date"], "2026-06-07 10:30:00")
        self.assertIsNone(captured["period"])
        self.assertEqual(len(frame), 1)

    def test_load_from_yfinance_converts_intraday_start_string_to_datetime(self) -> None:
        frame = pd.DataFrame(
            {
                "Open": [10.0],
                "High": [10.2],
                "Low": [9.8],
                "Close": [10.1],
                "Volume": [100],
            },
            index=pd.to_datetime(["2026-06-09 10:30:00"]),
        )

        with patch("strategy_studio.domains.market_data.adapters.yahoo.yf.download", return_value=frame) as mock_download:
            normalized = download_price_bars(
                symbol="SPY",
                interval="1m",
                start_date="2026-06-07 10:30:00",
            )

        self.assertEqual(len(normalized), 1)
        self.assertIsInstance(mock_download.call_args.kwargs["start"], datetime)

    def test_load_from_yfinance_raises_shared_yfinance_error_before_normalize(self) -> None:
        with (
            patch("strategy_studio.domains.market_data.adapters.yahoo.yf.download", return_value=pd.DataFrame()),
            patch.dict(
                "strategy_studio.domains.market_data.adapters.yahoo.yf_shared._ERRORS",
                {"9630.HK": "9630.HK: Period 'max' is invalid, must be one of: 1d, 5d"},
                clear=True,
            ),
        ):
            with self.assertRaisesRegex(RuntimeError, "Period 'max' is invalid"):
                _load_from_yfinance(symbol="9630.HK", interval="1d", period="max")

    def test_download_price_bars_does_not_inject_proxy_env_defaults(self) -> None:
        with (
            patch.dict("os.environ", {}, clear=True) as patched_env,
            patch(
                "strategy_studio.domains.market_data.adapters.yahoo._load_from_yfinance",
                return_value=pd.DataFrame(
                    {
                        "Date": ["2026-05-20"],
                        "Open": [10.0],
                        "High": [10.2],
                        "Low": [9.8],
                        "Close": [10.1],
                        "Volume": [100],
                    }
                ),
            ),
        ):
            download_price_bars(symbol="1810.HK", interval="1d")

            self.assertNotIn("https_proxy", patched_env)
            self.assertNotIn("http_proxy", patched_env)
            self.assertNotIn("all_proxy", patched_env)

    def test_download_price_bars_stops_when_yahoo_fails(self) -> None:
        with patch("strategy_studio.domains.market_data.adapters.yahoo._load_from_yfinance", side_effect=RuntimeError("rate limited")):
            with self.assertRaisesRegex(ValueError, "Yahoo 行情下载失败"):
                download_price_bars(
                    symbol="1810.HK",
                    interval="15m",
                    period="60d",
                    proxy="http://127.0.0.1:7897",
                )

    def test_download_price_bars_retries_transient_empty_response_before_success(self) -> None:
        with patch(
            "strategy_studio.domains.market_data.adapters.yahoo._load_from_yfinance",
            side_effect=[
                ValueError("Yahoo 返回空数据，无法继续处理。"),
                pd.DataFrame(
                    {
                        "Date": ["2026-05-20 09:30:00"],
                        "Open": [10.0],
                        "High": [10.2],
                        "Low": [9.8],
                        "Close": [10.1],
                        "Volume": [100],
                    }
                ),
            ],
        ) as mock_loader:
            frame = download_price_bars(symbol="SPY", interval="15m", period="60d")

        self.assertEqual(mock_loader.call_count, 2)
        self.assertEqual(len(frame), 1)

    def test_download_price_bars_retries_transient_tls_handshake_error(self) -> None:
        tls_error = RuntimeError(
            "SSLError('Failed to perform, curl: (35) TLS connect error: "
            "OPENSSL_internal:invalid library (0)')"
        )
        with patch(
            "strategy_studio.domains.market_data.adapters.yahoo._load_from_yfinance",
            side_effect=[
                tls_error,
                pd.DataFrame(
                    {
                        "Date": ["2026-07-21"],
                        "Open": [10.0],
                        "High": [10.2],
                        "Low": [9.8],
                        "Close": [10.1],
                        "Volume": [100],
                    }
                ),
            ],
        ) as mock_loader:
            frame = download_price_bars(symbol="000001.SZ", interval="1d", period="5d")

        self.assertEqual(mock_loader.call_count, 2)
        self.assertEqual(len(frame), 1)

    def test_download_price_bars_falls_back_from_daily_max_period_to_explicit_start(self) -> None:
        with patch(
            "strategy_studio.domains.market_data.adapters.yahoo._load_from_yfinance",
            side_effect=[
                RuntimeError("9630.HK: Period 'max' is invalid, must be one of: 1d, 5d"),
                pd.DataFrame(
                    {
                        "Date": ["2026-05-20"],
                        "Open": [10.0],
                        "High": [10.2],
                        "Low": [9.8],
                        "Close": [10.1],
                        "Volume": [100],
                    }
                ),
            ],
        ) as mock_loader:
            frame = download_price_bars(symbol="9630.HK", interval="1d")

        self.assertEqual(mock_loader.call_count, 2)
        first_call = mock_loader.call_args_list[0].kwargs
        second_call = mock_loader.call_args_list[1].kwargs
        self.assertEqual(first_call["period"], DEFAULT_DAILY_PERIOD)
        self.assertIsNone(first_call["start_date"])
        self.assertIsNone(second_call["period"])
        self.assertRegex(str(second_call["start_date"]), r"^\d{4}-\d{2}-\d{2}$")
        self.assertIsNone(second_call["end_date"])
        self.assertEqual(len(frame), 1)

    def test_download_price_bars_marks_intraday_no_data_as_skippable(self) -> None:
        with patch(
            "strategy_studio.domains.market_data.adapters.yahoo._load_from_yfinance",
            side_effect=RuntimeError(
                'YFPricesMissingError("possibly delisted; no price data found (period=7d)")'
            ),
        ):
            with self.assertRaises(YahooDownloadError) as context:
                download_price_bars(symbol="2940.HK", interval="1m", period="7d")

        error = context.exception
        self.assertEqual(error.code, "no_intraday_data")
        self.assertTrue(error.no_data)
        self.assertTrue(error.skippable)
        self.assertIn("当前未提供该标的的 1m 数据", str(error))

    def test_download_price_bars_marks_daily_missing_timezone_as_skippable_no_data(self) -> None:
        with patch(
            "strategy_studio.domains.market_data.adapters.yahoo._load_from_yfinance",
            side_effect=RuntimeError(
                "YFTzMissingError('$600837.SS: possibly delisted; no timezone found')"
            ),
        ):
            with self.assertRaises(YahooDownloadError) as context:
                download_price_bars(symbol="600837.SS", interval="1d")

        error = context.exception
        self.assertEqual(error.code, "no_yahoo_data")
        self.assertTrue(error.no_data)
        self.assertTrue(error.skippable)
        self.assertIn("当前未提供该标的的 1d 数据", str(error))

if __name__ == "__main__":
    unittest.main()
