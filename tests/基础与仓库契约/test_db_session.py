from __future__ import annotations

import unittest
from unittest.mock import patch

from strategy_studio.core.runtime_config import (
    DatabaseRuntimeConfig,
    RuntimeConfig,
    activate_runtime_config,
)
from strategy_studio.persistence import session as db_session
from strategy_studio.persistence import settings as db_settings


class _SessionDouble:
    def __init__(self) -> None:
        self.commits = 0
        self.rollbacks = 0
        self.closes = 0

    def commit(self) -> None:
        self.commits += 1

    def rollback(self) -> None:
        self.rollbacks += 1

    def close(self) -> None:
        self.closes += 1


class DatabaseSessionTests(unittest.TestCase):
    def tearDown(self) -> None:
        db_session.get_engine.cache_clear()
        db_session.get_session_factory.cache_clear()
        activate_runtime_config(RuntimeConfig())

    def test_get_engine_uses_yaml_pool_settings(self) -> None:
        activate_runtime_config(
            RuntimeConfig(
                database=DatabaseRuntimeConfig(
                    url="postgresql+psycopg://postgres@localhost:5432/strategy_studio",
                    pool_size=9,
                    max_overflow=4,
                    pool_timeout=12,
                    pool_recycle=600,
                )
            )
        )
        with patch("strategy_studio.persistence.session.create_engine", return_value=object()) as mock_create_engine:
            db_session.get_engine.cache_clear()
            db_session.get_engine()

        kwargs = mock_create_engine.call_args.kwargs
        self.assertEqual(kwargs["pool_size"], 9)
        self.assertEqual(kwargs["max_overflow"], 4)
        self.assertEqual(kwargs["pool_timeout"], 12)
        self.assertEqual(kwargs["pool_recycle"], 600)
        self.assertTrue(kwargs["pool_pre_ping"])

    def test_default_pool_settings_are_used_without_yaml_override(self) -> None:
        settings = db_settings.load_platform_settings()

        self.assertEqual(settings.database.pool_size, 5)
        self.assertEqual(settings.database.max_overflow, 5)

    def test_session_scope_commits_and_closes_on_success(self) -> None:
        session = _SessionDouble()
        with patch("strategy_studio.persistence.session.open_session", return_value=session):
            with db_session.session_scope() as managed_session:
                self.assertIs(managed_session, session)

        self.assertEqual(session.commits, 1)
        self.assertEqual(session.rollbacks, 0)
        self.assertEqual(session.closes, 1)

    def test_session_scope_rolls_back_and_closes_on_error(self) -> None:
        session = _SessionDouble()
        with patch("strategy_studio.persistence.session.open_session", return_value=session):
            with self.assertRaisesRegex(RuntimeError, "boom"):
                with db_session.session_scope():
                    raise RuntimeError("boom")

        self.assertEqual(session.commits, 0)
        self.assertEqual(session.rollbacks, 1)
        self.assertEqual(session.closes, 1)


if __name__ == "__main__":
    unittest.main()
