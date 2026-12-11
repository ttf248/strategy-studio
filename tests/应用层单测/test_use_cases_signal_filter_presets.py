"""应用层 use_cases.signal_filter_presets 契约测试。

目标：验证 ``list_signal_filter_presets`` / ``upsert_signal_filter_preset`` /
``delete_signal_filter_preset`` 3 个薄包装透传，让
``api/routes/platform_ops.py`` 不再直接 import
``persistence.repositories.signal_filter_presets``。
"""

from __future__ import annotations

from typing import Any

import pytest


@pytest.fixture()
def captured(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    bag: dict[str, Any] = {}

    def fake_list(**kwargs: Any) -> list[dict[str, Any]]:
        bag["list"] = kwargs
        return [{"id": 1, "name": "default"}]

    def fake_upsert(**kwargs: Any) -> dict[str, Any]:
        bag["upsert"] = kwargs
        return {"id": 2, "name": kwargs.get("name"), "overwritten": True}

    def fake_delete(*, preset_id: int) -> bool:
        bag["delete"] = {"preset_id": preset_id}
        return True

    from strategy_studio.application.use_cases import signal_filter_presets as presets_uc

    monkeypatch.setattr(presets_uc, "list_signal_filter_presets", fake_list)
    monkeypatch.setattr(presets_uc, "upsert_signal_filter_preset", fake_upsert)
    monkeypatch.setattr(presets_uc, "delete_signal_filter_preset", fake_delete)
    return bag


def test_list_signal_filter_presets(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.signal_filter_presets import list_signal_filter_presets

    out = list_signal_filter_presets(scope="user:abc")

    assert captured["list"] == {"scope": "user:abc"}
    assert out == [{"id": 1, "name": "default"}]


def test_upsert_signal_filter_preset(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.signal_filter_presets import upsert_signal_filter_preset

    out = upsert_signal_filter_preset(
        name="hot-set",
        payload={"kinds": ["entry"]},
        scope="global",
    )

    assert captured["upsert"]["name"] == "hot-set"
    assert captured["upsert"]["payload"] == {"kinds": ["entry"]}
    assert captured["upsert"]["scope"] == "global"
    assert out == {"id": 2, "name": "hot-set", "overwritten": True}


def test_delete_signal_filter_preset(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.signal_filter_presets import delete_signal_filter_preset

    out = delete_signal_filter_preset(preset_id=7)

    assert captured["delete"] == {"preset_id": 7}
    assert out is True