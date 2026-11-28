"""用户级资料仓储与 schema 契约测试。

覆盖：
- 5 张新表的 ORM 模型字段 / 约束 / 索引；
- ``strategy_studio.persistence.repositories.user_artifacts`` 关键入口（收藏幂等、
  备注 upsert、模板版本自增、分享创建 / 撤销）的 SQL 生成逻辑；
- ``strategy_studio.persistence.principal`` 默认值与环境变量覆盖。

SQLite 默认不支持 JSONB / ON CONFLICT DO NOTHING，因此 repository 行为用
``_SessionDouble`` 模拟；schema 契约仅依赖 SQLAlchemy metadata，不实际
创建表（PostgreSQL 集成侧由运行库验证，本文件只覆盖 ORM 契约）。
"""

from __future__ import annotations

import re
import unittest
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

from sqlalchemy import select

from strategy_studio.persistence import models  # noqa: F401  触发模型注册
from strategy_studio.persistence.engine import Base
from strategy_studio.persistence.principal import (
    DEFAULT_PRINCIPAL_KEY,
    resolve_principal_key,
)
from strategy_studio.persistence.models import (
    ReportArtifactExport,
    ReportFavorite,
    ReportNote,
    ReportShare,
    TemplateRevision,
)
from strategy_studio.persistence.repositories import user_artifacts


class SchemaContractTests(unittest.TestCase):
    """校验 5 张新表在 metadata 中的 schema 定义。"""

    @classmethod
    def setUpClass(cls) -> None:
        cls.metadata = Base.metadata

    def test_five_new_tables_registered(self) -> None:
        expected = {
            "report_artifacts_export",
            "report_shares",
            "report_favorites",
            "report_notes",
            "template_revisions",
        }
        actual = set(self.metadata.tables.keys())
        missing = expected - actual
        self.assertFalse(missing, msg=f"缺少新表：{missing}")

    def test_user_artifacts_share_principal_key_index(self) -> None:
        for table_name in (
            "report_artifacts_export",
            "report_shares",
            "report_favorites",
            "report_notes",
        ):
            table = self.metadata.tables[table_name]
            self.assertIn("principal_key", table.c, msg=f"{table_name} 缺少 principal_key 列")
            self.assertTrue(
                any("principal_key" in (index.name or "") for index in table.indexes),
                msg=f"{table_name} 需要 principal_key 索引",
            )

    def test_user_artifacts_fk_to_backtest_reports(self) -> None:
        for table_name in (
            "report_artifacts_export",
            "report_shares",
            "report_favorites",
            "report_notes",
        ):
            table = self.metadata.tables[table_name]
            fk_targets = [fk.target_fullname for fk in table.foreign_keys]
            self.assertIn(
                "backtest_reports.id", fk_targets, msg=f"{table_name} 应外键到 backtest_reports"
            )
            for fk in table.foreign_keys:
                self.assertEqual(
                    fk.ondelete,
                    "CASCADE",
                    msg=f"{table_name}.{fk.parent.name} 必须 ON DELETE CASCADE",
                )

    def test_template_revisions_fk_to_parameter_templates(self) -> None:
        table = self.metadata.tables["template_revisions"]
        fk_targets = [fk.target_fullname for fk in table.foreign_keys]
        self.assertIn("strategy_parameter_templates.id", fk_targets)
        for fk in table.foreign_keys:
            self.assertEqual(fk.ondelete, "CASCADE")

    def test_unique_constraints(self) -> None:
        fav = self.metadata.tables["report_favorites"]
        self.assertTrue(
            any("uq_report_favorites_principal_report" == uq.name for uq in fav.constraints)
        )
        note = self.metadata.tables["report_notes"]
        self.assertTrue(
            any("uq_report_notes_principal_report" == uq.name for uq in note.constraints)
        )
        share = self.metadata.tables["report_shares"]
        self.assertTrue(
            any("uq_report_shares_principal_token" == uq.name for uq in share.constraints)
        )
        rev = self.metadata.tables["template_revisions"]
        self.assertTrue(
            any("uq_template_revisions_template_version" == uq.name for uq in rev.constraints)
        )


