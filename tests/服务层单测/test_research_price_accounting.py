from datetime import datetime
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from strategy_studio.core.research_prices import adjusted_ohlcv_frame
from strategy_studio.core.settings import ExecutionConfig
from strategy_studio.domains.indicators.calculator import calculate_indicator_frame
from strategy_studio.domains.signals.backtest import run_signal_event_backtest
from strategy_studio.domains.signals.benchmarks import run_buy_hold_benchmark, run_dca_benchmark
from strategy_studio.domains.signals.equity_queries import _fetch_equity_curve_price_history
from strategy_studio.domains.signals.equity_calculation import _build_signal_equity_curve
from strategy_studio.domains.signals.segment_statistics import _build_long_trade_amount_summaries_without_annualization, _filter_items_by_capital_limit
from strategy_studio.domains.signals.calculation import calculate_signal_payload, normalize_signal_parameters
from strategy_studio.persistence.repositories.signal_read_models import _build_daily_pnl_rows


def frame(close, adjusted=None, opens=None):
    values = np.array(close, dtype=float)
    return pd.DataFrame({
        "Date": pd.bdate_range("2026-01-01", periods=len(values)),
        "Open": values if opens is None else opens, "High": values * 1.1,
        "Low": values * 0.9, "Close": values,
        "AdjClose": values if adjusted is None else adjusted, "Volume": 1000,
    })


def event(prices, index, kind):
    # Stored event prices must never override next-open execution.
    return SimpleNamespace(bar_time=prices.Date.iloc[index].to_pydatetime(), event_type=kind, label=kind, price=9999.0)


def run(prices, events, execution=None):
    return run_signal_event_backtest(
        session=None, price_frame=prices, series_id=None, symbol="TEST", interval="1d",
        signal_key="ema_cross_20_100", signal_parameters=None,
        entry_event_types=["golden_cross"], exit_event_types=["death_cross"],
        execution_config=execution or ExecutionConfig(), preloaded_events=events,
    )


def segment(identifier=1, start="2026-01-01 00:00:00", end="2026-01-05 00:00:00", price=100.0, final=110.0):
    return dict(segment_id=identifier, series_id=identifier, signal=1, signal_status=0,
                start_time=start, end_time=end, start_price=price, end_price=final,
                currency="CNY", direction="buy", direction_return=final / price - 1,
                symbol=str(identifier), name="研究样本")


def test_adjustment_is_idempotent_and_preserves_raw_input():
    prices = frame([100, 50], [50, 50])
    original = prices.copy(deep=True)
    adjusted = adjusted_ohlcv_frame(prices)
    assert adjusted.Close.tolist() == [50, 50]
    assert adjusted.High.tolist() == pytest.approx([55, 55])
    pd.testing.assert_frame_equal(adjusted_ohlcv_frame(adjusted), adjusted)
    pd.testing.assert_frame_equal(prices, original)


def test_invalid_adjusted_price_does_not_silently_mix_raw_price():
    prices = frame([100, 50], [50, float("nan")])
    with pytest.raises(ValueError, match="AdjClose"):
        adjusted_ohlcv_frame(prices)
    with pytest.raises(ValueError, match="AdjClose"):
        calculate_indicator_frame(prices, "ema", {"span": 20})


def test_merla_no_longer_accepts_a_separate_price_basis():
    with pytest.raises(ValueError, match="price_field"):
        normalize_signal_parameters("merla_trend_sma_6_13", {"price_field": "Close"})


def test_database_curve_reads_adjusted_prices_across_ex_dividend_day():
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import Session

    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE market_data_bars (series_id INTEGER, bar_time DATETIME, close FLOAT, adj_close FLOAT)"))
        connection.execute(text("INSERT INTO market_data_bars VALUES (1, '2026-01-01 00:00:00.000000', 100, 95), (1, '2026-01-02 00:00:00.000000', 95, 95)"))
    item = segment(end="2026-01-02 00:00:00", price=95, final=95)
    with Session(engine) as session:
        prices, timeline = _fetch_equity_curve_price_history(session, [item])
    assert [price for _, price in prices[1]] == [95, 95]
    points, _ = _build_signal_equity_curve([item], prices, daily_timeline=timeline)
    assert all(point["equity_amounts"].get("CNY", 0) == 0 for point in points)
    engine.dispose()


