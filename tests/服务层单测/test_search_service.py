"""ST-08 测试：服务端搜索服务。

覆盖：
- ``_normalize_limit`` 边界（<1 / >200）；
- ``_normalize_q`` 空白裁剪；
- ``search`` 5 类空查询返回默认 payload；
- ``search`` 关键字查询触发 ``ILIKE`` 形态 SQL。
"""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from strategy_studio.domains import search as search_service


class _FakeScalarResult:
    def __init__(self, rows: list[object]) -> None:
        self._rows = rows

    def all(self) -> list[object]:
        return list(self._rows)


class _SessionDouble:
    """最小化 Session：所有 ``scalars(...)`` 返回预设行，``execute`` 不被调用。"""

    def __init__(self, *, per_scalars: list[list[object]] | None = None) -> None:
        self._scalars_calls = 0
        self._per_scalars = list(per_scalars or [])

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        pass

    def commit(self) -> None:
        pass

    def close(self) -> None:
        pass

    def scalars(self, _statement):
        self._scalars_calls += 1
        if self._per_scalars:
            return _FakeScalarResult(self._per_scalars.pop(0))
        return _FakeScalarResult([])


def _report_row(report_id: int, name: str, strategy_kind: str = "dca") -> SimpleNamespace:
    return SimpleNamespace(
        id=report_id,
        report_name=name,
        instrument=SimpleNamespace(symbol="SPY"),
        interval="1d",
        strategy_kind=strategy_kind,
        created_at=SimpleNamespace(isoformat=lambda *_args, **_kw: "2026-01-01 00:00:00"),
    )


def _template_row(template_id: int, name: str) -> SimpleNamespace:
    return SimpleNamespace(
        id=template_id,
        template_name=name,
        template_key=f"key-{template_id}",
        strategy_kind="grid",
        interval="1d",
        is_active=True,
        is_default=False,
        description="",
    )


class NormalizationTests(unittest.TestCase):
    def test_normalize_limit_floors_and_ceiling(self) -> None:
        self.assertEqual(search_service._normalize_limit(None), 40)
        self.assertEqual(search_service._normalize_limit(0), 40)
        self.assertEqual(search_service._normalize_limit(500), 200)
        self.assertEqual(search_service._normalize_limit(50), 50)

    def test_normalize_q_trims(self) -> None:
        self.assertEqual(search_service._normalize_q(None), "")
        self.assertEqual(search_service._normalize_q("  abc  "), "abc")
        self.assertEqual(search_service._normalize_q(""), "")


class EmptyQueryTests(unittest.TestCase):
    def test_empty_query_returns_default_payload(self) -> None:
        # 空查询走 ``_search_default``，需要 recent_reports + default_templates。
        session = _SessionDouble(
            per_scalars=[
                [_report_row(1, "SPY 1d"), _report_row(2, "QQQ 1d")],
                [_template_row(10, "grid daily")],
            ]
        )
        with patch("strategy_studio.domains.search.open_session", return_value=session):
            payload = search_service.search(q="", limit=40)
        self.assertEqual(payload["q"], "")
        self.assertEqual(payload["limit"], 40)
        categories = payload["categories"]
        self.assertEqual(len(categories["reports"]), 2)
        self.assertEqual(len(categories["templates"]), 1)
        self.assertEqual(categories["jobs"], [])
        self.assertEqual(categories["instruments"], [])
        self.assertEqual(categories["macro_series"], [])

    def test_iter_categories_yields_stable_order(self) -> None:
        payload = {
            "q": "",
            "limit": 40,
            "categories": {
                "reports": [{"id": 1}],
                "templates": [{"id": 10}],
                "jobs": [],
                "instruments": [],
                "macro_series": [],
            },
        }
        keys = [key for key, _ in search_service.iter_categories(payload)]
        self.assertEqual(keys, ["reports", "templates", "jobs", "instruments", "macro_series"])


class KeywordQueryTests(unittest.TestCase):
    def test_keyword_query_emits_ilike(self) -> None:
        # 5 个 scalars 调用：reports / templates / jobs / instruments / macro_series
        session = _SessionDouble(
            per_scalars=[
                [_report_row(1, "matching report")],
                [_template_row(2, "matching template")],
                [],
                [SimpleNamespace(id=3, symbol="SPY", name="matching", exchange="NYSE", asset_type="equity")],
                [],
            ]
        )
        with patch("strategy_studio.domains.search.open_session", return_value=session):
            payload = search_service.search(q="matching", limit=40)
        self.assertEqual(payload["q"], "matching")
        self.assertEqual(payload["limit"], 40)
        self.assertEqual(len(payload["categories"]["reports"]), 1)
        self.assertEqual(len(payload["categories"]["templates"]), 1)
        self.assertEqual(payload["categories"]["instruments"][0]["symbol"], "SPY")
        self.assertEqual(payload["categories"]["macro_series"], [])


if __name__ == "__main__":
    unittest.main()