"""ST-05 测试：用户级收藏 / 备注服务。

覆盖：
- ``list_favorites_for_principal`` 过滤已删除报告；
- ``add_favorite_for_report`` / ``remove_favorite_for_report`` 调用仓储；
- ``get_note_for_report`` / ``upsert_note_for_report`` 返回结构与字段；
- 32KB 备注上限截断。
"""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from strategy_studio.domains.reports import artifacts as user_artifacts_service


class _FavoriteRecord:
    def __init__(self, principal_key: str, report_id: int, created_at=None) -> None:
        self.principal_key = principal_key
        self.report_id = report_id
        self.created_at = created_at or SimpleNamespace(isoformat=lambda *_args, **_kw: "2026-01-01 00:00:00")


class _NoteRecord:
    def __init__(self, principal_key: str, report_id: int, body: str, updated_at=None) -> None:
        self.principal_key = principal_key
        self.report_id = report_id
        self.body = body
        self.updated_at = updated_at or SimpleNamespace(isoformat=lambda *_args, **_kw: "2026-01-02 00:00:00")


class _SessionDouble:
    def __init__(self, *, favorites: list[tuple] | None = None, note: object | None = None) -> None:
        self._favorites = favorites or []
        self._note = note
        self.added: list[object] = []
        self.removed: list[tuple[str, int]] = []
        self.upserts: list[tuple[str, int, str]] = []
        # 记录最近一次 INSERT 的关键字段，便于 ``add_favorite`` 写后回读。
        self._last_insert_kind: str | None = None
        self._last_insert_values: dict[str, object] | None = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if exc_type is not None:
            self.rollback()

    def commit(self) -> None:
        pass

    def rollback(self) -> None:
        pass

    def close(self) -> None:
        pass

    def flush(self) -> None:
        pass

    def execute(self, statement) -> object:
        compiled = str(statement.compile(compile_kwargs={"literal_binds": True}))
        if "INSERT INTO report_favorites" in compiled:
            self._last_insert_kind = "report_favorites"
            # 提取 principal_key 与 report_id（按 ``VALUES ('alice', 42, ...)`` 顺序）
            import re

            values_match = re.search(r"VALUES \(([^)]+)\)", compiled)
            if values_match:
                parts = [item.strip() for item in values_match.group(1).split(",")]
                principal = parts[0].strip("'") if parts else "alice"
                try:
                    report_id = int(parts[1]) if len(parts) > 1 else 0
                except ValueError:
                    report_id = 0
                self._last_insert_values = {
                    "principal_key": principal,
                    "report_id": report_id,
                }
        elif "INSERT INTO report_notes" in compiled:
            self._last_insert_kind = "report_notes"

        class _Result:
            def __init__(self, rows):
                self._rows = rows
                self.rowcount = 1

            def all(self):
                return list(self._rows)

        return _Result(self._favorites)

    def scalars(self, statement) -> object:
        compiled = str(statement.compile(compile_kwargs={"literal_binds": True}))
        if "report_favorites" in compiled and self._last_insert_kind == "report_favorites":
            values = self._last_insert_values or {}
            record = SimpleNamespace(
                principal_key=values.get("principal_key", "alice"),
                report_id=values.get("report_id", 0),
            )

            class _Scalar:
                def first(inner):
                    return record

            return _Scalar()
        if "report_notes" in compiled and self._note is not None:

            class _Scalar:
                def first(inner):
                    return self._note

            return _Scalar()

        class _Scalar:
            def first(inner):
                return None

        return _Scalar()

    def add(self, instance) -> None:
        self.added.append(instance)

    def delete(self) -> None:  # SQLAlchemy 风格
        pass


class ListFavoritesTests(unittest.TestCase):
    def test_returns_only_existing_report_ids(self) -> None:
        session = _SessionDouble(
            favorites=[
                (_FavoriteRecord("alice", 1), SimpleNamespace(id=1)),
                (_FavoriteRecord("alice", 999), None),  # 报告已被物理删除
            ]
        )
        with patch("strategy_studio.domains.reports.artifacts.open_session", return_value=session):
            result = user_artifacts_service.list_favorites_for_principal("alice")
        self.assertEqual(result, [1])