def test_ema_fallback_matches_precomputed_adjusted_ema_across_dividend():
    adjusted = np.r_[np.linspace(100, 60, 140), np.linspace(60, 130, 140), np.linspace(130, 70, 120)]
    raw = adjusted.copy()
    raw[:200] *= 1.3
    prices = frame(raw, adjusted)
    enriched = prices.copy()
    for span in (20, 100):
        enriched[f"ema{span}"] = calculate_indicator_frame(prices, "ema", {"span": span})["ema"].to_numpy()
    direct = calculate_signal_payload("ema_cross_20_100", prices)
    precomputed = calculate_signal_payload("ema_cross_20_100", enriched)
    assert direct["events"] == precomputed["events"]
    assert direct["segments"] == precomputed["segments"]
    assert direct["events"]


def test_fixed_principal_is_invariant_to_price_scale_and_reuses_cash():
    items = [segment(), segment(2, "2026-01-05 00:00:00", "2026-01-08 00:00:00", 20, 18)]
    assets, capital = _build_long_trade_amount_summaries_without_annualization(items)
    assert assets["CNY"]["invested_amount"] == 20000
    assert assets["CNY"]["delta_amount"] == 0
    assert capital["CNY"]["minimum_capital"] == 10000
    scaled = [{**item, "start_price": item["start_price"] / 5, "end_price": item["end_price"] / 5} for item in items]
    assert _build_long_trade_amount_summaries_without_annualization(scaled) == (assets, capital)
    included, excluded, _ = _filter_items_by_capital_limit(items, {"CNY": 10000})
    assert len(included) == 2 and excluded == 0


def test_zero_day_segment_needs_principal_before_returning_cash():
    item = segment(end="2026-01-01 00:00:00", final=100)
    _, capital = _build_long_trade_amount_summaries_without_annualization([item])
    assert capital["CNY"]["minimum_capital"] == 10000