class PrincipalResolutionTests(unittest.TestCase):
    """``resolve_principal_key`` 的优先级解析。"""

    def tearDown(self) -> None:
        from strategy_studio.core.runtime_config import RuntimeConfig, activate_runtime_config

        activate_runtime_config(RuntimeConfig())

    def test_default_when_no_input(self) -> None:
        from strategy_studio.core.runtime_config import RuntimeConfig, activate_runtime_config

        activate_runtime_config(RuntimeConfig(principal_key=""))
        self.assertEqual(resolve_principal_key(), DEFAULT_PRINCIPAL_KEY)
        self.assertEqual(resolve_principal_key(""), DEFAULT_PRINCIPAL_KEY)
        self.assertEqual(resolve_principal_key("   "), DEFAULT_PRINCIPAL_KEY)

    def test_yaml_config_overrides_default(self) -> None:
        from strategy_studio.core.runtime_config import RuntimeConfig, activate_runtime_config

        activate_runtime_config(RuntimeConfig(principal_key="ci-runner"))
        self.assertEqual(resolve_principal_key(), "ci-runner")

    def test_explicit_overrides_yaml_config(self) -> None:
        from strategy_studio.core.runtime_config import RuntimeConfig, activate_runtime_config

        activate_runtime_config(RuntimeConfig(principal_key="ci-runner"))
        self.assertEqual(resolve_principal_key("reviewer"), "reviewer")

    def test_explicit_strips_whitespace(self) -> None:
        self.assertEqual(resolve_principal_key("  user-a  "), "user-a")


class _ExecuteResult:
    def __init__(self, rowcount: int = 0, rows: list[Any] | None = None) -> None:
        self.rowcount = rowcount
        self._rows = rows or []

    def all(self) -> list[Any]:
        return list(self._rows)


