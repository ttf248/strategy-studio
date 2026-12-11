from __future__ import annotations

from contextlib import nullcontext
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import pandas as pd
import requests

from strategy_studio.domains.macro_data.adapters import download_macro_series
from strategy_studio.domains.macro_data.catalog import (
    get_macro_series_definition,
    list_macro_series_definitions,
    macro_series_code,
    normalize_macro_series_key,
)


class MacroDataCatalogTests(unittest.TestCase):
    def test_core_macro_series_are_registered(self) -> None:
        keys = {item.series_key for item in list_macro_series_definitions()}

        self.assertIn("usd_cny", keys)
        self.assertIn("hkd_cny", keys)
        self.assertIn("us_treasury_1y", keys)
        self.assertIn("us_treasury_10y", keys)
        self.assertIn("cn_treasury_1y", keys)
        self.assertIn("cn_treasury_10y", keys)

    def test_unknown_macro_series_reports_clear_error(self) -> None:
        with self.assertRaisesRegex(ValueError, "不支持的宏观数据序列"):
            get_macro_series_definition("bad")

    def test_uppercase_series_code_aliases_are_supported(self) -> None:
        self.assertEqual(normalize_macro_series_key("USD_CNY"), "usd_cny")
        self.assertEqual(normalize_macro_series_key("US_10Y_YIELD"), "us_treasury_10y")
        self.assertEqual(macro_series_code("cn_treasury_1y"), "CN_1Y_YIELD")


