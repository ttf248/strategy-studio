from __future__ import annotations

from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pytest
from sqlalchemy import event

from strategy_studio.domains.market_data import universe_service
from strategy_studio.persistence.models import MarketUniverseSnapshot
from strategy_studio.persistence.repositories import market_universe as repository
from tests.服务层单测.test_recent_signal_segments import _make_sqlite_session_factory


@pytest.mark.parametrize("ttl_days", [0, 7, 10])
def test_grouped_freshness_matches_per_market_queries_and_uses_one_statement(ttl_days: int) -> None:
    factory = _make_sqlite_session_factory()
    now = datetime(2026, 10, 28, 12, tzinfo=UTC)
    market_codes = [" us ", "hk", "CN", "JP", "EMPTY"]

    with factory() as session:
        session.add_all(
            [
                MarketUniverseSnapshot(
                    id=1, market_code="US", symbol="US-NEW", refreshed_at=now - timedelta(days=1)
                ),
                MarketUniverseSnapshot(
                    id=2, market_code="US", symbol="US-OLD", refreshed_at=now - timedelta(days=3)
                ),
                MarketUniverseSnapshot(
                    id=3, market_code="HK", symbol="HK-STALE", refreshed_at=now - timedelta(days=8)
                ),
                MarketUniverseSnapshot(
                    id=4, market_code="JP", symbol="JP-BOUNDARY", refreshed_at=now - timedelta(days=7)
                ),
                MarketUniverseSnapshot(
                    id=5, market_code="OTHER", symbol="OUT-OF-SCOPE", refreshed_at=now
                ),
            ]
        )
        session.commit()

        expected = [
            repository.get_market_universe_freshness(
                session, market_code, now=now, ttl_days=ttl_days
            )
            for market_code in market_codes
        ]
        statements: list[str] = []

        def count_statement(_connection, _cursor, statement, _parameters, _context, _executemany) -> None:
            statements.append(statement)

        event.listen(factory.kw["bind"], "before_cursor_execute", count_statement)
        try:
            actual = repository.list_market_universe_freshness(
                session, market_codes, now=now, ttl_days=ttl_days
            )
        finally:
            event.remove(factory.kw["bind"], "before_cursor_execute", count_statement)

    assert actual == expected
    assert [item["market_code"] for item in actual] == ["US", "HK", "CN", "JP", "EMPTY"]
    assert actual[0]["count"] == 2
    assert actual[1]["is_stale"] is (8 > max(1, ttl_days))
    assert actual[2] == {
        "market_code": "CN",
        "count": 0,
        "refreshed_at": None,
        "age_days": None,
        "is_stale": True,
    }
    assert actual[3]["is_stale"] is (7 > max(1, ttl_days))
    assert len(statements) == 1


def test_grouped_freshness_empty_input_does_not_query() -> None:
    factory = _make_sqlite_session_factory()
    with factory() as session:
        statements: list[str] = []

        def count_statement(_connection, _cursor, statement, _parameters, _context, _executemany) -> None:
            statements.append(statement)

        event.listen(factory.kw["bind"], "before_cursor_execute", count_statement)
        try:
            result = repository.list_market_universe_freshness(session, [])
        finally:
            event.remove(factory.kw["bind"], "before_cursor_execute", count_statement)

    assert result == []
    assert statements == []


def test_list_all_market_freshness_uses_one_session_and_grouped_repository_read() -> None:
    session = object()
    market_codes = ["US", "HK", "CN", "JP"]
    expected = [{"market_code": code} for code in market_codes]

    with (
        patch.object(universe_service, "list_supported_markets", return_value=market_codes),
        patch.object(universe_service, "open_session") as open_session,
        patch.object(
            universe_service, "_list_market_universe_freshness", return_value=expected
        ) as grouped_read,
    ):
        open_session.return_value.__enter__.return_value = session
        actual = universe_service.list_all_market_freshness()

    assert actual == expected
    open_session.assert_called_once_with()
    grouped_read.assert_called_once_with(session, market_codes)
