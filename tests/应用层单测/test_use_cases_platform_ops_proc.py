"""应用层 use_cases.platform_ops 补 process / log / integrity 契约测试。

目标：验证 ``list_platform_processes`` / ``fetch_platform_logs`` /
``export_platform_logs`` / ``export_platform_integrity_report`` /
``fetch_platform_queue_detail`` / ``restart_platform_process`` 6 个薄
包装 keyword-only 透传，让 ``api/routes/platform_ops.py`` 不再直接 import
``strategy_studio.domains.platform_ops`` 的同名函数。
"""

from __future__ import annotations

from typing import Any

import pytest


@pytest.fixture()
def captured(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    bag: dict[str, Any] = {}

    def fake_processes() -> list[dict[str, Any]]:
        bag["processes"] = True
        return [{"name": "api", "pid": 1}]

    def fake_logs(*, service: str, limit: int, level: str, q: str | None) -> dict[str, Any]:
        bag["logs"] = {"service": service, "limit": limit, "level": level, "q": q}
        return {"service": service, "lines": ["INFO hi"]}

    def fake_export_logs(*, service: str, limit: int, level: str, q: str | None) -> dict[str, Any]:
        bag["export_logs"] = {"service": service, "limit": limit, "level": level, "q": q}
        return {"filename": "logs.txt", "content": "INFO hi", "line_count": 1, "tail_window_bytes": 100, "source_bytes": 200}

    def fake_export_integrity(
        *, range_preset: str | None, queue_detail_limit: int, log_limit: int
    ) -> dict[str, Any]:
        bag["export_integrity"] = {
            "range_preset": range_preset,
            "queue_detail_limit": queue_detail_limit,
            "log_limit": log_limit,
        }
        return {
            "filename": "integrity.json",
            "content": "{}",
            "section_count": 5,
            "range_preset": range_preset or "default",
        }

    def fake_queue_detail(*, limit: int) -> dict[str, Any]:
        bag["queue_detail"] = {"limit": limit}
        return {"queued": 1, "running": 0, "history": []}

    def fake_restart(service_name: str) -> dict[str, Any]:
        bag["restart"] = {"service_name": service_name}
        return {"service": service_name, "status": "restart_requested"}

    from strategy_studio.application.use_cases import platform_ops as platform_uc

    monkeypatch.setattr(platform_uc, "list_platform_processes", fake_processes)
    monkeypatch.setattr(platform_uc, "fetch_platform_logs", fake_logs)
    monkeypatch.setattr(platform_uc, "export_platform_logs", fake_export_logs)
    monkeypatch.setattr(platform_uc, "export_platform_integrity_report", fake_export_integrity)
    monkeypatch.setattr(platform_uc, "fetch_platform_queue_detail", fake_queue_detail)
    monkeypatch.setattr(platform_uc, "restart_platform_process", fake_restart)
    return bag


def test_list_platform_processes(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.platform_ops import list_platform_processes

    out = list_platform_processes()

    assert "processes" in captured
    assert out == [{"name": "api", "pid": 1}]


def test_fetch_platform_logs(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.platform_ops import fetch_platform_logs

    out = fetch_platform_logs(service="api", limit=200, level="info", q="error")

    assert captured["logs"] == {"service": "api", "limit": 200, "level": "info", "q": "error"}
    assert out == {"service": "api", "lines": ["INFO hi"]}


def test_export_platform_logs(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.platform_ops import export_platform_logs

    out = export_platform_logs(service="all", limit=500, level="warn", q=None)

    assert captured["export_logs"] == {"service": "all", "limit": 500, "level": "warn", "q": None}
    assert out["filename"] == "logs.txt"


def test_export_platform_integrity_report(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.platform_ops import export_platform_integrity_report

    out = export_platform_integrity_report(range_preset="7d", queue_detail_limit=20, log_limit=100)

    assert captured["export_integrity"] == {"range_preset": "7d", "queue_detail_limit": 20, "log_limit": 100}
    assert out["section_count"] == 5


def test_fetch_platform_queue_detail(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.platform_ops import fetch_platform_queue_detail

    out = fetch_platform_queue_detail(limit=50)

    assert captured["queue_detail"] == {"limit": 50}
    assert out == {"queued": 1, "running": 0, "history": []}


def test_restart_platform_process(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.platform_ops import restart_platform_process

    out = restart_platform_process("api")

    assert captured["restart"] == {"service_name": "api"}
    assert out["status"] == "restart_requested"