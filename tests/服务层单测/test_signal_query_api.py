from __future__ import annotations

from datetime import date
from unittest.mock import patch
from unittest.mock import MagicMock

from strategy_studio.domains.signals.query_api import (
    StaleSignalDataVersion,
    fetch_signal_segment_equity,
    fetch_signal_segment_search,
    normalize_signal_segment_query,
)
import pytest
from strategy_studio.domains.signals.read_model_queries import _build_equity_curve_from_daily_pnl


def test_query_key_ignores_paging_and_normalizes_order() -> None:
    left, left_key = normalize_signal_segment_query({
        "signal_keys": ["ema_cross_20_100"],
        "page": 1,
        "page_size": 16,
    })
    right, right_key = normalize_signal_segment_query({
        "signal_key": "ema_cross_20_100",
        "page": 9,
        "page_size": 100,
    })
    assert left["signal_keys"] == right["signal_keys"]
    assert left_key == right_key


def test_search_combines_list_and_summary() -> None:
    with (
        patch("strategy_studio.domains.signals.query_api.fetch_recent_signal_segments", return_value={
            "items": [{"segment_id": 1}], "count": 1, "total": 1,
            "summary": {"segment_count": 1}, "top_symbols": [],
        }),
        patch("strategy_studio.domains.signals.query_api.latest_signal_data_version", return_value=7),
    ):
        result = fetch_signal_segment_search({"signal_keys": ["ema_cross_20_100"]})

    assert result["items"] == [{"segment_id": 1}]
    assert result["summary"]["segment_count"] == 1
    assert result["data_version"] == 7
    assert len(result["query_key"]) == 64


def test_daily_pnl_read_model_builds_exact_cumulative_points() -> None:
    session_context = MagicMock()
    with (
        patch("strategy_studio.domains.signals.read_model_queries.open_session", return_value=session_context),
        patch("strategy_studio.domains.signals.read_model_queries.aggregate_daily_pnl_for_segments", return_value=[
            {
                "trade_date": date(2026, 1, 2), "currency": "CNY",
                "pnl_delta": 100.0, "return_delta": 0.01,
                "entry_count": 1, "exit_count": 0, "buy_count": 1, "sell_count": 0,
            },
            {
                "trade_date": date(2026, 1, 3), "currency": "CNY",
                "pnl_delta": -20.0, "return_delta": -0.002,
                "entry_count": 0, "exit_count": 1, "buy_count": 0, "sell_count": 1,
            },
        ]),
    ):
        points = _build_equity_curve_from_daily_pnl([{"segment_id": 9, "signal": 1, "start_time": "2026-01-02", "end_time": "2026-01-03", "start_price": 100.0, "end_price": 100.8, "currency": "CNY"}])

    assert points is not None
    assert points[-1]["equity_returns"]["CNY"] == 0.8
    assert points[-1]["equity_amounts"] == {"CNY": 80.0}
    assert points[-1]["exits_count"] == 1


def test_equity_rejects_stale_data_version() -> None:
    with patch("strategy_studio.domains.signals.query_api.latest_signal_data_version", return_value=8):
        with pytest.raises(StaleSignalDataVersion):
            fetch_signal_segment_equity({"data_version": 7})


def test_selected_benchmark_has_separate_query_key_without_mutating_dataset() -> None:
    _, first_key = normalize_signal_segment_query({"benchmark_symbol": "510300.SS"})
    normalized, second_key = normalize_signal_segment_query({"benchmark_symbol": " 1810.hk "})
    assert first_key != second_key
    assert normalized["benchmark_symbol"] == "1810.HK"
    original = {"items": [{"segment_id": 1, "benchmark_return": .1}], "summary": {"segment_count": 1}}

    def attach(session, items, *, benchmark_symbol):
        assert benchmark_symbol == "1810.HK"
        items[0].update(benchmark_return=-.2, excess_return_pp=30)

    with (
        patch("strategy_studio.domains.signals.query_api.fetch_recent_signal_segments", return_value=original),
        patch("strategy_studio.domains.signals.query_api.latest_signal_data_version", return_value=7),
        patch("strategy_studio.domains.signals.query_api.open_session"),
        patch("strategy_studio.domains.signals.query_api._attach_recent_segment_benchmark_returns", side_effect=attach),
    ):
        custom = fetch_signal_segment_search({"benchmark_symbol": "1810.HK"})
        default = fetch_signal_segment_search({"benchmark_symbol": "510300.SS"})
    assert custom["items"][0]["benchmark_return"] == -.2
    assert default["items"][0]["benchmark_return"] == .1
    assert original["items"] == [{"segment_id": 1, "benchmark_return": .1}]