class MacroDataAdapterTests(unittest.TestCase):
    def setUp(self) -> None:
        from strategy_studio.domains.macro_data import adapters

        adapters._fetch_us_treasury_year_frame.cache_clear()
        adapters._fetch_chinabond_window_records.cache_clear()

    def test_us_treasury_adapter_normalizes_csv_points(self) -> None:
        definition = get_macro_series_definition("us_treasury_10y")
        csv_text = "\n".join(
            [
                'Date,"10 Yr"',
                "06/12/2026,4.48",
                "06/11/2026,.",
                "06/10/2026,4.45",
            ]
        )

        with patch("strategy_studio.domains.macro_data.adapters._download_text_with_fallback", return_value=csv_text):
            points = download_macro_series(definition)

        self.assertEqual(points["data_date"].dt.strftime("%Y-%m-%d").tolist(), ["2026-06-10", "2026-06-12"])
        self.assertEqual(points["value"].tolist(), [4.45, 4.48])

    def test_us_treasury_adapter_requests_recent_yearly_archives(self) -> None:
        definition = get_macro_series_definition("us_treasury_10y")

        with patch("strategy_studio.domains.macro_data.adapters._download_text_with_fallback", return_value='Date,"10 Yr"\n06/10/2026,4.45') as mock_download:
            download_macro_series(definition)

        requested_urls = [call.args[0] for call in mock_download.call_args_list]
        self.assertTrue(any("/2016/all" in url for url in requested_urls))
        self.assertTrue(any("/2026/all" in url for url in requested_urls))

    def test_yahoo_fx_adapter_normalizes_close_column(self) -> None:
        definition = get_macro_series_definition("usd_cny")
        raw = pd.DataFrame(
            {"Close": [7.10, 7.12]},
            index=pd.to_datetime(["2026-01-01", "2026-01-02"]),
        )
        raw.index.name = "Date"

        with patch("strategy_studio.domains.macro_data.adapters.yf.download", return_value=raw):
            points = download_macro_series(definition)

        self.assertEqual(points["data_date"].dt.strftime("%Y-%m-%d").tolist(), ["2026-01-01", "2026-01-02"])
        self.assertEqual(points["value"].tolist(), [7.10, 7.12])

    def test_yahoo_fx_adapter_uses_default_proxy_and_ten_year_period(self) -> None:
        definition = get_macro_series_definition("usd_cny")
        raw = pd.DataFrame(
            {"Close": [7.10]},
            index=pd.to_datetime(["2026-01-01"]),
        )
        raw.index.name = "Date"

        with (
            patch("strategy_studio.domains.macro_data.adapters.resolve_yahoo_proxy", return_value=SimpleNamespace(proxy="http://127.0.0.1:7897", source="default_local")),
            patch("strategy_studio.domains.macro_data.adapters.yf.set_config") as mock_set_config,
            patch("strategy_studio.domains.macro_data.adapters.yf.download", return_value=raw) as mock_download,
        ):
            download_macro_series(definition)

        mock_set_config.assert_called_once_with(proxy="http://127.0.0.1:7897")
        self.assertEqual(mock_download.call_args.kwargs["period"], "10y")

    def test_us_treasury_adapter_limits_points_to_recent_ten_years(self) -> None:
        definition = get_macro_series_definition("us_treasury_10y")
        csv_text = "\n".join(
            [
                'Date,"10 Yr"',
                "01/01/2010,3.12",
                "01/01/2018,2.50",
                "06/10/2026,4.45",
            ]
        )

        with patch("strategy_studio.domains.macro_data.adapters._download_text_with_fallback", return_value=csv_text):
            points = download_macro_series(definition)

        self.assertEqual(points["data_date"].dt.strftime("%Y-%m-%d").tolist(), ["2018-01-01", "2026-06-10"])

    def test_chinabond_adapter_normalizes_json_points(self) -> None:
        definition = get_macro_series_definition("cn_treasury_10y")
        payload = (
            '{"heList":['
            '{"workTime":"2026-06-12","tenYear":"1.74"},'
            '{"workTime":"2026-06-11","tenYear":""},'
            '{"workTime":"2026-06-10","tenYear":"1.75"}'
            "]} "
        )

        with (
            patch("strategy_studio.domains.macro_data.adapters._iter_chinabond_windows", return_value=[(pd.Timestamp("2026-06-01"), pd.Timestamp("2026-06-12"))]),
            patch("strategy_studio.domains.macro_data.adapters._download_text_with_fallback", return_value=payload),
        ):
            points = download_macro_series(definition)

        self.assertEqual(points["data_date"].dt.strftime("%Y-%m-%d").tolist(), ["2026-06-10", "2026-06-12"])
        self.assertEqual(points["value"].tolist(), [1.75, 1.74])

    def test_chinabond_adapter_uses_history_query_endpoint(self) -> None:
        definition = get_macro_series_definition("cn_treasury_1y")

        with (
            patch("strategy_studio.domains.macro_data.adapters._iter_chinabond_windows", return_value=[(pd.Timestamp("2026-06-01"), pd.Timestamp("2026-06-12"))]),
            patch(
                "strategy_studio.domains.macro_data.adapters._download_text_with_fallback",
                return_value='{"heList":[{"workTime":"2026-06-12","oneYear":"1.20","tenYear":"1.74"}]}',
            ) as mock_download,
        ):
            download_macro_series(definition)

        requested_url = mock_download.call_args.args[0]
        self.assertIn("historyQuery", requested_url)
        self.assertIn("gjqx=1", requested_url)
        self.assertEqual(mock_download.call_args.kwargs["method"], "post")

    def test_macro_http_download_falls_back_to_proxy_after_direct_failure(self) -> None:
        from strategy_studio.domains.macro_data import adapters

        with (
            patch.object(adapters, "_download_text_direct", side_effect=requests.ReadTimeout("direct timeout")) as mock_direct,
            patch.object(adapters, "_download_text_via_proxy", return_value="ok") as mock_proxy,
            patch("strategy_studio.domains.macro_data.adapters.resolve_yahoo_proxy", return_value=SimpleNamespace(proxy="http://127.0.0.1:7897", source="default_local")),
        ):
            payload = adapters._download_text_with_fallback("https://example.com/data.csv")

        self.assertEqual(payload, "ok")
        self.assertEqual(mock_direct.call_count, 2)
        mock_proxy.assert_called()