class AddRemoveFavoriteTests(unittest.TestCase):
    def test_add_calls_repository(self) -> None:
        session = _SessionDouble()
        with patch("strategy_studio.domains.reports.artifacts.open_session", return_value=session):
            result = user_artifacts_service.add_favorite_for_report(7, principal_key="alice")
        self.assertEqual(result["report_id"], 7)
        self.assertTrue(result["favorited"])

    def test_remove_returns_flag(self) -> None:
        session = _SessionDouble()
        with patch("strategy_studio.domains.reports.artifacts.open_session", return_value=session):
            with patch(
                "strategy_studio.domains.reports.artifacts.user_artifacts.remove_favorite",
                return_value=1,
            ):
                result = user_artifacts_service.remove_favorite_for_report(7, principal_key="alice")
        self.assertFalse(result["favorited"])
        self.assertTrue(result["removed"])

    def test_remove_when_missing(self) -> None:
        session = _SessionDouble()
        with patch("strategy_studio.domains.reports.artifacts.open_session", return_value=session):
            with patch(
                "strategy_studio.domains.reports.artifacts.user_artifacts.remove_favorite",
                return_value=0,
            ):
                result = user_artifacts_service.remove_favorite_for_report(7, principal_key="alice")
        self.assertFalse(result["removed"])


class NoteServiceTests(unittest.TestCase):
    def test_get_note_returns_empty_when_missing(self) -> None:
        session = _SessionDouble(note=None)
        with patch("strategy_studio.domains.reports.artifacts.open_session", return_value=session):
            with patch(
                "strategy_studio.domains.reports.artifacts.user_artifacts.get_note",
                return_value=None,
            ):
                payload = user_artifacts_service.get_note_for_report(7, principal_key="alice")
        self.assertEqual(payload["body"], "")
        self.assertIsNone(payload["updated_at"])

    def test_get_note_returns_existing(self) -> None:
        session = _SessionDouble(note=_NoteRecord("alice", 7, "hello"))
        with patch("strategy_studio.domains.reports.artifacts.open_session", return_value=session):
            with patch(
                "strategy_studio.domains.reports.artifacts.user_artifacts.get_note",
                return_value=session._note,
            ):
                payload = user_artifacts_service.get_note_for_report(7, principal_key="alice")
        self.assertEqual(payload["body"], "hello")
        self.assertEqual(payload["updated_at"], "2026-01-02 00:00:00")

    def test_upsert_truncates_long_body(self) -> None:
        session = _SessionDouble(note=_NoteRecord("alice", 7, "truncated"))
        with patch("strategy_studio.domains.reports.artifacts.open_session", return_value=session):
            with patch(
                "strategy_studio.domains.reports.artifacts.user_artifacts.upsert_note",
                return_value=session._note,
            ) as upsert_mock:
                long_body = "x" * 32_500
                payload = user_artifacts_service.upsert_note_for_report(
                    7, long_body, principal_key="alice"
                )
        self.assertEqual(payload["body"], "truncated")
        # 仓库应收到截断到 32000 字符的 body
        args = upsert_mock.call_args.kwargs
        self.assertEqual(len(args["body"]), 32_000)

    def test_upsert_short_body_passes_through(self) -> None:
        session = _SessionDouble(note=_NoteRecord("alice", 7, "short"))
        with patch("strategy_studio.domains.reports.artifacts.open_session", return_value=session):
            with patch(
                "strategy_studio.domains.reports.artifacts.user_artifacts.upsert_note",
                return_value=session._note,
            ) as upsert_mock:
                user_artifacts_service.upsert_note_for_report(
                    7, "short", principal_key="alice"
                )
        args = upsert_mock.call_args.kwargs
        self.assertEqual(args["body"], "short")


if __name__ == "__main__":
    unittest.main()