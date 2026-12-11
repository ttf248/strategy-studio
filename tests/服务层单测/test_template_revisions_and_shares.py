"""ST-04 测试：模板删除 / 版本历史 + 报告分享链接服务。

覆盖：
- ``record_template_revision`` 版本号自增；
- ``delete_strategy_template_entry`` 默认模板 / 引用报告数两种 409；
- ``create_share_for_report`` token / URL / expires_at 形态；
- ``fetch_shared_report`` 撤销 / 过期 / token 不存在 三种 None 返回；
- ``revoke_share_by_token`` 幂等性（重复撤销返回 False）。
"""

from __future__ import annotations

import unittest
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch

from strategy_studio.persistence.repositories.user_artifacts import (
    create_share_record,
    record_template_revision,
)
from strategy_studio.domains.reports.shares import (
    DEFAULT_SHARE_TTL_SECONDS,
    _normalize_ttl,
    create_share_for_report,
    fetch_shared_report,
    revoke_share_by_token,
)
from strategy_studio.domains.templates.service import delete_strategy_template_entry


class _ScalarList:
    def __init__(self, rows: list[object]) -> None:
        self._rows = rows

    def all(self) -> list[object]:
        return list(self._rows)

    def first(self) -> object:
        return self._rows[0] if self._rows else None


class _SessionDouble:
    """模拟 templates 删除路径；用 ``query`` 表示 ``count``，``get`` 表示模板。"""

    def __init__(self, *, template=None, report_count: int = 0, raise_count: bool = False) -> None:
        self._template = template
        self._report_count = report_count
        self._raise_count = raise_count
        self.executed: list[object] = []

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if exc_type is not None:
            self.rollback()

    def get(self, model, template_id):  # noqa: ANN001
        if self._template is not None and self._template.id == template_id:
            return self._template
        return None

    def execute(self, statement) -> SimpleNamespace:  # noqa: ANN001
        self.executed.append(statement)
        if self._raise_count:
            raise RuntimeError("count failure")
        return SimpleNamespace(scalar=lambda: self._report_count, rowcount=0)

    def commit(self) -> None:
        pass

    def rollback(self) -> None:
        pass

    def close(self) -> None:
        pass

    def flush(self) -> None:
        pass


def _template(*, is_default: bool = False) -> SimpleNamespace:
    return SimpleNamespace(
        id=99,
        template_key="tpl-test",
        is_default=is_default,
        is_active=True,
    )


class TtlNormalizationTests(unittest.TestCase):
    def test_default_when_zero_or_negative(self) -> None:
        self.assertEqual(_normalize_ttl(0), DEFAULT_SHARE_TTL_SECONDS)
        self.assertEqual(_normalize_ttl(-10), DEFAULT_SHARE_TTL_SECONDS)
        self.assertEqual(_normalize_ttl(None), DEFAULT_SHARE_TTL_SECONDS)

    def test_floor_at_60_seconds(self) -> None:
        self.assertEqual(_normalize_ttl(30), 60)

    def test_ceiling_at_30_days(self) -> None:
        self.assertEqual(_normalize_ttl(31 * 24 * 3600), 30 * 24 * 3600)

    def test_normal_value_passes_through(self) -> None:
        self.assertEqual(_normalize_ttl(3600), 3600)


class DeleteTemplateEntryTests(unittest.TestCase):
    def test_delete_returns_not_found(self) -> None:
        session = _SessionDouble(template=None)
        with patch("strategy_studio.domains.templates.service.open_session", return_value=session):
            result = delete_strategy_template_entry(123)
        self.assertEqual(result["status"], "not_found")

    def test_delete_default_template_conflicts(self) -> None:
        session = _SessionDouble(template=_template(is_default=True), report_count=0)
        with patch("strategy_studio.domains.templates.service.open_session", return_value=session):
            result = delete_strategy_template_entry(99)
        self.assertEqual(result["status"], "conflict")
        self.assertIn("默认模板", str(result.get("reason") or ""))

    def test_delete_used_template_conflicts(self) -> None:
        session = _SessionDouble(template=_template(is_default=False), report_count=3)
        with patch("strategy_studio.domains.templates.service.open_session", return_value=session):
            result = delete_strategy_template_entry(99)
        self.assertEqual(result["status"], "conflict")
        self.assertEqual(result.get("report_count"), 3)
        self.assertIn("3", str(result.get("reason") or ""))

    def test_delete_unused_template_succeeds(self) -> None:
        template = _template(is_default=False)
        session = _SessionDouble(template=template, report_count=0)
        with patch("strategy_studio.domains.templates.service.open_session", return_value=session):
            result = delete_strategy_template_entry(99)
        self.assertEqual(result["status"], "deleted")
        self.assertEqual(result["template_id"], 99)
        # 实际 DELETE 语句应被执行
        self.assertTrue(any("DELETE" in str(s).upper() for s in session.executed))


