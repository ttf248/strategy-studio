from datetime import UTC, datetime

from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from strategy_studio.domains.dashboard.page_summary import (
    summarize_market_data_header,
    summarize_market_data_management_overview,
)
from strategy_studio.persistence.models import Instrument, MarketDataCoverageSummary
from strategy_studio.persistence.repositories.market_data import (
    list_instrument_coverages,
    list_market_data_summary_coverages,
)


def test_dashboard_coverage_projection_preserves_header_and_management_summaries():
    engine = create_engine("sqlite:///:memory:", future=True)
    Instrument.__table__.create(engine)
    MarketDataCoverageSummary.__table__.create(engine)
    try:
        with Session(engine) as session:
            instruments = [
                Instrument(symbol="AAA.US", exchange="US", name="Alpha"),
                Instrument(symbol="0700.HK", exchange="HK", name="Tencent"),
                Instrument(symbol="7203.T", exchange="T", name="Toyota"),
                Instrument(symbol="RAW", exchange="", name="Unknown"),
                Instrument(symbol="EMPTY.US", exchange="US", name="Empty"),
            ]
            session.add_all(instruments)
            session.flush()
            rows = [
                # Duplicate symbol/interval rows retain summed bars and coverage counts.
                (0, "1d", 100, datetime(2026, 1, 1), datetime(2026, 10, 27), True, "market_data_series"),
                (0, "1d", 20, datetime(2026, 2, 1), datetime(2026, 10, 25), True, "market_data_series"),
                (0, "15m", 15, datetime(2026, 10, 1), datetime(2026, 10, 20), True, "market_data_series"),
                (1, "1d", 40, datetime(2026, 1, 1), datetime(2026, 10, 1), True, "market_data_series"),
                (2, "1d", 70, datetime(2026, 1, 1), None, True, "market_data_series"),
                (3, "5m", 30, None, datetime(2026, 10, 26), True, "market_data_series"),
                # The full-list implementation excludes these rows after loading them.
                (4, "1d", 0, None, None, True, "market_data_series"),
                (4, "1d", -2, None, None, True, "market_data_series"),
                (4, "1d", 50, datetime(2026, 1, 1), datetime(2026, 10, 27), False, "market_data_series"),
                (4, "1d", 50, datetime(2026, 1, 1), datetime(2026, 10, 27), True, "legacy"),
            ]
            session.add_all(
                MarketDataCoverageSummary(
                    summary_key=f"coverage-{index}",
                    source_kind=source_kind,
                    instrument_id=instruments[instrument_index].id,
                    instrument_symbol=instruments[instrument_index].symbol,
                    instrument_name=instruments[instrument_index].name,
                    instrument_exchange=instruments[instrument_index].exchange,
                    interval=interval,
                    bar_count=bar_count,
                    first_bar_time=start_time,
                    last_bar_time=end_time,
                    provider_key=f"provider-{index % 2}",
                    adjustment_kind="raw" if index % 2 == 0 else "split",
                    is_active=is_active,
                )
                for index, (instrument_index, interval, bar_count, start_time, end_time, is_active, source_kind)
                in enumerate(rows)
            )
            session.commit()

        with Session(engine) as session:
            legacy_rows = list_instrument_coverages(session)

        statements: list[str] = []

        def record_sql(_connection, _cursor, statement, *_args):
            statements.append(statement)

        with Session(engine) as session:
            event.listen(engine, "after_cursor_execute", record_sql)
            try:
                projected_rows = list_market_data_summary_coverages(session)
            finally:
                event.remove(engine, "after_cursor_execute", record_sql)
            assert len(session.identity_map) == 0

        assert len(legacy_rows) == len(projected_rows) == 6
        assert len(statements) == 1
        assert "ORDER BY" not in statements[0].upper()
        assert "market_data_coverage_summaries.id" not in statements[0]

        overview = {"instrument_count": 99}
        provider_summaries = [
            {"provider_key": "yahoo", "series_count": 4, "adjustment_kinds": ["raw", "split"]}
        ]
        ingestion_jobs = [
            {"status": "running", "job_type": "sync", "requested_at": "2026-10-28 10:00:00"}
        ]
        market_universe_counts = [
            {"market_code": "US", "symbol_count": 2},
            {"market_code": "HK", "symbol_count": 1},
            {"market_code": "JP", "symbol_count": 1},
        ]
        macro_summary = {
            "series_count": 0,
            "point_count": 0,
            "fx_series_count": 0,
            "yield_series_count": 0,
            "status": "ok",
        }
        reference_time = datetime(2026, 10, 28, tzinfo=UTC)

        assert summarize_market_data_header(
            overview=overview,
            provider_summaries=provider_summaries,
            ingestion_jobs=ingestion_jobs,
            coverages=legacy_rows,
            macro_summary=macro_summary,
        ) == summarize_market_data_header(
            overview=overview,
            provider_summaries=provider_summaries,
            ingestion_jobs=ingestion_jobs,
            coverages=projected_rows,
            macro_summary=macro_summary,
        )
        assert summarize_market_data_management_overview(
            coverages=legacy_rows,
            market_universe_counts=market_universe_counts,
            macro_summary=macro_summary,
            now=reference_time,
        ) == summarize_market_data_management_overview(
            coverages=projected_rows,
            market_universe_counts=market_universe_counts,
            macro_summary=macro_summary,
            now=reference_time,
        )
    finally:
        MarketDataCoverageSummary.__table__.drop(engine)
        Instrument.__table__.drop(engine)
        engine.dispose()
