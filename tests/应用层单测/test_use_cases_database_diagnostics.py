"""use_cases.database_diagnostics 契约测试。"""

from __future__ import annotations

from typing import Any

import pytest


@pytest.fixture()
def captured(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    bag: dict[str, Any] = {}

    def fake_diag() -> dict[str, Any]:
        bag["called"] = True
        return {"status": "ok", "database_exists": True}

    from strategy_studio.application.use_cases import database_diagnostics as db_uc

    monkeypatch.setattr(db_uc, "fetch_database_diagnostics", fake_diag)
    return bag


def test_check_database_passes_through(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.database_diagnostics import check_database

    payload = check_database()
    assert captured["called"] is True
    assert payload == {"status": "ok", "database_exists": True}