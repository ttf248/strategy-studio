"""cli._presenters 数据库回测输出格式化单测。

锁定 :func:`format_database_backtest_run_lines` 与
:func:`format_database_backtest_batch_row_lines` 的文本契约：

- 成功行：sync summary + job summary + 提示；
- 失败行：sync summary + job 失败原因 + 缺失 backtest 提示；
- batch 单条结果行：symbol / strategy / status / job_id / report_ids /
  error。
"""

from __future__ import annotations

import unittest


class FormatDatabaseBacktestRunLinesTests(unittest.TestCase):
    def test_renders_sync_summary_when_job_succeeded(self) -> None:
        from strategy_studio.cli._presenters import format_database_backtest_run_lines

        sync_result = {"run_id": 12, "bars_inserted": 200, "bars_updated": 4}
        job_payload = {
            "id": 7,
            "status": "succeeded",
            "reports": [{"id": 41}, {"id": 42}],
            "error_message": "",
        }
        lines = format_database_backtest_run_lines(sync_result, job_payload)
        joined = "\n".join(lines)
        self.assertIn("数据库行情同步完成: run_id=12 inserted=200 updated=4", lines)
        self.assertIn(
            "数据库回测完成: job_id=7 report_ids=41,42",
            joined,
        )
        self.assertIn("结果已写入数据库", joined)

    def test_renders_failed_lines_with_error_message(self) -> None:
        from strategy_studio.cli._presenters import format_database_backtest_run_lines

        sync_result = {"run_id": 5, "bars_inserted": 0, "bars_updated": 0}
        job_payload = {
            "id": 9,
            "status": "failed",
            "reports": [],
            "error_message": "Yahoo 行情缺失",
        }
        lines = format_database_backtest_run_lines(sync_result, job_payload)
        joined = "\n".join(lines)
        self.assertIn("数据库回测失败: job_id=9 error=Yahoo 行情缺失", joined)
        # 没有报告时使用 none 占位（防止空字符串迷惑运维）
        self.assertNotIn("report_ids=,", joined)

    def test_missing_report_list_renders_none(self) -> None:
        from strategy_studio.cli._presenters import format_database_backtest_run_lines

        sync_result = {"run_id": 1, "bars_inserted": 1, "bars_updated": 0}
        job_payload = {"id": 3, "status": "succeeded", "reports": None, "error_message": ""}
        joined = "\n".join(
            format_database_backtest_run_lines(sync_result, job_payload)
        )
        self.assertIn("report_ids=none", joined)


class FormatDatabaseBacktestBatchRowLinesTests(unittest.TestCase):
    def test_renders_row_with_failure_marker(self) -> None:
        from strategy_studio.cli._presenters import format_database_backtest_batch_row_lines

        row = {
            "Symbol": "1810.HK",
            "Strategy": "网格",
            "Status": "failed",
            "JobId": "",
            "ReportIds": "",
            "Error": "Yahoo 拉取失败",
        }
        line = format_database_backtest_batch_row_lines(row)
        self.assertIn("1810.HK", line)
        self.assertIn("strategy=网格", line)
        self.assertIn("status=failed", line)
        # JobId 为空时显示 - 而不是空字符串，便于运维一眼看出无 job
        self.assertIn("job_id=-", line)
        self.assertIn("report_ids=-", line)
        self.assertIn("error=Yahoo 拉取失败", line)

    def test_renders_row_with_succeeded_marker(self) -> None:
        from strategy_studio.cli._presenters import format_database_backtest_batch_row_lines

        row = {
            "Symbol": "SPY",
            "Strategy": "网格",
            "Status": "succeeded",
            "JobId": "12",
            "ReportIds": "41",
            "Error": "",
        }
        line = format_database_backtest_batch_row_lines(row)
        self.assertIn("status=succeeded", line)
        self.assertIn("job_id=12", line)
        self.assertIn("report_ids=41", line)


if __name__ == "__main__":
    unittest.main()
