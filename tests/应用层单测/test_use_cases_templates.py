"""应用层 use_cases.templates 契约测试。

目标：验证新增的 templates use_case 薄包装 keyword-only 透传到
``strategy_studio.domains.templates.service`` 的对应函数，让
``api/routes/backtests.py`` 不再直接 import templates domain。
"""

from __future__ import annotations

from typing import Any

import pytest


@pytest.fixture()
def captured(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    bag: dict[str, Any] = {}

    def fake_list(**kwargs: Any) -> list[dict[str, Any]]:
        bag["list"] = kwargs
        return [{"id": 1, "name": "tpl"}]

    def fake_detail(*, template_id: int) -> dict[str, Any] | None:
        bag.setdefault("detail_ids", []).append(template_id)
        if template_id < 0:
            return None
        return {"id": template_id, "name": "tpl-detail"}

    def fake_create(**kwargs: Any) -> dict[str, Any]:
        bag["create"] = kwargs
        return {"id": 100, "name": kwargs.get("payload", {}).get("name")}

    def fake_update(**kwargs: Any) -> dict[str, Any]:
        bag["update"] = kwargs
        return {"id": kwargs.get("template_id"), "updated": True}

    def fake_delete(**kwargs: Any) -> dict[str, Any]:
        bag["delete"] = kwargs
        return {"status": "deleted", "template_id": kwargs.get("template_id")}

    def fake_revisions(**kwargs: Any) -> list[dict[str, Any]]:
        bag["revisions"] = kwargs
        return [{"id": 1, "template_id": kwargs.get("template_id")}]

    from strategy_studio.application.use_cases import templates as templates_uc

    monkeypatch.setattr(templates_uc, "list_strategy_templates", fake_list)
    monkeypatch.setattr(templates_uc, "get_strategy_template_detail", fake_detail)
    monkeypatch.setattr(templates_uc, "create_strategy_template_entry", fake_create)
    monkeypatch.setattr(templates_uc, "update_strategy_template_entry", fake_update)
    monkeypatch.setattr(templates_uc, "delete_strategy_template_entry", fake_delete)
    monkeypatch.setattr(templates_uc, "list_template_revisions_entry", fake_revisions)
    return bag


def test_list_strategy_templates_forwards_filters(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.templates import list_strategy_templates

    rows = list_strategy_templates(strategy_kind="grid", interval="1d", active_only=True)

    assert captured["list"] == {"strategy_kind": "grid", "interval": "1d", "active_only": True}
    assert rows == [{"id": 1, "name": "tpl"}]


def test_get_template_detail_keyword_only(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.templates import get_strategy_template_detail

    payload = get_strategy_template_detail(template_id=5)
    missing = get_strategy_template_detail(template_id=-1)

    assert captured["detail_ids"] == [5, -1]
    assert payload == {"id": 5, "name": "tpl-detail"}
    assert missing is None


def test_create_template_forwards_payload(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.templates import create_strategy_template_entry

    payload = {"name": "n", "strategy_kind": "grid"}
    out = create_strategy_template_entry(payload=payload)

    assert captured["create"]["payload"] == payload
    assert out == {"id": 100, "name": "n"}


def test_update_template_keyword_only(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.templates import update_strategy_template_entry

    out = update_strategy_template_entry(template_id=9, payload={"name": "n2"})

    assert captured["update"] == {"template_id": 9, "payload": {"name": "n2"}}
    assert out == {"id": 9, "updated": True}


def test_delete_and_revisions_forwards_template_id(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.templates import (
        delete_strategy_template_entry,
        list_template_revisions_entry,
    )

    deleted = delete_strategy_template_entry(template_id=11)
    revisions = list_template_revisions_entry(template_id=11)

    assert captured["delete"] == {"template_id": 11}
    assert captured["revisions"] == {"template_id": 11}
    assert deleted["status"] == "deleted"
    assert revisions == [{"id": 1, "template_id": 11}]


def test_use_case_module_does_not_reexport_templates_domain() -> None:
    """use_cases.templates 公开 API（``__all__``）不能直接指向 templates
    domain；内部 ``_domain_*`` alias 允许。
    """

    import strategy_studio.application.use_cases.templates as templates_uc

    forbidden_prefixes = ("strategy_studio.domains.templates.service",)
    offenders: list[str] = []
    for name in getattr(templates_uc, "__all__", ()):
        obj = getattr(templates_uc, name, None)
        module_name = getattr(obj, "__module__", "")
        if module_name.startswith(forbidden_prefixes) and callable(obj):
            offenders.append(f"{name} -> {module_name}")
    assert not offenders, f"use_cases.templates 仍然 reexport domain：{offenders}"