class _SessionDouble:
    """轻量 Session 替身：仅记录 execute/scalars 调用，不实际持久化。

    仓储测试通过它验证：
    - ``execute`` 收到的 SQL 是否包含关键字段（principal_key / report_id）；
    - 是否调用 ``flush``；
    - 当 ``get_share_by_token`` / ``get_note`` / ``get_latest_template_version``
      之类的读路径被调用时，返回预设结果。
    """

    def __init__(
        self,
        *,
        fetch_by_token: ReportShare | None = None,
        fetch_note: ReportNote | None = None,
        latest_template_version: int | None = None,
        row_count: int = 1,
        auto_return_inserted: bool = True,
    ) -> None:
        self.executed_statements: list[Any] = []
        self.scalars_results: list[Any] = []
        self.added: list[Any] = []
        self.flushed = 0
        self._fetch_by_token = fetch_by_token
        self._fetch_note = fetch_note
        self._latest_template_version = latest_template_version
        self._row_count = row_count
        self._auto_return_inserted = auto_return_inserted
        # 记录最近一次 INSERT 的目标表与 ``values()``，便于回读。
        self._last_insert_kind: str | None = None
        self._last_insert_values: dict[str, Any] | None = None

    def execute(self, statement: Any) -> _ExecuteResult:
        self.executed_statements.append(statement)
        compiled = str(statement.compile(compile_kwargs={"literal_binds": True}))
        if "INSERT INTO report_favorites" in compiled:
            self._last_insert_kind = "report_favorites"
            self._last_insert_values = self._extract_values(compiled)
            return _ExecuteResult(rowcount=1)
        if "INSERT INTO report_notes" in compiled:
            self._last_insert_kind = "report_notes"
            self._last_insert_values = self._extract_values(compiled)
            return _ExecuteResult(rowcount=1)
        if "DELETE FROM report_favorites" in compiled:
            return _ExecuteResult(rowcount=self._row_count)
        if "DELETE FROM report_notes" in compiled:
            return _ExecuteResult(rowcount=self._row_count)
        return _ExecuteResult(rowcount=self._row_count)

    def scalars(self, statement: Any) -> Any:
        self.executed_statements.append(statement)
        compiled = str(statement.compile(compile_kwargs={"literal_binds": True}))
        if "report_shares.share_token" in compiled:
            return SimpleScalar(self._fetch_by_token)
        if "template_revisions.version" in compiled:
            return SimpleScalar(
                self._latest_template_version if self._latest_template_version else None
            )
        # 写后回读：根据最近一次 INSERT 的目标表，返回合成实体。
        if self._auto_return_inserted and self._last_insert_values is not None:
            if "report_favorites" in compiled and self._last_insert_kind == "report_favorites":
                return SimpleScalar(self._build_favorite_from_last_insert())
            if "report_notes" in compiled and self._last_insert_kind == "report_notes":
                return SimpleScalar(self._build_note_from_last_insert())
        if "report_notes" in compiled and self._fetch_note is not None:
            return SimpleScalar(self._fetch_note)
        return SimpleScalar(None)

    @staticmethod
    def _extract_values(compiled: str) -> dict[str, Any]:
        """从 ``INSERT INTO ... VALUES (...)`` 中抠出 ``col=:col`` 列表。

        SQLAlchemy ``literal_binds`` 会把参数替换成字面量；这里只取
        ``VALUES (a, b, c)`` 内部的关键字段。简化版：返回整段给上层处理。
        """
        return {"_raw": compiled}

    def _build_favorite_from_last_insert(self) -> Any:
        raw = (self._last_insert_values or {}).get("_raw", "")
        # ``VALUES ('alice', 42, ...)`` 是 SQLAlchemy 在 ``literal_binds=True``
        # 下的渲染格式，按位置读，避免对单引号/反斜杠做正则转义。
        import re

        values_match = re.search(r"VALUES \(([^)]+)\)", raw)
        if not values_match:
            return SimpleNamespace(principal_key="unknown", report_id=0)
        parts = [item.strip() for item in values_match.group(1).split(",")]
        principal = parts[0].strip("'") if len(parts) > 0 else "unknown"
        try:
            report_id = int(parts[1]) if len(parts) > 1 else 0
        except ValueError:
            report_id = 0
        return SimpleNamespace(principal_key=principal, report_id=report_id)

    def _build_note_from_last_insert(self) -> Any:
        raw = (self._last_insert_values or {}).get("_raw", "")
        # ``VALUES ('alice', 1, 'updated', NULL, NULL)`` 是 SQLAlchemy
        # 在 ``literal_binds=True`` 下的渲染格式，按位置读。
        import re

        values_match = re.search(r"VALUES \(([^)]+)\)", raw)
        if not values_match:
            return SimpleNamespace(principal_key="unknown", report_id=0, body="")
        parts = [item.strip() for item in values_match.group(1).split(",")]
        # parts[0]=principal_key, [1]=report_id, [2]=body, [3,4]=NULL
        principal = parts[0].strip("'") if len(parts) > 0 else "unknown"
        try:
            report_id = int(parts[1]) if len(parts) > 1 else 0
        except ValueError:
            report_id = 0
        body = parts[2].strip("'") if len(parts) > 2 else ""
        return SimpleNamespace(
            principal_key=principal, report_id=report_id, body=body
        )

    @staticmethod
    def _regex_pull(text: str, pattern: str) -> str | None:
        """保留以备扩展；当前实现走 ``_build_*`` 的位置解析。"""
        import re

        match = re.search(pattern, text)
        return match.group(1) if match else None

    def add(self, instance: Any) -> None:
        self.added.append(instance)

    def flush(self) -> None:
        self.flushed += 1


class SimpleScalar:
    def __init__(self, value: Any) -> None:
        self._value = value

    def first(self) -> Any:
        return self._value

    def all(self) -> list[Any]:
        return [self._value] if self._value is not None else []


class FavoriteRepositoryTests(unittest.TestCase):
    def test_add_favorite_emits_insert_with_principal_and_report(self) -> None:
        session = _SessionDouble(row_count=1)
        user_artifacts.add_favorite(
            session, principal_key="alice", report_id=42
        )
        self.assertEqual(session.flushed, 1)
        self.assertEqual(len(session.executed_statements), 2)  # insert + select
        # 第二次执行是 upsert 后的回读
        read_statement = session.executed_statements[1]
        compiled = str(read_statement.compile(compile_kwargs={"literal_binds": True}))
        self.assertIn("report_favorites", compiled)
        self.assertIn("alice", compiled)
        self.assertIn("42", compiled)

    def test_remove_favorite_returns_affected_rows(self) -> None:
        session = _SessionDouble(row_count=1)
        affected = user_artifacts.remove_favorite(
            session, principal_key="bob", report_id=7
        )
        self.assertEqual(affected, 1)
        compiled = str(session.executed_statements[0].compile(compile_kwargs={"literal_binds": True}))
        self.assertIn("DELETE FROM report_favorites", compiled)
        self.assertIn("bob", compiled)
        self.assertIn("7", compiled)

    def test_remove_favorite_returns_zero_when_missing(self) -> None:
        session = _SessionDouble(row_count=0)
        affected = user_artifacts.remove_favorite(
            session, principal_key="bob", report_id=999
        )
        self.assertEqual(affected, 0)


