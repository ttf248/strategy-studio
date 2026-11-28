from __future__ import annotations

from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

from strategy_studio.cli.task_scheduler import (
    due_schedules,
    format_schedule_notification,
    load_cli_schedule_plan,
    run_schedule_loop,
)
from strategy_studio.notifications.feishu import FeishuNotifier, FeishuSettings


class CliSchedulerConfigTests(unittest.TestCase):
    def test_load_cli_schedule_plan_resolves_fixed_times_and_relative_configs(self) -> None:
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            task_config = root / "daily.yaml"
            task_config.write_text("version: 1\ntasks:\n  - kind: instrument_pipeline\n    name: 下载\n    symbol: SPY\n", encoding="utf-8")
            schedule_config = root / "schedules.yaml"
            schedule_config.write_text(
                "\n".join(
                    [
                        "version: 1",
                        "timezone: Asia/Shanghai",
                        "defaults:",
                        "  max_processes: 4",
                        "  poll_interval: 0.5",
                        "schedules:",
                        "  - name: 每日任务",
                        "    config: daily.yaml",
                        "    weekdays: [mon, wed, fri]",
                        "    times: ['09:10', '15:45']",
                    ]
                ),
                encoding="utf-8",
            )

            plan = load_cli_schedule_plan(schedule_config)

        self.assertEqual(plan.timezone, "Asia/Shanghai")
        self.assertEqual(plan.defaults.max_processes, 4)
        self.assertEqual(plan.defaults.poll_interval, 0.5)
        self.assertEqual(len(plan.schedules), 1)
        task = plan.schedules[0]
        self.assertEqual(task.config, task_config.resolve())
        self.assertEqual(task.weekdays, (0, 2, 4))
        self.assertEqual([item.strftime("%H:%M") for item in task.times], ["09:10", "15:45"])

    def test_due_schedules_skips_disabled_and_deduplicates_current_minute(self) -> None:
        with TemporaryDirectory() as temp_dir:
            schedule_config = Path(temp_dir) / "schedules.yaml"
            schedule_config.write_text(
                "\n".join(
                    [
                        "version: 1",
                        "schedules:",
                        "  - name: 启用任务",
                        "    config: task.yaml",
                        "    weekdays: [thu]",
                        "    times: ['09:10']",
                        "  - name: 关闭任务",
                        "    enabled: false",
                        "    config: disabled.yaml",
                        "    times: ['09:10']",
                    ]
                ),
                encoding="utf-8",
            )
            plan = load_cli_schedule_plan(schedule_config)

        now = datetime(2026, 7, 2, 9, 10, tzinfo=ZoneInfo("Asia/Shanghai"))
        first_due = due_schedules(plan, now, set())
        self.assertEqual([item[0].name for item in first_due], ["启用任务"])
        triggered = {first_due[0][1]}
        self.assertEqual(due_schedules(plan, now, triggered), [])

    def test_run_schedule_loop_once_executes_due_task_and_sends_notification(self) -> None:
        class FakeNotifier:
            def __init__(self) -> None:
                self.messages: list[str] = []

            def send_text(self, text: str) -> bool:
                self.messages.append(text)
                return True

        with TemporaryDirectory() as temp_dir:
            schedule_config = Path(temp_dir) / "schedules.yaml"
            schedule_config.write_text(
                "\n".join(
                    [
                        "version: 1",
                        "timezone: Asia/Shanghai",
                        "schedules:",
                        "  - name: 当前分钟任务",
                        "    config: task.yaml",
                        "    times: ['09:10']",
                    ]
                ),
                encoding="utf-8",
            )
            plan = load_cli_schedule_plan(schedule_config)
        fake_notifier = FakeNotifier()

        with patch(
            "strategy_studio.cli.task_commands.run_cli_task_config",
            return_value={
                "status": "succeeded",
                "run_key": "cli-1",
                "summary": {"run_summary": {"total_items": 2, "completed_items": 2, "failed_items": 0}},
            },
        ) as mock_run:
            exit_code = run_schedule_loop(
                plan,
                poll_seconds=1,
                once=True,
                now_fn=lambda tz: datetime(2026, 7, 2, 9, 10, tzinfo=tz),
                notifier=fake_notifier,  # type: ignore[arg-type]
            )

        self.assertEqual(exit_code, 0)
        self.assertEqual(mock_run.call_count, 1)
        self.assertEqual(len(fake_notifier.messages), 1)
        self.assertIn("当前分钟任务", fake_notifier.messages[0])
        self.assertIn("cli-1", fake_notifier.messages[0])


class FeishuNotifierTests(unittest.TestCase):
    def test_send_text_fetches_token_and_sends_group_message(self) -> None:
        class FakeResponse:
            def __init__(self, payload: dict[str, object]) -> None:
                self.payload = payload

            def raise_for_status(self) -> None:
                return None

            def json(self) -> dict[str, object]:
                return self.payload

        class FakeSession:
            def __init__(self) -> None:
                self.calls: list[tuple[str, dict[str, object]]] = []

            def post(self, url: str, **kwargs):
                self.calls.append((url, kwargs))
                if "tenant_access_token" in url:
                    return FakeResponse({"code": 0, "tenant_access_token": "tenant-token", "expire": 7200})
                return FakeResponse({"code": 0, "data": {"message_id": "msg-id"}})

        session = FakeSession()
        notifier = FeishuNotifier(
            FeishuSettings(
                enabled=True,
                app_id="cli_xxx",
                app_secret="secret",
                chat_id="oc_xxx",
            ),
            session=session,  # type: ignore[arg-type]
        )

        sent = notifier.send_text("任务完成")

        self.assertTrue(sent)
        self.assertEqual(len(session.calls), 2)
        self.assertIn("tenant_access_token", session.calls[0][0])
        self.assertIn("receive_id_type=chat_id", session.calls[1][0])
        self.assertEqual(session.calls[1][1]["headers"]["Authorization"], "Bearer tenant-token")

    def test_format_schedule_notification_includes_summary(self) -> None:
        with TemporaryDirectory() as temp_dir:
            schedule_config = Path(temp_dir) / "schedules.yaml"
            schedule_config.write_text(
                "version: 1\nschedules:\n  - name: 通知任务\n    config: task.yaml\n    times: ['09:10']\n",
                encoding="utf-8",
            )
            task = load_cli_schedule_plan(schedule_config).schedules[0]
        message = format_schedule_notification(
            task=task,
            result={
                "status": "succeeded",
                "run_key": "cli-key",
                "summary": {"run_summary": {"total_items": 3, "completed_items": 2, "failed_items": 1}},
            },
            started_at=datetime(2026, 7, 2, 9, 10, tzinfo=ZoneInfo("Asia/Shanghai")),
            finished_at=datetime(2026, 7, 2, 9, 12, tzinfo=ZoneInfo("Asia/Shanghai")),
        )

        self.assertIn("通知任务", message)
        self.assertIn("run_key: cli-key", message)
        self.assertIn("total=3 succeeded=2 failed=1", message)


if __name__ == "__main__":
    unittest.main()
