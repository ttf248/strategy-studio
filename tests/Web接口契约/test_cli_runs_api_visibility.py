from __future__ import annotations

import unittest

from fastapi.testclient import TestClient

from strategy_studio.api.app import create_app


class CliRunsApiVisibilityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(create_app())

    def tearDown(self) -> None:
        self.client.close()

    def test_task_runs_list_is_not_exposed_in_web_api(self) -> None:
        response = self.client.get("/api/task-runs?limit=50")

        self.assertEqual(response.status_code, 404)

    def test_task_run_detail_is_not_exposed_in_web_api(self) -> None:
        response = self.client.get("/api/task-runs/cli-1234567890-abcd")

        self.assertEqual(response.status_code, 404)