class NoteRepositoryTests(unittest.TestCase):
    def test_upsert_emits_insert_on_conflict(self) -> None:
        # 不预置 fetch_note；upsert 后会回读，返回最后 add 的 Note 实例。
        session = _SessionDouble()
        note = user_artifacts.upsert_note(
            session, principal_key="alice", report_id=1, body="updated"
        )
        self.assertEqual(session.flushed, 1)
        self.assertEqual(note.body, "updated")
        compiled_first = str(
            session.executed_statements[0].compile(compile_kwargs={"literal_binds": True})
        )
        self.assertIn("INSERT INTO report_notes", compiled_first)
        self.assertIn("ON CONFLICT", compiled_first.upper())
        self.assertIn("updated", compiled_first)

    def test_get_note_returns_none_when_missing(self) -> None:
        session = _SessionDouble(fetch_note=None)
        result = user_artifacts.get_note(
            session, principal_key="alice", report_id=42
        )
        self.assertIsNone(result)

    def test_delete_note_returns_affected_rows(self) -> None:
        session = _SessionDouble(row_count=1)
        affected = user_artifacts.delete_note(
            session, principal_key="alice", report_id=2
        )
        self.assertEqual(affected, 1)


class TemplateRevisionTests(unittest.TestCase):
    def test_record_template_revision_increments_version(self) -> None:
        # 第一条：latest_version 为 0，期望 version=1
        first_session = _SessionDouble(latest_template_version=None)
        template = SimpleNamespace(
            id=99,
            template_key="tpl",
            template_name="name",
            strategy_kind="grid",
            interval="1d",
            execution_profile="realistic",
            validation_start="",
            lookback_days=120,
            validation_ratio=0.3,
            jobs=4,
            execution_overrides_json={},
            parameter_space_json={},
            description="",
            is_active=True,
            is_default=False,
        )
        first = user_artifacts.record_template_revision(
            session=first_session, template=template, change_summary="create"
        )
        self.assertEqual(first.version, 1)
        self.assertEqual(len(first_session.added), 1)

        # 第二条：latest_version 为 1，期望 version=2
        second_session = _SessionDouble(latest_template_version=1)
        second = user_artifacts.record_template_revision(
            session=second_session, template=template, change_summary="update"
        )
        self.assertEqual(second.version, 2)
        self.assertEqual(second.snapshot_json["template_key"], "tpl")
        self.assertEqual(second.snapshot_json["parameter_space_json"], {})

    def test_get_latest_template_version_zero_when_no_history(self) -> None:
        session = _SessionDouble(latest_template_version=None)
        result = user_artifacts.get_latest_template_version(session, template_id=99)
        self.assertEqual(result, 0)


class ShareRepositoryTests(unittest.TestCase):
    def test_create_share_adds_entity(self) -> None:
        session = _SessionDouble()
        expires = datetime.now(UTC) + timedelta(days=7)
        record = user_artifacts.create_share_record(
            session,
            report_id=99,
            principal_key="alice",
            share_token="abc123",
            expires_at=expires,
        )
        self.assertEqual(len(session.added), 1)
        self.assertEqual(record.share_token, "abc123")
        self.assertEqual(session.flushed, 1)

    def test_revoke_share_sets_revoked_at(self) -> None:
        share = SimpleNamespace(revoked_at=None)
        session = _SessionDouble()
        user_artifacts.revoke_share(session, share)
        self.assertIsNotNone(share.revoked_at)

    def test_get_share_by_token_returns_none(self) -> None:
        session = _SessionDouble(fetch_by_token=None)
        self.assertIsNone(user_artifacts.get_share_by_token(session, "missing"))


class ExportRecordRepositoryTests(unittest.TestCase):
    def test_create_export_record_populates_fields(self) -> None:
        session = _SessionDouble()
        record = user_artifacts.create_export_record(
            session,
            report_id=5,
            principal_key="alice",
            format="pdf",
            payload_path="/tmp/report-5.pdf",
            requested_by="alice",
        )
        self.assertEqual(record.format, "pdf")
        self.assertEqual(record.payload_path, "/tmp/report-5.pdf")
        self.assertEqual(record.status, "completed")
        self.assertEqual(record.requested_by, "alice")
        self.assertEqual(len(session.added), 1)


