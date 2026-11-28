import strategy_studio.application.tasks.backtest_cache as tasks_backtest_cache
import strategy_studio.application.tasks.memory_samples as tasks_memory_samples
import strategy_studio.application.tasks.report_exports as tasks_report_exports

from datetime import datetime
import pickle
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd

from strategy_studio.domains.market_data.derivatives import calculate_derivative_payload_for_series
from strategy_studio.domains.market_data.runtime_config import MarketDataRuntimeConfig
from strategy_studio.domains.signals.calculation import calculate_signal_payload
from strategy_studio.persistence.repositories.market_data import load_backtest_price_frame_from_database


def test_cli_pipeline_with_and_without_precomputed_indicators_agrees():
    values = np.r_[np.linspace(100, 60, 150), np.linspace(60, 130, 150)]
    prices = pd.DataFrame({"Date": pd.bdate_range("2020-01-01", periods=300),
                           "Open": values * 2, "High": values * 2.1, "Low": values * 1.9,
                           "Close": values * 2, "AdjClose": values, "Volume": 1000})
    runtime = MarketDataRuntimeConfig(download_intervals=("1d",), period_by_interval=(("1d", ""),),
                                     indicator_keys=("ema",), signal_keys=("ema_cross_20_100",))
    direct = calculate_signal_payload("ema_cross_20_100", prices)
    result = calculate_derivative_payload_for_series(series=SimpleNamespace(id=1, interval="1d"),
                                                     runtime_config=runtime, market_data_frame=prices)
    computed = result["signal_payloads"][0]["payload"]
    assert computed["events"] == direct["events"]
    assert computed["segments"] == direct["segments"]


def test_single_and_pool_snapshot_preserve_adjusted_close():
    row = SimpleNamespace(bar_time=datetime(2026, 1, 2), open=100.0, high=110.0,
                          low=90.0, close=100.0, adj_close=50.0, volume=1000,
                          symbol="TEST", id=1, interval="1d", adjustment_kind="raw", provider_key="yahoo")
    series = SimpleNamespace(id=1, first_bar_time=row.bar_time, last_bar_time=row.bar_time,
                             provider=SimpleNamespace(provider_key="yahoo"), adjustment_kind="raw", currency="USD")
    session = MagicMock()
    session.execute.return_value.all.return_value = [row]
    with patch("strategy_studio.persistence.repositories.market_data.get_active_market_data_series_for_symbol", return_value=series):
        snapshot = load_backtest_price_frame_from_database(session, "TEST", "1d")
    assert snapshot.frame.iloc[0]["AdjClose"] == 50
    assert snapshot.frame.iloc[0]["Close"] == 100
    context = MagicMock()
    context.__enter__.return_value = session
    session.execute.return_value.all.side_effect = [[row], []]
    task = SimpleNamespace(interval="1d", signal_key="ema_cross_20_100", signal_parameters={}, symbol_pool="hstech")
    with patch.object(tasks_memory_samples, "managed_session", return_value=context):
        frames, _, missing = tasks_memory_samples._bulk_load_pool_data(task, [SimpleNamespace(symbol="TEST")])
    assert not missing
    assert frames["TEST"]["frame"].iloc[0]["AdjClose"] == 50
    bars = tasks_report_exports._price_frame_to_bars(snapshot.frame)
    assert bars[0]["close"] == 50 and bars[0]["high"] == 55


def test_cli_cache_invalidates_old_price_accounting(tmp_path):
    cache_path = tmp_path / "kline_and_events.pkl"
    cache_path.write_bytes(pickle.dumps({"snapshot": "old raw frame", "events": []}))
    with patch.object(tasks_backtest_cache, "_single_symbol_in_memory_cache_path", return_value=tmp_path):
        assert tasks_backtest_cache._try_load_single_symbol_cache(SimpleNamespace()) is None
        tasks_backtest_cache._write_single_symbol_cache(SimpleNamespace(), snapshot="adjusted input", events=[])
        assert tasks_backtest_cache._try_load_single_symbol_cache(SimpleNamespace())["snapshot"] == "adjusted input"
