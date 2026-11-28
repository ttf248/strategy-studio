from __future__ import annotations

import runpy
import unittest
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from strategy_studio.persistence.engine import Base


class AlembicEnvImportTests(unittest.TestCase):
    """验证 Alembic 入口能加载最新 persistence 模型注册。"""

    def test_env_offline_mode_uses_persistence_models_metadata(self) -> None:
        repo_root = Path(__file__).resolve().parents[2]
        env_path = repo_root / "alembic" / "env.py"

        config = SimpleNamespace(
            config_file_name=None,
            config_ini_section="alembic",
            get_section=lambda _name, default=None: default or {},
        )
        configure = MagicMock()
        run_migrations = MagicMock()
        begin_transaction = MagicMock()
        begin_transaction.return_value.__enter__.return_value = None
        begin_transaction.return_value.__exit__.return_value = False

        fake_settings = SimpleNamespace(database=SimpleNamespace(url="postgresql://example/test"))

        with ExitStack() as stack:
            stack.enter_context(patch("alembic.context.config", config, create=True))
            stack.enter_context(patch("alembic.context.is_offline_mode", return_value=True))
            stack.enter_context(patch("alembic.context.configure", configure))
            stack.enter_context(patch("alembic.context.begin_transaction", begin_transaction))
            stack.enter_context(patch("alembic.context.run_migrations", run_migrations))
            stack.enter_context(patch("strategy_studio.core.runtime_config.get_runtime_config_path", return_value=Path("config/strategy-studio.local.yaml")))
            stack.enter_context(
                patch(
                    "strategy_studio.persistence.settings.load_platform_settings",
                    return_value=fake_settings,
                )
            )

            namespace = runpy.run_path(str(env_path))

        self.assertIs(namespace["target_metadata"], Base.metadata)
        configure.assert_called_once_with(
            url="postgresql://example/test",
            target_metadata=Base.metadata,
            literal_binds=True,
            compare_type=True,
        )
        begin_transaction.assert_called_once_with()
        run_migrations.assert_called_once_with()

    def test_env_offline_mode_loads_default_runtime_config_when_process_has_no_active_yaml(self) -> None:
        repo_root = Path(__file__).resolve().parents[2]
        env_path = repo_root / "alembic" / "env.py"

        config = SimpleNamespace(
            config_file_name=None,
            config_ini_section="alembic",
            get_section=lambda _name, default=None: default or {},
        )
        configure = MagicMock()
        run_migrations = MagicMock()
        begin_transaction = MagicMock()
        begin_transaction.return_value.__enter__.return_value = None
        begin_transaction.return_value.__exit__.return_value = False
        fake_settings = SimpleNamespace(database=SimpleNamespace(url="postgresql://example/test"))

        with ExitStack() as stack:
            stack.enter_context(patch("alembic.context.config", config, create=True))
            stack.enter_context(patch("alembic.context.is_offline_mode", return_value=True))
            stack.enter_context(patch("alembic.context.configure", configure))
            stack.enter_context(patch("alembic.context.begin_transaction", begin_transaction))
            stack.enter_context(patch("alembic.context.run_migrations", run_migrations))
            stack.enter_context(patch("strategy_studio.core.runtime_config.get_runtime_config_path", return_value=None))
            stack.enter_context(patch("strategy_studio.core.runtime_config.load_and_activate_default_runtime_config"))
            stack.enter_context(
                patch(
                    "strategy_studio.persistence.settings.load_platform_settings",
                    return_value=fake_settings,
                )
            )

            runpy.run_path(str(env_path))

        configure.assert_called_once()


if __name__ == "__main__":
    unittest.main()