def test_migration_invalidates_derived_rows_but_keeps_market_data():
    import importlib.util
    from pathlib import Path
    from unittest.mock import patch
    from sqlalchemy import create_engine, text

    path = Path(__file__).resolve().parents[2] / "alembic/versions/20261023_0001_research_price_basis.py"
    spec = importlib.util.spec_from_file_location("research_price_migration", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        for table in ("market_data_signal_points", "market_data_signal_events", "market_data_signal_segments", "market_data_bars"):
            connection.execute(text(f"CREATE TABLE {table} (id INTEGER)"))
            connection.execute(text(f"INSERT INTO {table} VALUES (1)"))
        connection.execute(text("CREATE TABLE signal_read_model_versions (status TEXT)"))
        connection.execute(text("INSERT INTO signal_read_model_versions VALUES ('ready')"))
        connection.execute(text("CREATE TABLE data_processing_watermarks (process_key TEXT)"))
        connection.execute(text("INSERT INTO data_processing_watermarks VALUES ('market_data_derivatives_fingerprint'), ('market_data_download')"))
        connection.execute(text("CREATE TABLE market_data_series (interval TEXT, first_bar_time TEXT, content_dirty_from TEXT, content_change_kind TEXT)"))
        connection.execute(text("INSERT INTO market_data_series VALUES ('1d', '2020-01-01', NULL, 'clean')"))
        with patch.object(migration, "op", SimpleNamespace(execute=lambda sql: connection.execute(text(sql)))):
            migration.upgrade()
        assert connection.scalar(text("SELECT COUNT(*) FROM market_data_signal_segments")) == 0
        assert connection.scalar(text("SELECT COUNT(*) FROM market_data_bars")) == 1
        assert connection.scalar(text("SELECT status FROM signal_read_model_versions")) == "stale"
        assert connection.scalar(text("SELECT process_key FROM data_processing_watermarks")) == "market_data_download"
        assert connection.scalar(text("SELECT content_dirty_from FROM market_data_series")) == "2020-01-01"
    engine.dispose()


def test_overlapping_positions_use_combined_capital_and_curve_matches_summary():
    items = [segment(), segment(2, final=120)]
    assets, capital = _build_long_trade_amount_summaries_without_annualization(items)
    points, _ = _build_signal_equity_curve(items)
    assert capital["CNY"]["minimum_capital"] == 20000
    assert assets["CNY"]["delta_amount"] == 3000
    assert points[-1]["equity_amounts"] == {"CNY": 3000}
    assert points[-1]["equity_returns"] == {"CNY": 15}
    assert capital["CNY"]["return_pct"] == 0.15


def test_daily_read_model_and_live_curve_share_adjusted_fixed_principal():
    item = segment(price=50, final=55)
    dates = [datetime(2026, 1, day) for day in (1, 2, 5)]
    values = [50, 52, 55]
    record = SimpleNamespace(id=1, signal=1, signal_status=0, start_price=50, end_price=55,
                             start_time=dates[0], end_time=dates[-1])
    rows = _build_daily_pnl_rows(segment=record, bar_dates=[d.date() for d in dates],
                               bar_times=dates, bar_closes=values, currency="CNY",
                               data_version=1, last_bar_time=dates[-1])
    points, _ = _build_signal_equity_curve([item], {1: list(zip(dates, values))})
    assert np.cumsum([r["pnl_delta"] for r in rows]).tolist() == pytest.approx([0, 400, 1000])
    assert [p["equity_amounts"].get("CNY", 0) for p in points] == [0, 400, 1000]


def test_signals_execute_next_available_session_open_and_never_event_price():
    prices = frame([100, 110, 120, 125], opens=[100, 108, 115, 123])
    result = run(prices, [event(prices, 0, "golden_cross"), event(prices, 2, "death_cross")])
    trade = result["trades"].iloc[0]
    assert trade.EntryTime == prices.Date.iloc[1]
    assert trade.ExitTime == prices.Date.iloc[3]
    assert trade.EntryPrice == 108 and trade.ExitPrice == 123
    assert result["equity_curve"].Equity.iloc[0] == 200000
    assert result["summary"]["ExecutionTiming"] == "next_bar_open"


def test_final_bar_signal_has_no_executable_fill():
    prices = frame([100, 120])
    result = run(prices, [event(prices, 1, "golden_cross")])
    assert result["trades"].empty
    assert result["summary"]["FinalEquity"] == 200000


def test_stop_uses_prior_close_then_next_open_gap():
    prices = frame([100, 100, 85, 80], opens=[100, 100, 100, 75])
    result = run(prices, [event(prices, 0, "golden_cross")], ExecutionConfig(stop_loss_pct=0.1))
    trade = result["trades"].iloc[0]
    assert trade.Tag == "signal_stop_loss"
    assert trade.ExitTime == prices.Date.iloc[3]
    assert trade.ExitPrice == 75


def test_dividend_adjustment_does_not_create_fictitious_gain_or_loss():
    prices = frame([100, 100, 90, 90], [90, 90, 90, 90])
    result = run(prices, [event(prices, 0, "golden_cross"), event(prices, 2, "death_cross")])
    assert result["summary"]["FinalEquity"] == 200000
    assert result["trades"].iloc[0].PnL == 0


@pytest.mark.parametrize("runner", [run_buy_hold_benchmark, run_dca_benchmark])
def test_benchmark_costs_match_trade_pnl_and_final_equity(runner):
    prices = frame([100] * 12, [50] * 12)
    result = runner(prices, execution_config=ExecutionConfig(commission_bps=10, slippage_bps=5))
    summary = result["summary"]
    assert summary["FinalEquity"] < 200000
    assert summary["FinalEquity"] - 200000 == pytest.approx(result["trades"].PnL.sum())
    assert result["trades"].Commission.sum() == pytest.approx(summary["TransactionCost"])


def test_signal_costs_and_partial_position_metrics_exclude_idle_cash():
    prices = frame([100] * 4)
    result = run(prices, [event(prices, 0, "golden_cross"), event(prices, 2, "death_cross")],
                 ExecutionConfig(commission_bps=10, slippage_bps=5, max_position_ratio=0.5))
    trade = result["trades"].iloc[0]
    summary = result["summary"]
    assert trade.PnL == pytest.approx(summary["FinalEquity"] - 200000)
    assert trade.Commission == pytest.approx(summary["TransactionCost"])
    assert trade.SlippageCost == pytest.approx(summary["SlippageCost"])
    assert -1 < trade.PeakReturnPctInPosition < 0
