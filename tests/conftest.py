"""普通测试禁止隐式访问 PostgreSQL；联机用例须显式声明隔离库。"""
from __future__ import annotations

import pytest
from sqlalchemy.engine import Engine

from tests.runtime_config import section


@pytest.fixture(autouse=True, scope="session")
def isolated_postgresql_connections():
    allowed_names = set(section("database").get("allowed_names", []))
    original = Engine.connect

    def connect(engine, *args, **kwargs):
        if engine.url.get_backend_name() == "postgresql" and engine.url.database not in allowed_names:
            raise AssertionError(
                "测试禁止连接未声明的 PostgreSQL 数据库；请使用隔离库并在 "
                "tests/test-runtime.local.yaml 的 database.allowed_names 中列出库名。"
            )
        return original(engine, *args, **kwargs)

    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setattr(Engine, "connect", connect)
        yield
