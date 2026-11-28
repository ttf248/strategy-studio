"""_presenters.format_platform_runtime_status_lines 单测。

把 ``handle_check_runtime`` 内的 60+ 行 inline print 收敛到 presenter：

- api / frontend / database / queue / market_data_runtime 各段按现状折叠；
- ``running_services`` 已由调用方算好（用 ``running_heartbeat_services``），
  presenter 不重复 SQL/心跳解析，保持纯函数；
- 缺字段统一兜底（'unknown' / '-' / 0），保证 payload 字段缺失时不会崩；
- 当 heartbeats 列表为空时打印 "当前没有可见心跳记录。"。
"""

from __future__ import annotations

import unittest


class FormatPlatformRuntimeStatusLinesTests(unittest.TestCase):
    def _payload(self) -> dict[str, object]:
        return {
            "api": {"status": "ok", "base_url": "http://api"},
            "frontend": {"status": "ok", "base_url": "http://ui"},
            "database": {
                "status": "ok",
                "configured_database": "ss",
                "migration_state": "head",
                "url": "postgresql://localhost/ss",
            },
            "heartbeats": [
                {"service_name": "worker", "status": "running", "age_seconds": 1.2, "pid": 999, "last_seen_at": "now"},
            ],
            "queue": {"queued": 1, "running": 2, "cancel_requested": 0, "cancelled": 0, "succeeded": 5, "failed": 0},
            "market_data_runtime": {
                "yahoo": {
                    "status": "ok",
                    "default_symbol_set": "nasdaq_100",
                    "proxy_configured": True,
                    "proxy_source": "env",
                    "system_proxy_candidate": "http://proxy.local:8080",
                    "system_proxy_source": "env",
                    "system_proxy_enabled": True,
                    "warning_message": "rate-limited",
                },
            },
        }

    def test_renders_known_sections(self) -> None:
        from strategy_studio.cli._presenters import (
            format_platform_runtime_status_lines,
            running_heartbeat_services,
        )

        payload = self._payload()
        lines = format_platform_runtime_status_lines(
            payload,
            running_services=running_heartbeat_services(payload),
        )

        joined = "\n".join(lines)
        self.assertIn("平台运行态检查：", joined)
        self.assertIn("API：ok http://api", joined)
        self.assertIn("Frontend：ok http://ui", joined)
        self.assertIn("数据库：ok db=ss migration=head", joined)
        self.assertIn("数据库连接：postgresql://localhost/ss", joined)
        self.assertIn("worker: status=running", joined)
        self.assertIn("queued=1 running=2", joined)
        self.assertIn("Yahoo：ok default_symbol_set=nasdaq_100", joined)
        self.assertIn("proxy_configured=True", joined)
        self.assertIn("Yahoo 代理候选：", joined)
        self.assertIn("Yahoo 提示：rate-limited", joined)

    def test_missing_heartbeats_falls_back_to_message(self) -> None:
        from strategy_studio.cli._presenters import (
            format_platform_runtime_status_lines,
        )

        payload = self._payload()
        payload["heartbeats"] = []
        lines = format_platform_runtime_status_lines(payload, running_services=set())

        joined = "\n".join(lines)
        self.assertIn("当前没有可见心跳记录。", joined)
        self.assertIn("缺失后台服务：worker", joined)

    def test_handles_missing_top_level_keys(self) -> None:
        from strategy_studio.cli._presenters import (
            format_platform_runtime_status_lines,
        )

        lines = format_platform_runtime_status_lines({}, running_services=set())

        joined = "\n".join(lines)
        # 缺 api/frontend/database 时不应抛错，所有状态用 unknown
        self.assertIn("API：unknown", joined)
        self.assertIn("Frontend：unknown", joined)
        self.assertIn("数据库：unknown", joined)
        self.assertIn("Yahoo：unknown", joined)
        self.assertIn("当前没有可见心跳记录。", joined)


if __name__ == "__main__":
    unittest.main()
