"""应用层 use_cases.dashboard 的契约测试。

目标：保证 ``strategy_studio.application.use_cases.dashboard`` 把底层
``fetch_dashboard_snapshot`` 的结果**原样透传**，避免在薄包装层引入任何
序列化/裁剪逻辑，与 domain service 行为漂移。

测试策略：

- 用 monkeypatch 把 ``strategy_studio.application.use_cases.dashboard`` 中
  持有的 domain 引用替换为 fake，验证参数映射正确、返回值原样返回。
- 不接 DB；这是 use_cases 层的薄包装契约测试。
"""

from __future__ import annotations

from typing import Any

import pytest


@pytest.fixture()
def patched_use_case(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """替换 use_case 模块持有的 domain fetch 函数，记录调用参数。"""

    captured: dict[str, Any] = {}

    def fake_fetch(*, job_limit: int, report_limit: int) -> dict[str, Any]:
        captured["kwargs"] = {
            "job_limit": job_limit,
            "report_limit": report_limit,
        }
        return {
            "stats": {"fake": True},
            "jobs": [{"id": 1}],
            "reports": [{"id": 2}],
        }

    from strategy_studio.application.use_cases import dashboard as dashboard_uc

    monkeypatch.setattr(dashboard_uc, "fetch_dashboard_snapshot", fake_fetch)
    return captured


def test_get_dashboard_snapshot_passes_through(patched_use_case: dict[str, Any]) -> None:
    """薄包装：参数透传、返回字典原样回吐。"""

    from strategy_studio.application.use_cases.dashboard import get_dashboard_snapshot

    payload = get_dashboard_snapshot(job_limit=12, report_limit=5)

    assert patched_use_case["kwargs"] == {"job_limit": 12, "report_limit": 5}
    assert payload == {
        "stats": {"fake": True},
        "jobs": [{"id": 1}],
        "reports": [{"id": 2}],
    }


def test_get_dashboard_snapshot_uses_defaults(patched_use_case: dict[str, Any]) -> None:
    """缺省值仍走 domain service，不在 use_case 偷偷改写。"""

    from strategy_studio.application.use_cases.dashboard import get_dashboard_snapshot

    payload = get_dashboard_snapshot()

    # 默认值与 api/routes/platform_ops.py 现存的 8/8 默认保持一致。
    assert patched_use_case["kwargs"] == {"job_limit": 8, "report_limit": 8}
    assert payload["stats"] == {"fake": True}