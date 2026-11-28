from collections import defaultdict
import random

import pytest
from sqlalchemy import event

from strategy_studio.persistence.repositories.market_data import _build_backtest_coverage_totals, list_backtest_coverages
from tools.measure_market_coverage_totals import coverage_database, coverage_rows


def original_totals(session):
    """沿用重构前的完整覆盖选择与 Python 聚合，作为行为对照。"""
    rows = list_backtest_coverages(session)
    by_interval = defaultdict(int)
    for row in rows:
        by_interval[str(row["interval"])] += int(row.get("bar_count") or 0)
    return (len({str(row["symbol"]) for row in rows}), sum(int(row.get("bar_count") or 0) for row in rows),
            [{"interval": key, "bar_count": value} for key, value in sorted(by_interval.items())])


@pytest.mark.parametrize("rows,expected", [
    ([], (0, 0, [])),
    ([{}], (1, 100, [{"interval": "1d", "bar_count": 100}])),
    ([{"adjustment_kind": "adjusted"}], (1, 100, [{"interval": "1d", "bar_count": 100}])),
    ([{}, {"adjustment_kind": "adjusted"}], (0, 0, [])),
    ([{}, {}], (0, 0, [])),
    ([{"bar_count": 0}], (1, 0, [{"interval": "1d", "bar_count": 0}])),
    ([{"bar_count": -1}], (1, -1, [{"interval": "1d", "bar_count": -1}])),
    ([{"bar_count": 0}, {"bar_count": 100}], (0, 0, [])),
    ([{}, {"provider_key": "other"}, {"provider_key": "YAHOO"}, {"is_active": False}, {"source_kind": "legacy"}],
     (1, 100, [{"interval": "1d", "bar_count": 100}])),
    ([{"is_active": False}, {"provider_key": "other"}, {"source_kind": "legacy"}], (0, 0, [])),
    ([{"bar_count": 2 ** 40}, {"instrument_symbol": "QQQ", "bar_count": 2 ** 40}],
     (2, 2 ** 41, [{"interval": "1d", "bar_count": 2 ** 41}])),
    ([{"instrument_symbol": "", "interval": ""}], (1, 100, [{"interval": "", "bar_count": 100}])),
    ([{"interval": key} for key in ("z", "A", "15m", "1d", "1m", " ")],
     (1, 600, [{"interval": key, "bar_count": 100} for key in (" ", "15m", "1d", "1m", "A", "z")])),
])
def test_totals_preserve_coverage_selection(rows, expected):
    with coverage_database(rows) as (factory, _):
        with factory() as session:
            assert original_totals(session) == expected
        with factory() as session:
            assert _build_backtest_coverage_totals(session) == expected


def test_randomized_mixed_coverages_match_original():
    generator = random.Random(314159)
    rows = [{"instrument_symbol": generator.choice(["SPY", "QQQ", "1810.HK", "", "空格 "]),
             "interval": generator.choice(["1d", "15m", "1m", "CUSTOM", ""]),
             "source_kind": generator.choice(["market_data_series", "other"]),
             "provider_key": generator.choice(["yahoo", "other"]), "is_active": generator.choice([True, False]),
             "adjustment_kind": generator.choice(["raw", "adjusted", ""]), "bar_count": generator.randint(-5, 100000)}
            for _ in range(300)]
    with coverage_database(rows) as (factory, _):
        with factory() as session:
            expected = original_totals(session)
        with factory() as session:
            assert _build_backtest_coverage_totals(session) == expected


@pytest.mark.parametrize("ambiguous", [False, True])
def test_totals_read_one_query_without_materializing_coverages(ambiguous):
    with coverage_database(coverage_rows(30, ambiguous=ambiguous)) as (factory, engine):
        statements, loaded = [], []
        def on_sql(_connection, _cursor, statement, *_args):
            statements.append(statement)
        event.listen(engine, "after_cursor_execute", on_sql)
        try:
            with factory() as session:
                event.listen(session, "loaded_as_persistent", lambda _session, instance: loaded.append(type(instance).__name__))
                _build_backtest_coverage_totals(session)
            assert len(statements) == 1
            assert loaded == [], "聚合不应加载完整覆盖实体或构造覆盖明细"
        finally:
            event.remove(engine, "after_cursor_execute", on_sql)
