"""工作台在数据库限制模板读取，模板目录仍可读取完整列表。"""
from __future__ import annotations

from contextlib import contextmanager

import pytest
from sqlalchemy import event

from strategy_studio.persistence.models import StrategyParameterTemplate
from strategy_studio.persistence.repositories.templates import list_strategy_templates
from tools.measure_workbench_templates import isolated_workbench, template_database


@pytest.fixture
def database():
    with template_database(60) as value:
        yield value


@contextmanager
def observe(factory, engine):
    loaded, statements = [], []

    def on_load(_session, instance):
        if isinstance(instance, StrategyParameterTemplate):
            loaded.append(instance.id)

    def on_sql(_connection, _cursor, statement, *_args):
        statements.append(statement)

    event.listen(factory, "loaded_as_persistent", on_load)
    event.listen(engine, "after_cursor_execute", on_sql)
    try:
        yield loaded, statements
    finally:
        event.remove(factory, "loaded_as_persistent", on_load)
        event.remove(engine, "after_cursor_execute", on_sql)


@pytest.mark.parametrize("limit", [0, 1, 7, 80, None])
def test_repository_limits_after_filtering_and_keeps_order(database, limit):
    factory, engine = database
    with factory() as session:
        expected = [row.id for row in list_strategy_templates(
            session, strategy_kind="grid", interval="1d", active_only=True,
        )][:limit]
    with observe(factory, engine) as (loaded, statements), factory() as session:
        actual = list_strategy_templates(
            session, strategy_kind="grid", interval="1d", active_only=True, limit=limit,
        )
        assert [row.id for row in actual] == expected
        assert len(loaded) == len(expected)
        assert len(statements) == 1
        assert all(row.is_active and row.strategy_kind == "grid" and row.interval == "1d" for row in actual)


@pytest.mark.parametrize("compact", [False, True])
@pytest.mark.parametrize("requested_limit, expected_count", [(-10, 1), (1, 1), (5, 5), (999, 48)])
def test_snapshot_only_materializes_visible_active_templates(database, compact, requested_limit, expected_count):
    factory, engine = database
    with factory() as session:
        expected = [row.id for row in list_strategy_templates(session, active_only=True)][:expected_count]
    with isolated_workbench(factory) as workbench, observe(factory, engine) as (loaded, statements):
        snapshot = workbench.fetch_workbench_snapshot(compact=compact, template_limit=requested_limit)
        assert [row["id"] for row in snapshot["templates"]] == expected
        assert len(loaded) == expected_count
        assert len(statements) == 1
        assert "LIMIT" in statements[0].upper()
        assert snapshot["templates"][0]["parameter_space_json"]["fixture"] == "p" * 4096
        assert snapshot["templates"][0]["execution_overrides_json"]["commission_bps"] == 5


def test_compact_cache_hit_reads_nothing_and_limit_keys_remain_independent(database):
    factory, engine = database
    with isolated_workbench(factory) as workbench, observe(factory, engine) as (loaded, statements):
        first = workbench.fetch_workbench_snapshot(compact=True, template_limit=1)
        assert len(loaded) == 1
        assert len(statements) == 1
        loaded.clear()
        statements.clear()
        assert workbench.fetch_workbench_snapshot(compact=True, template_limit=1) == first
        assert not loaded and not statements
        wider = workbench.fetch_workbench_snapshot(compact=True, template_limit=5)
        assert len(loaded) == len(wider["templates"]) == 5
        assert len(statements) == 1
        assert wider["templates"][:1] == first["templates"]


def test_template_catalog_remains_unlimited(database):
    factory, _engine = database
    with factory() as session:
        assert len(list_strategy_templates(session)) == 60
        assert len(list_strategy_templates(session, active_only=True)) == 48


def test_empty_template_library_returns_empty_list():
    with template_database(0) as (factory, engine), isolated_workbench(factory) as workbench:
        with observe(factory, engine) as (loaded, statements):
            snapshot = workbench.fetch_workbench_snapshot(compact=True, template_limit=1)
            assert snapshot["templates"] == []
            assert loaded == []
            assert len(statements) == 1


def test_snapshot_applies_200_template_cap_in_database():
    with template_database(300) as (factory, engine), isolated_workbench(factory) as workbench:
        with observe(factory, engine) as (loaded, statements):
            snapshot = workbench.fetch_workbench_snapshot(compact=True, template_limit=999)
            assert len(snapshot["templates"]) == len(loaded) == 200
            assert len(statements) == 1