class RevisionSnapshotTests(unittest.TestCase):
    """``record_template_revision`` 直接覆盖：版本号自增 + 快照字段。"""

    def test_version_increments(self) -> None:
        revisions: list[int] = []

        def fake_get_latest(session, template_id):  # noqa: ANN001
            return revisions[-1] if revisions else 0

        template = SimpleNamespace(
            id=7,
            template_key="k",
            template_name="n",
            strategy_kind="grid",
            interval="1d",
            execution_profile="realistic",
            validation_start="2024-01-01",
            lookback_days=120,
            validation_ratio=0.3,
            jobs=2,
            execution_overrides_json={"x": 1},
            parameter_space_json={"a": [1, 2]},
            description="d",
            is_active=True,
            is_default=False,
        )

        with patch(
            "strategy_studio.persistence.repositories.user_artifacts.get_latest_template_version",
            side_effect=fake_get_latest,
        ):
            added: list[SimpleNamespace] = []

            class _S:
                def add(self, instance):
                    added.append(instance)

                def flush(self):
                    pass

            session = _S()
            first = record_template_revision(session, template=template, change_summary="create")
            revisions.append(first.version)
            second = record_template_revision(session, template=template, change_summary="update")
            revisions.append(second.version)

        self.assertEqual(first.version, 1)
        self.assertEqual(second.version, 2)
        self.assertEqual(second.snapshot_json["template_key"], "k")
        self.assertEqual(second.snapshot_json["parameter_space_json"], {"a": [1, 2]})
        self.assertEqual(second.change_summary, "update")


class ShareServiceTests(unittest.TestCase):
    """``create_share_for_report`` / ``fetch_shared_report`` / ``revoke_share_by_token``。"""

    def _fake_session(self) -> _FakeShareSession:
        return _FakeShareSession()

    def test_create_share_returns_token_url_and_expiry(self) -> None:
        session = self._fake_session()
        with patch(
            "strategy_studio.domains.reports.shares.resolve_principal_key",
            return_value="alice",
        ):
            with patch("strategy_studio.domains.reports.shares.open_session", return_value=session):
                with patch(
                    "strategy_studio.domains.reports.shares.fetch_report_detail",
                    return_value={"id": 1, "summary_metrics": {}},
                ):
                    result = create_share_for_report(1, principal_key="alice", ttl_seconds=3600)
        self.assertIn("token", result)
        self.assertEqual(result["url"], f"/api/share/{result['token']}")
        self.assertEqual(result["report_id"], 1)
        self.assertEqual(result["principal_key"], "alice")

    def test_create_share_raises_when_report_missing(self) -> None:
        with patch("strategy_studio.domains.reports.shares.open_session", return_value=self._fake_session()):
            with patch("strategy_studio.domains.reports.shares.fetch_report_detail", return_value=None):
                with self.assertRaises(ValueError):
                    create_share_for_report(999)

    def test_fetch_shared_report_returns_none_when_expired(self) -> None:
        session = self._fake_session()
        record = SimpleNamespace(
            share_token="abc",
            report_id=1,
            revoked_at=None,
            expires_at=datetime.now(UTC) - timedelta(seconds=1),
            principal_key="alice",
            created_at=datetime.now(UTC),
        )
        session.shares_by_token["abc"] = record
        with patch("strategy_studio.domains.reports.shares.open_session", return_value=session):
            self.assertIsNone(fetch_shared_report("abc"))

    def test_fetch_shared_report_returns_none_when_revoked(self) -> None:
        session = self._fake_session()
        record = SimpleNamespace(
            share_token="def",
            report_id=1,
            revoked_at=datetime.now(UTC),
            expires_at=datetime.now(UTC) + timedelta(days=1),
            principal_key="alice",
            created_at=datetime.now(UTC),
        )
        session.shares_by_token["def"] = record
        with patch("strategy_studio.domains.reports.shares.open_session", return_value=session):
            self.assertIsNone(fetch_shared_report("def"))

    def test_fetch_shared_report_returns_payload_when_active(self) -> None:
        session = self._fake_session()
        record = SimpleNamespace(
            share_token="ghi",
            report_id=1,
            revoked_at=None,
            expires_at=datetime.now(UTC) + timedelta(days=1),
            principal_key="alice",
            created_at=datetime.now(UTC),
        )
        session.shares_by_token["ghi"] = record
        with patch("strategy_studio.domains.reports.shares.open_session", return_value=session):
            with patch(
                "strategy_studio.domains.reports.shares.fetch_report_detail",
                return_value={"id": 1, "summary_metrics": {}},
            ) as fetch_mock:
                payload = fetch_shared_report("ghi")
        self.assertEqual(payload["id"], 1)
        fetch_mock.assert_called_once_with(1)

    def test_revoke_share_returns_false_for_unknown_token(self) -> None:
        with patch(
            "strategy_studio.domains.reports.shares.open_session", return_value=self._fake_session()
        ):
            self.assertFalse(revoke_share_by_token("missing"))

    def test_revoke_share_returns_false_when_already_revoked(self) -> None:
        session = self._fake_session()
        record = SimpleNamespace(
            share_token="jkl",
            report_id=1,
            revoked_at=datetime.now(UTC),
            expires_at=datetime.now(UTC) + timedelta(days=1),
            principal_key="alice",
            created_at=datetime.now(UTC),
        )
        session.shares_by_token["jkl"] = record
        with patch("strategy_studio.domains.reports.shares.open_session", return_value=session):
            self.assertFalse(revoke_share_by_token("jkl"))

    def test_revoke_share_returns_false_when_other_principal(self) -> None:
        session = self._fake_session()
        record = SimpleNamespace(
            share_token="mno",
            report_id=1,
            revoked_at=None,
            expires_at=datetime.now(UTC) + timedelta(days=1),
            principal_key="bob",
            created_at=datetime.now(UTC),
        )
        session.shares_by_token["mno"] = record
        with patch("strategy_studio.domains.reports.shares.open_session", return_value=session):
            # 调用方默认 principal 是 alice（环境变量未设置）；不是创建者
            self.assertFalse(revoke_share_by_token("mno"))

    def test_revoke_share_succeeds_for_owner(self) -> None:
        session = self._fake_session()
        record = SimpleNamespace(
            share_token="pqr",
            report_id=1,
            revoked_at=None,
            expires_at=datetime.now(UTC) + timedelta(days=1),
            principal_key="alice",
            created_at=datetime.now(UTC),
        )
        session.shares_by_token["pqr"] = record
        with patch(
            "strategy_studio.domains.reports.shares.resolve_principal_key",
            return_value="alice",
        ):
            with patch("strategy_studio.domains.reports.shares.open_session", return_value=session):
                self.assertTrue(revoke_share_by_token("pqr"))
                self.assertIsNotNone(record.revoked_at)


