import random

from sqlalchemy import event

from strategy_studio.persistence.repositories.market_data import (
    list_active_daily_coverage_symbols,
    list_instrument_coverages,
)
from tools.measure_market_coverage_totals import coverage_database


def _legacy_daily_coverage_symbols(session):
    symbols = set()
    for row in list_instrument_coverages(session):
        symbol = str(row.get("symbol") or "").strip().upper()
        interval = str(row.get("interval") or "").strip().lower()
        if symbol and interval == "1d":
            symbols.add((symbol, str(row.get("exchange") or "")))
    return symbols


def test_daily_coverage_projection_matches_legacy_rows_for_mixed_data():
    generator = random.Random(20261028)
    rows = [
        {
            "instrument_symbol": generator.choice(["SPY", "qqq", " 1810.HK ", "", "  "]),
            "instrument_name": f"名称 {index}",
            "instrument_exchange": generator.choice(["US", "HK", "", "SH", "SZ"]),
            "interval": generator.choice(["1d", " 1D ", "1D", "15m", "1w", ""]),
            "source_kind": generator.choice(["market_data_series", "other"]),
            "provider_key": generator.choice(["yahoo", "other"]),
            "adjustment_kind": generator.choice(["raw", "adjusted", ""]),
            "is_active": generator.choice([True, False]),
            "bar_count": generator.randint(-2, 100000),
        }
        for index in range(500)
    ]
    rows.extend([
        {"instrument_symbol": "DUP", "instrument_name": "first", "instrument_exchange": "US",
         "interval": "1d", "source_kind": "market_data_series", "is_active": True, "bar_count": 10},
        {"instrument_symbol": "DUP", "instrument_name": "second", "instrument_exchange": "US",
         "interval": "1d", "source_kind": "market_data_series", "is_active": True, "bar_count": 20,
         "provider_key": "other", "adjustment_kind": "adjusted"},
        {"instrument_symbol": "MULTI", "instrument_name": "US row", "instrument_exchange": "US",
         "interval": "1d", "source_kind": "market_data_series", "is_active": True, "bar_count": 30},
        {"instrument_symbol": "MULTI", "instrument_name": "CN row", "instrument_exchange": "SH",
         "interval": " 1D ", "source_kind": "market_data_series", "is_active": True, "bar_count": 30},
    ])

    with coverage_database(rows) as (factory, _):
        with factory() as session:
            expected = _legacy_daily_coverage_symbols(session)
        with factory() as session:
            actual = {
                (str(symbol or "").strip().upper(), str(exchange or ""))
                for symbol, exchange in list_active_daily_coverage_symbols(session)
                if str(symbol or "").strip()
            }

    assert actual == expected
    assert ("MULTI", "US") in actual and ("MULTI", "SH") in actual


def test_daily_coverage_projection_uses_one_query_without_orm_entities():
    rows = [
        {"instrument_symbol": "SPY", "instrument_name": "SPDR", "instrument_exchange": "US",
         "interval": "1d", "source_kind": "market_data_series", "is_active": True, "bar_count": 10},
        {"instrument_symbol": "SPY", "instrument_name": "SPDR", "instrument_exchange": "US",
         "interval": "15m", "source_kind": "market_data_series", "is_active": True, "bar_count": 20},
        {"instrument_symbol": "QQQ", "instrument_name": "Invesco", "instrument_exchange": "US",
         "interval": "1d", "source_kind": "market_data_series", "is_active": True, "bar_count": 0},
    ]
    with coverage_database(rows) as (factory, engine):
        statements = []
        loaded = []

        def on_sql(*_args):
            statements.append(True)

        event.listen(engine, "after_cursor_execute", on_sql)
        try:
            with factory() as session:
                event.listen(
                    session,
                    "loaded_as_persistent",
                    lambda _session, instance: loaded.append(type(instance).__name__),
                )
                result = list_active_daily_coverage_symbols(session)
        finally:
            event.remove(engine, "after_cursor_execute", on_sql)

    assert result == [("SPY", "US")]
    assert len(statements) == 1
    assert loaded == []
