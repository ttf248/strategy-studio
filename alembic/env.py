from __future__ import annotations

from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from strategy_studio.core.runtime_config import get_runtime_config_path, load_and_activate_default_runtime_config
from strategy_studio.persistence.engine import Base
from strategy_studio.persistence import models  # noqa: F401
from strategy_studio.persistence.settings import load_platform_settings


config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def _ensure_runtime_config_loaded() -> None:
    if get_runtime_config_path() is None:
        load_and_activate_default_runtime_config()


def _database_url() -> str:
    _ensure_runtime_config_loaded()
    return load_platform_settings().database.url


def run_migrations_offline() -> None:
    context.configure(url=_database_url(), target_metadata=target_metadata, literal_binds=True, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        {**config.get_section(config.config_ini_section, {}), "sqlalchemy.url": _database_url()},
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()