class MacroDataServiceTests(unittest.TestCase):
    def test_batch_sync_keeps_failed_series_visible(self) -> None:
        from strategy_studio.domains.macro_data import service

        def fake_download(definition, *, proxy=None):
            if definition.series_key == "hkd_cny":
                raise RuntimeError("source unavailable")
            return pd.DataFrame([{"data_date": "2026-06-12", "value": 7.18}])

        session = SimpleNamespace(commit=lambda: None, flush=lambda: None)
        run_counter = {"value": 0}

        def fake_create_run(_session, series):
            run_counter["value"] += 1
            return SimpleNamespace(
                id=run_counter["value"],
                series_id=1,
                series_key=series.series_key,
                source_key=series.source_key,
                status="running",
                rows_inserted=0,
                rows_updated=0,
                error_message="",
                started_at=None,
                completed_at=None,
                summary_json={},
            )

        def fake_ensure_series(_session, definition):
            return SimpleNamespace(id=1, series_key=definition.series_key, source_key=definition.source_key)

        with (
            patch.object(service, "open_session", return_value=nullcontext(session)),
            patch.object(service, "ensure_macro_series", side_effect=fake_ensure_series),
            patch.object(service, "create_macro_ingestion_run", side_effect=fake_create_run),
            patch.object(service, "list_already_processed_entities", return_value=set()),
            patch.object(service, "mark_entity_processed"),
            patch.object(service, "download_macro_series", side_effect=fake_download),
            patch.object(service, "upsert_macro_points", return_value=(1, 0)),
        ):
            payload = service.sync_macro_series_batch(["USD_CNY", "HKD_CNY"])

        self.assertEqual(payload["status"], "partially_failed")
        self.assertEqual(payload["failed_count"], 1)
        self.assertEqual([item["series_code"] for item in payload["results"]], ["USD_CNY", "HKD_CNY"])

    def test_batch_sync_skips_series_already_processed_today(self) -> None:
        from strategy_studio.domains.macro_data import service

        session = SimpleNamespace(commit=lambda: None, flush=lambda: None)
        run_counter = {"value": 0}

        def fake_create_run(_session, series):
            run_counter["value"] += 1
            return SimpleNamespace(
                id=run_counter["value"],
                series_id=1,
                series_key=series.series_key,
                source_key=series.source_key,
                status="running",
                rows_inserted=0,
                rows_updated=0,
                error_message="",
                started_at=None,
                completed_at=None,
                summary_json={},
            )

        def fake_ensure_series(_session, definition):
            return SimpleNamespace(
                id=1,
                series_key=definition.series_key,
                series_name=definition.series_name,
                source_key=definition.source_key,
            )

        def fake_processed(_session, *, entity_keys, **_kwargs):
            return {"usd_cny"} if "usd_cny" in entity_keys else set()

        with (
            patch.object(service, "open_session", return_value=nullcontext(session)),
            patch.object(service, "ensure_macro_series", side_effect=fake_ensure_series),
            patch.object(service, "create_macro_ingestion_run", side_effect=fake_create_run),
            patch.object(service, "list_already_processed_entities", side_effect=fake_processed),
            patch.object(service, "download_macro_series", return_value=pd.DataFrame([{"data_date": "2026-06-12", "value": 7.18}])) as mock_download,
            patch.object(service, "upsert_macro_points", return_value=(1, 0)),
            patch.object(service, "mark_entity_processed") as mock_mark_processed,
        ):
            payload = service.sync_macro_series_batch(["USD_CNY", "HKD_CNY"])

        self.assertEqual(payload["status"], "succeeded")
        self.assertEqual(payload["series_skipped_by_process_date"], 1)
        self.assertEqual(payload["skipped_count"], 1)
        self.assertEqual(payload["results"][0]["status"], "skipped")
        self.assertEqual(payload["results"][1]["status"], "succeeded")
        mock_download.assert_called_once()
        mock_mark_processed.assert_called_once()

    def test_fetch_macro_chart_summary_returns_catalog_and_aggregate_fields(self) -> None:
        from strategy_studio.domains.macro_data import service

        catalog = [
            {
                "series_key": "usd_cny",
                "series_code": "USD_CNY",
                "series_name": "美元兑人民币",
                "category": "fx",
                "source_key": "yahoo",
                "point_count": 120,
                "last_data_date": "2026-06-12 00:00:00",
                "last_ingested_at": "2026-06-12 18:40:00+08:00",
            },
            {
                "series_key": "us_treasury_10y",
                "series_code": "US_10Y_YIELD",
                "series_name": "美国10年期国债收益率",
                "category": "yield",
                "source_key": "ustreasury",
                "point_count": 120,
                "last_data_date": "2026-06-12 00:00:00",
                "last_ingested_at": "2026-06-12 18:40:00+08:00",
            },
        ]
        session = SimpleNamespace(commit=lambda: None)

        with (
            patch.object(service, "open_session", return_value=nullcontext(session)),
            patch.object(service, "list_macro_series_definitions", return_value=[]),
            patch.object(service, "list_macro_series", return_value=catalog),
        ):
            payload = service.fetch_macro_chart_summary()

        self.assertEqual(payload["series_count"], 2)
        self.assertEqual(payload["point_count"], 240)
        self.assertEqual(payload["fx_series_count"], 1)
        self.assertEqual(payload["yield_series_count"], 1)
        self.assertEqual(payload["series"], catalog)

    def test_sync_macro_category_uses_predefined_series_group(self) -> None:
        from strategy_studio.domains.macro_data import service

        fake_result = {
            "status": "succeeded",
            "series_count": 4,
            "failed_count": 0,
            "results": [],
        }

        with patch.object(service, "sync_macro_series_batch", return_value=fake_result) as mock_batch:
            payload = service.sync_macro_category("yield")

        self.assertEqual(payload["category"], "yield")
        self.assertEqual(
            payload["series_keys"],
            ["us_treasury_1y", "us_treasury_10y", "cn_treasury_1y", "cn_treasury_10y"],
        )
        mock_batch.assert_called_once_with(
            series_keys=["us_treasury_1y", "us_treasury_10y", "cn_treasury_1y", "cn_treasury_10y"],
            proxy=None,
            requested_via="api",
            manual_trigger=True,
        )

    def test_fetch_macro_points_batch_accepts_uppercase_codes_and_date_window(self) -> None:
        from strategy_studio.domains.macro_data import service

        expected_rows = [
            {
                "series_key": "usd_cny",
                "series_code": "USD_CNY",
                "series_name": "美元兑人民币",
                "category": "fx",
                "unit": "CNY",
                "points": [{"data_date": "2026-06-10 00:00:00", "value": 7.18}],
            }
        ]

        with (
            patch.object(service, "open_session", return_value=nullcontext(object())),
            patch.object(service, "list_macro_points_batch", return_value=expected_rows) as mock_batch,
        ):
            payload = service.fetch_macro_points_batch(
                ["USD_CNY"],
                start="2026-06-01T00:00:00Z",
                end="2026-06-12T00:00:00Z",
                limit=120,
            )

        self.assertEqual(payload["series_count"], 1)
        self.assertEqual(payload["series"], expected_rows)
        _, kwargs = mock_batch.call_args
        self.assertEqual(kwargs["series_keys"], ["USD_CNY"])
        self.assertEqual(kwargs["limit"], 120)
        self.assertEqual(kwargs["start"].isoformat(sep=" "), "2026-06-01 00:00:00")
        self.assertEqual(kwargs["end"].isoformat(sep=" "), "2026-06-12 00:00:00")


if __name__ == "__main__":
    unittest.main()
