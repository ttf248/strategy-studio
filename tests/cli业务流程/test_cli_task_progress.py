from __future__ import annotations

import os
import unittest
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import patch

from strategy_studio.cli.task_progress import CliTaskProgress


class CliTaskProgressTests(unittest.TestCase):
    def _plain_progress(self) -> CliTaskProgress:
        progress = CliTaskProgress()
        progress._rich_available = False
        progress._progress = None
        progress._console = None
        return progress

    def test_plain_progress_prints_only_when_description_changes(self) -> None:
        output = StringIO()
        progress = self._plain_progress()

        with redirect_stdout(output):
            handle = progress.add_task("批量行情排队", total=100.0)
            progress.update(handle, completed=1.0, description="批量行情排队")
            progress.update(handle, completed=2.0, description="合约池 A：下载中")
            progress.update(handle, completed=3.0, description="合约池 A：下载中")
            progress.update(handle, completed=4.0, description="合约池 A：计算信号")

        self.assertEqual(
            output.getvalue().splitlines(),
            ["[开始] 批量行情排队", "合约池 A：下载中", "合约池 A：计算信号"],
        )

    def test_plain_progress_finish_does_not_repeat_last_description(self) -> None:
        output = StringIO()
        progress = self._plain_progress()

        with redirect_stdout(output):
            handle = progress.add_task("任务启动", total=100.0)
            progress.update(handle, completed=100.0, description="任务完成")
            progress.finish(handle, message="任务完成")

        self.assertEqual(output.getvalue().splitlines(), ["[开始] 任务启动", "任务完成"])

    def test_plain_progress_declines_live_dashboard_for_log_compatibility(self) -> None:
        progress = self._plain_progress()

        rendered = progress.update_derivative_dashboard(
            {"task_name": "每日任务", "overall_completed": 1, "overall_total": 10}
        )

        self.assertFalse(rendered)

    def test_tty_progress_builds_fixed_derivative_dashboard(self) -> None:
        with patch.dict(os.environ, {"TERM": "xterm"}), patch("strategy_studio.cli.task_progress.sys.stdout.isatty", return_value=True):
            progress = CliTaskProgress()

        self.assertTrue(progress._rich_available)
        self.assertTrue(
            progress.update_derivative_dashboard(
                {
                    "task_name": "每日任务",
                    "phase": "派生 3/4 · 内存计算",
                    "overall_completed": 30,
                    "overall_total": 100,
                    "calculated": 30,
                    "calculation_total": 100,
                    "calculation_eta": "预计剩余 1分00秒",
                    "resources": "CPU 系统 10%",
                },
                force=True,
            )
        )
        rendered = progress._build_derivative_dashboard()
        self.assertIsNotNone(rendered)

    def test_tty_progress_keeps_recent_messages_in_fixed_events_panel(self) -> None:
        with patch.dict(os.environ, {"TERM": "xterm"}), patch("strategy_studio.cli.task_progress.sys.stdout.isatty", return_value=True):
            progress = CliTaskProgress()

        for index in range(8):
            progress.print(f"阶段事件 {index}")

        self.assertEqual(progress._events, [f"阶段事件 {index}" for index in range(2, 8)])
        self.assertIsNotNone(progress._build_events_panel())

    def test_plain_operation_keeps_existing_stdout_contract(self) -> None:
        output = StringIO()
        progress = self._plain_progress()

        with redirect_stdout(output):
            with progress.operation("同步行情"):
                print("原有结果行")

        self.assertEqual(output.getvalue().splitlines(), ["原有结果行"])


if __name__ == "__main__":
    unittest.main()