class ListFavoriteReportRecordsTests(unittest.TestCase):
    def test_list_favorite_report_ids_builds_correct_query(self) -> None:
        session = _SessionDouble()
        user_artifacts.list_favorite_report_ids(session, principal_key="alice")
        self.assertEqual(len(session.executed_statements), 1)
        compiled = str(
            session.executed_statements[0].compile(compile_kwargs={"literal_binds": True})
        )
        self.assertIn("report_favorites", compiled)
        self.assertIn("alice", compiled)


class SmokeImportTests(unittest.TestCase):
    """冒烟导入：模块级导出符号必须存在。"""

    def test_repository_module_public_symbols(self) -> None:
        expected = {
            "add_favorite",
            "create_export_record",
            "create_share_record",
            "delete_note",
            "get_latest_template_version",
            "get_note",
            "get_share_by_token",
            "list_active_shares",
            "list_export_records",
            "list_favorite_report_ids",
            "list_favorite_report_records",
            "list_template_revisions",
            "record_template_revision",
            "remove_favorite",
            "revoke_share",
            "upsert_note",
        }
        actual = set(dir(user_artifacts))
        self.assertTrue(expected.issubset(actual), msg=f"缺少：{expected - actual}")

    def test_models_module_includes_new_tables(self) -> None:
        for symbol in (
            "ReportArtifactExport",
            "ReportShare",
            "ReportFavorite",
            "ReportNote",
            "TemplateRevision",
        ):
            self.assertTrue(
                hasattr(models, symbol), msg=f"strategy_studio.persistence.models 缺少 {symbol}"
            )
            cls = getattr(models, symbol)
            self.assertTrue(
                isinstance(cls, type) and issubclass(cls, Base),
                msg=f"{symbol} 必须是 SQLAlchemy 模型",
            )


class AlembicRevisionTests(unittest.TestCase):
    """迁移脚本必须能从最新版本平滑升级。"""

    def test_migration_file_exists(self) -> None:
        from pathlib import Path

        repo_root = Path(__file__).resolve().parents[2]
        migration_path = (
            repo_root
            / "alembic"
            / "versions"
            / "20260614_0014_user_artifacts_and_shares.py"
        )
        self.assertTrue(migration_path.exists(), msg=f"{migration_path} 不存在")

    def test_migration_chain_continuity(self) -> None:
        from pathlib import Path

        repo_root = Path(__file__).resolve().parents[2]
        versions_dir = repo_root / "alembic" / "versions"
        # 按文件名自然排序拿到所有迁移；最新一条的 down_revision 必须等于
        # 上一条迁移的 revision；命中即说明迁移链连续。
        files = sorted(versions_dir.glob("2026*.py"))
        if not files:
            self.skipTest("alembic versions 为空")
        previous_revision: str | None = None
        for index, path in enumerate(files):
            content = path.read_text(encoding="utf-8")
            revision_match = re.search(r'^revision\s*=\s*"([^"]+)"', content, re.MULTILINE)
            down_match = re.search(r'^down_revision\s*=\s*"([^"]+)"', content, re.MULTILINE)
            self.assertIsNotNone(revision_match, f"{path.name} 缺少 revision 字段")
            current_revision = revision_match.group(1)  # type: ignore[union-attr]
            # 首条迁移允许 down_revision 缺失或为 None（基础迁移）。
            current_down = down_match.group(1) if down_match is not None else None
            if previous_revision is not None:
                # 除 head 之外，每条迁移的 down_revision 都应等于上一条 revision。
                self.assertEqual(
                    current_down,
                    previous_revision,
                    f"{path.name} 的 down_revision 与上一条 revision 不一致："
                    f"expected={previous_revision} actual={current_down}",
                )
            else:
                self.assertIsNone(
                    current_down,
                    f"{path.name} 第一条迁移 down_revision 应为 None（基础迁移），"
                    f"实际为 {current_down!r}",
                )
            previous_revision = current_revision
        # 最后一次循环的索引（index）应等于 files 数减 1，循环正常完成。
        self.assertEqual(index + 1, len(files))


if __name__ == "__main__":
    unittest.main()
