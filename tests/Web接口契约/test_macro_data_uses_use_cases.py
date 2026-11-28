"""验证 macro_data 路由已经走 application.use_cases.macro_data。"""

from __future__ import annotations

import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from strategy_studio.api.app import create_app


class MacroDataUsesUseCasesTests(unittest.TestCase):
    def test_series_endpoint_uses_use_case(self) -> None:
        expected = [{"key": "cpi"}]
        with patch(
            "strategy_studio.application.use_cases.macro_data.fetch_macro_series_catalog",
            return_value=expected,
        ) as mock:
            response = TestClient(create_app()).get("/api/macro-data/series")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), expected)
        mock.assert_called_once_with()

    def test_workspace_endpoint_uses_use_case(self) -> None:
        expected = {
            "series": [{"key": "cpi"}],
            "chart_summary": {"cpi": {"last": 1.0}},
        }
        with patch(
            "strategy_studio.application.use_cases.macro_data.get_macro_workspace",
            return_value=expected,
        ) as mock:
            response = TestClient(create_app()).get("/api/macro-data/workspace")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), expected)
        mock.assert_called_once_with()

    def test_chart_summary_endpoint_uses_use_case(self) -> None:
        expected = {"cpi": {"last": 2.0}}
        with patch(
            "strategy_studio.application.use_cases.macro_data.fetch_macro_chart_summary",
            return_value=expected,
        ) as mock:
            response = TestClient(create_app()).get("/api/macro-data/chart-summary")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), expected)
        mock.assert_called_once_with()

    def test_points_endpoint_uses_use_case(self) -> None:
        expected = {"points": [1, 2, 3]}
        with patch(
            "strategy_studio.application.use_cases.macro_data.fetch_macro_points",
            return_value=expected,
        ) as mock:
            response = TestClient(create_app()).get(
                "/api/macro-data/points?series_key=cpi&start=2024-01-01&end=2024-12-31&limit=50"
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), expected)
        mock.assert_called_once_with(
            series_key="cpi", start="2024-01-01", end="2024-12-31", limit=50
        )