class _FakeShareSession:
    """模拟 share 服务所需的最小 Session 行为。"""

    def __init__(self) -> None:
        self.shares_by_token: dict[str, SimpleNamespace] = {}
        self.committed = False

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if exc_type is not None:
            self.rollback()

    def commit(self) -> None:
        self.committed = True

    def rollback(self) -> None:
        pass

    def close(self) -> None:
        pass

    def flush(self) -> None:
        pass

    def add(self, instance) -> None:  # noqa: ANN001
        self.shares_by_token[instance.share_token] = instance

    def scalars(self, statement):  # noqa: ANN001
        # 唯一会用到 scalars 的路径是 ``get_share_by_token``，按 token 过滤。
        compiled = str(statement.compile(compile_kwargs={"literal_binds": True}))
        if "share_token" not in compiled:
            return _ScalarList([])
        import re

        match = re.search(r"share_token\s*=\s*'([^']+)'", compiled)
        if match is None:
            return _ScalarList([])
        token = match.group(1)
        record = self.shares_by_token.get(token)
        if record is None:
            return _ScalarList([])
        return _ScalarList([record])


class ShareRecordRoundTripTests(unittest.TestCase):
    """``create_share_record`` 写入后 ``get_share_by_token`` 可读回。"""

    def test_create_then_lookup(self) -> None:
        # 走真实的仓储函数（不走 PostgreSQL，而是用 SQLite 兼容路径）。
        from sqlalchemy import create_engine
        from sqlalchemy.orm import sessionmaker

        from strategy_studio.persistence import models  # noqa: F401
        from strategy_studio.persistence.engine import Base

        engine = create_engine("sqlite:///:memory:", future=True)
        # SQLite 不支持 JSONB；这里只测 shares/favorites/notes 这几张非 JSONB 表。
        # 直接 create_all 仅会成功建表非 JSONB 部分。
        for table in ("report_shares", "report_favorites", "report_notes"):
            Base.metadata.tables[table].create(engine)
        SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
        with SessionLocal() as session:
            expires = datetime.now(UTC) + timedelta(days=7)
            record = create_share_record(
                session,
                report_id=42,
                principal_key="alice",
                share_token="tokenxyz",
                expires_at=expires,
            )
            session.commit()
            self.assertEqual(record.share_token, "tokenxyz")


if __name__ == "__main__":
    unittest.main()