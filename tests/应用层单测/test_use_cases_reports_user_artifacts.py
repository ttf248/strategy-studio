"""应用层 use_cases.reports 的扩展契约测试：收藏 / 备注 / 分享。

目标：验证新增的 favorites / notes / shares use_case 透传到对应 domains
函数，没有额外副作用，方便后续把 api/routes/reports.py 的 direct
import 全部收敛到 use_case 层。
"""

from __future__ import annotations

from typing import Any

import pytest


@pytest.fixture()
def captured(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    bag: dict[str, Any] = {}

    def fake_list_favorites(**kwargs: Any) -> list[int]:
        bag["list_favorites"] = kwargs
        return [7, 11]

    def fake_add_favorite(**kwargs: Any) -> dict[str, Any]:
        bag["add_favorite"] = kwargs
        return {"principal_key": kwargs.get("principal_key"), "report_id": kwargs.get("report_id"), "favorited": True}

    def fake_remove_favorite(**kwargs: Any) -> dict[str, Any]:
        bag["remove_favorite"] = kwargs
        return {"principal_key": kwargs.get("principal_key"), "report_id": kwargs.get("report_id"), "favorited": False, "removed": True}

    def fake_get_note(**kwargs: Any) -> dict[str, Any]:
        bag["get_note"] = kwargs
        return {"principal_key": "p", "report_id": kwargs.get("report_id"), "body": "note", "updated_at": "2026-07-18 10:00:00"}

    def fake_upsert_note(**kwargs: Any) -> dict[str, Any]:
        bag["upsert_note"] = kwargs
        return {"principal_key": "p", "report_id": kwargs.get("report_id"), "body": kwargs.get("body"), "updated_at": "2026-07-18 10:00:00"}

    def fake_create_share(**kwargs: Any) -> dict[str, Any]:
        bag["create_share"] = kwargs
        return {"token": "tok", "url": "/api/share/tok", "expires_at": None, "revoked_at": None, "report_id": kwargs.get("report_id"), "principal_key": "p", "created_at": None}

    def fake_revoke_share(**kwargs: Any) -> bool:
        bag["revoke_share"] = kwargs
        return True

    def fake_fetch_shared_report(**kwargs: Any) -> dict[str, Any] | None:
        bag["fetch_shared_report"] = kwargs
        return {"id": int(kwargs["token"]), "title": "shared"}

    from strategy_studio.application.use_cases import reports as reports_uc

    monkeypatch.setattr(reports_uc, "list_favorites_for_principal", fake_list_favorites)
    monkeypatch.setattr(reports_uc, "add_favorite_for_report", fake_add_favorite)
    monkeypatch.setattr(reports_uc, "remove_favorite_for_report", fake_remove_favorite)
    monkeypatch.setattr(reports_uc, "get_note_for_report", fake_get_note)
    monkeypatch.setattr(reports_uc, "upsert_note_for_report", fake_upsert_note)
    monkeypatch.setattr(reports_uc, "create_share_for_report", fake_create_share)
    monkeypatch.setattr(reports_uc, "revoke_share_by_token", fake_revoke_share)
    monkeypatch.setattr(reports_uc, "fetch_shared_report", fake_fetch_shared_report)
    return bag


def test_list_favorites_forwards_principal_key(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.reports import list_favorites_for_principal

    rows = list_favorites_for_principal(principal_key="alice")

    assert captured["list_favorites"] == {"principal_key": "alice"}
    assert rows == [7, 11]


def test_toggle_favorite_routes_to_add_or_remove(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.reports import (
        add_favorite_for_report,
        remove_favorite_for_report,
    )

    add_payload = add_favorite_for_report(report_id=42, principal_key="bob")
    remove_payload = remove_favorite_for_report(report_id=42, principal_key="bob")

    assert captured["add_favorite"] == {"principal_key": "bob", "report_id": 42}
    assert captured["remove_favorite"] == {"principal_key": "bob", "report_id": 42}
    assert add_payload["favorited"] is True
    assert remove_payload["removed"] is True


def test_note_roundtrip(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.reports import (
        get_note_for_report,
        upsert_note_for_report,
    )

    got = get_note_for_report(report_id=7, principal_key="x")
    saved = upsert_note_for_report(report_id=7, body="hello", principal_key="x")

    assert captured["get_note"] == {"principal_key": "x", "report_id": 7}
    assert captured["upsert_note"]["body"] == "hello"
    assert got["body"] == "note"
    assert saved["body"] == "hello"


def test_share_and_revoke_roundtrip(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.reports import (
        create_share_for_report,
        revoke_share_by_token,
        fetch_shared_report,
    )

    share = create_share_for_report(report_id=3, principal_key="x", ttl_seconds=3600)
    revoked = revoke_share_by_token(token="tok", principal_key="x")
    shared = fetch_shared_report(token="42")

    assert captured["create_share"]["report_id"] == 3
    assert captured["create_share"]["ttl_seconds"] == 3600
    assert captured["revoke_share"]["token"] == "tok"
    assert share["token"] == "tok"
    assert revoked is True
    assert shared == {"id": 42, "title": "shared"}


def test_use_case_module_does_not_import_domains_reports_directly() -> None:
    """use_case.reports 不应直接 import 业务模块，应走 use_case → domain。

    这一道守门确保后续 api/routes/reports.py 收口后，use_case 模块不会
    突然被某个新增端点拉直：
    - ``strategy_studio.domains.reports.artifacts`` / ``.shares`` 都走
      use_case 函数包装；
    - 如果以后扩展为子模块，按同样规则收口。
    """

    import strategy_studio.application.use_cases.reports as reports_uc

    forbidden = {
        "strategy_studio.domains.reports.artifacts",
        "strategy_studio.domains.reports.shares",
    }
    imported = set()
    for name in dir(reports_uc):
        if name.startswith("_") and name != "__all__":
            continue
        obj = getattr(reports_uc, name, None)
        module_name = getattr(obj, "__module__", "")
        if module_name and any(module_name.startswith(prefix) for prefix in forbidden):
            imported.add(module_name)
    assert not imported, f"use_cases.reports 仍然直接 import 业务模块：{imported}"
