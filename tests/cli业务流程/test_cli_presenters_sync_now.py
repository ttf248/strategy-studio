"""cli._presenters.format_sync_result_lines 单测。

把 ``handle_sync_now`` 里 30+ 行 ``message_parts.append(...)`` 拼装逻辑
提到 presenter：

- 必出：provider / mode / symbols / status / inserted / updated；
- 有 run_id 时插入到第 3 位；
- 有 ingestion_job_id / ingestion_job_ids / child_ingestion_job_ids 时
  追加；
- symbol_set 非空时追加；
- error_message 非空时追加。
"""

from __future__ import annotations

import unittest


class FormatSyncResultLinesTests(unittest.TestCase):
    def test_minimal_payload_renders_core_fields(self) -> None:
        from strategy_studio.cli._presenters import format_sync_result_lines

        payload = {
            "provider": "yahoo",
            "mode": "single",
            "symbols_count": 1,
            "status": "succeeded",
            "bars_inserted": 10,
            "bars_updated": 5,
        }
        line = format_sync_result_lines(payload)
        for key in (
            "provider=yahoo",
            "mode=single",
            "symbols=1",
            "status=succeeded",
            "inserted=10",
            "updated=5",
        ):
            self.assertIn(key, line)

    def test_run_id_inserts_after_provider(self) -> None:
        from strategy_studio.cli._presenters import format_sync_result_lines

        payload = {
            "provider": "yahoo",
            "mode": "single",
            "symbols_count": 1,
            "status": "succeeded",
            "bars_inserted": 0,
            "bars_updated": 0,
            "run_id": 42,
        }
        line = format_sync_result_lines(payload)
        self.assertLess(line.index("provider=yahoo"), line.index("run_id=42"))

    def test_ingestion_job_ids_join_with_commas(self) -> None:
        from strategy_studio.cli._presenters import format_sync_result_lines

        payload = {
            "provider": "yahoo",
            "mode": "single",
            "symbols_count": 1,
            "status": "succeeded",
            "bars_inserted": 0,
            "bars_updated": 0,
            "ingestion_job_ids": [1, 2, 3],
        }
        line = format_sync_result_lines(payload)
        self.assertIn("ingestion_job_ids=1,2,3", line)

    def test_child_ids_omitted_when_ingestion_job_ids_present(self) -> None:
        from strategy_studio.cli._presenters import format_sync_result_lines

        payload = {
            "provider": "yahoo",
            "mode": "single",
            "symbols_count": 1,
            "status": "succeeded",
            "bars_inserted": 0,
            "bars_updated": 0,
            "ingestion_job_ids": [1],
            "child_ingestion_job_ids": [2, 3],
        }
        line = format_sync_result_lines(payload)
        self.assertIn("ingestion_job_ids=1", line)
        self.assertNotIn("child_ingestion_job_ids", line)

    def test_error_message_renders(self) -> None:
        from strategy_studio.cli._presenters import format_sync_result_lines

        payload = {
            "provider": "yahoo",
            "mode": "single",
            "symbols_count": 0,
            "status": "failed",
            "bars_inserted": 0,
            "bars_updated": 0,
            "error_message": "网络异常",
        }
        line = format_sync_result_lines(payload)
        self.assertIn("error=网络异常", line)


class SyncResultExitCodeTests(unittest.TestCase):
    def test_returns_zero_for_succeeded_status(self) -> None:
        from strategy_studio.cli._presenters import sync_result_exit_code

        self.assertEqual(sync_result_exit_code({"status": "succeeded"}), 0)
        self.assertEqual(sync_result_exit_code({"status": "completed"}), 0)

    def test_returns_one_for_anything_else(self) -> None:
        from strategy_studio.cli._presenters import sync_result_exit_code

        self.assertEqual(sync_result_exit_code({"status": "failed"}), 1)
        self.assertEqual(sync_result_exit_code({}), 1)