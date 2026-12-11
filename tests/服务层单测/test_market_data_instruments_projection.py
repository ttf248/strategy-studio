from contextlib import contextmanager
from datetime import datetime, timedelta
import random

from sqlalchemy import event

from strategy_studio.persistence.repositories.market_data import (
    list_instrument_coverages,
    list_instruments,
)
from strategy_studio.domains.symbols.fuzzy_search import enrich_instrument_aliases
from strategy_studio.persistence.models import Instrument, InstrumentAlias
from tools.measure_market_coverage_totals import coverage_database, coverage_rows


@contextmanager
def instrument_database(rows):
    with coverage_database(rows) as (factory, engine):
        Instrument.__table__.create(engine)
        InstrumentAlias.__table__.create(engine)
        yield factory, engine


def _previous_list_instruments(session):
    """保留改动前的完整覆盖读取与 Python 聚合，作为结果对照。"""
    grouped = {}
    for row in list_instrument_coverages(session):
        entry = grouped.setdefault(
            str(row["symbol"]),
            {
                "symbol": row["symbol"],
                "name": row["name"],
                "exchange": row["exchange"],
                "intervals": [],
                "last_end_time": "",
            },
        )
        entry["intervals"].append(row["interval"])
        if str(row["end_time"]) > str(entry["last_end_time"]):
            entry["last_end_time"] = row["end_time"]
    for symbol, entry in grouped.items():
        entry["aliases"] = list(enrich_instrument_aliases(symbol, str(entry["name"] or "")))
    return list(grouped.values())


def test_list_instruments_preserves_order_duplicates_and_filters():
    rows = [
        {"instrument_symbol": "AAA", "instrument_name": "1d A", "instrument_exchange": "A",
         "interval": "1d", "provider_key": "a", "adjustment_kind": "raw", "bar_count": 10,
         "last_bar_time": datetime(2025, 1, 1)},
        {"instrument_symbol": "AAA", "instrument_name": "1d B", "instrument_exchange": "B",
         "interval": "1d", "provider_key": "b", "adjustment_kind": "adjusted", "bar_count": 20,
         "last_bar_time": datetime(2026, 1, 1)},
        {"instrument_symbol": "AAA", "instrument_name": "15m first", "instrument_exchange": "US",
         "interval": "15m", "provider_key": "yahoo", "adjustment_kind": "raw", "bar_count": 30,
         "last_bar_time": datetime(2024, 1, 1)},
        {"instrument_symbol": "AAA", "interval": "1m", "bar_count": 0},
        {"instrument_symbol": "AAA", "interval": "5m", "bar_count": 4, "is_active": False},
        {"instrument_symbol": "AAA", "interval": "3m", "bar_count": 4, "source_kind": "legacy"},
        {"instrument_symbol": "AAA", "interval": "1w", "bar_count": -2},
        {"instrument_symbol": "BBB", "instrument_name": "无末日行情", "interval": "1d",
         "bar_count": 1, "last_bar_time": None},
    ]
    with instrument_database(rows) as (factory, _):
        with factory() as session:
            assert list_instruments(session) == [
                {
                    "symbol": "AAA", "name": "15m first", "exchange": "US",
                    "intervals": ["15m", "1d", "1d"],
                    "last_end_time": "2026-01-01 00:00:00",
                    "aliases": list(enrich_instrument_aliases("AAA", "15m first")),
                },
                {
                    "symbol": "BBB", "name": "无末日行情", "exchange": "US",
                    "intervals": ["1d"], "last_end_time": "",
                    "aliases": list(enrich_instrument_aliases("BBB", "无末日行情")),
                },
            ]


def test_list_instruments_matches_previous_aggregation_for_mixed_rows():
    generator = random.Random(20261028)
    rows = [
        {
            "instrument_symbol": generator.choice(["SPY", "QQQ", "1810.HK", "", "空格 "]),
            "instrument_name": f"名称 {index}",
            "instrument_exchange": generator.choice(["US", "HK", "", "SH"]),
            "interval": generator.choice(["1d", "15m", "1m", "CUSTOM", ""]),
            "source_kind": generator.choice(["market_data_series", "other"]),
            "provider_key": generator.choice(["yahoo", "other"]),
            "adjustment_kind": generator.choice(["raw", "adjusted", ""]),
            "is_active": generator.choice([True, False]),
            "bar_count": generator.randint(-2, 100000),
            "last_bar_time": datetime(2020, 1, 1) + timedelta(days=index),
        }
        for index in range(300)
    ]
    with instrument_database(rows) as (factory, _):
        with factory() as session:
            expected = _previous_list_instruments(session)
        with factory() as session:
            actual = list_instruments(session)
    assert actual == expected


def test_list_instruments_uses_bounded_projection_queries_without_orm_entities():
    with instrument_database(coverage_rows(30)) as (factory, engine):
        statements = []
        def on_sql(*_args):
            statements.append(True)

        event.listen(engine, "after_cursor_execute", on_sql)
        try:
            with factory() as session:
                loaded = []
                event.listen(
                    session,
                    "loaded_as_persistent",
                    lambda _session, instance: loaded.append(type(instance).__name__),
                )
                result = list_instruments(session)
            assert len(result) == 30
            assert len(statements) == 2
            assert loaded == []
        finally:
            event.remove(engine, "after_cursor_execute", on_sql)
