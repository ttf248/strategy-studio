"""回退后保留的性能优化必须与原有计算结果一致。"""

import numpy as np
import pandas as pd
import pytest

from strategy_studio.core.strategy.features import memoized_features, reset_feature_cache
from strategy_studio.domains.indicators.rolling import weighted_mean
from strategy_studio.domains.strategies import trend


@pytest.mark.parametrize("window", [1, 2, 13, 60, 301])
def test_linear_wma_preserves_window_and_missing_values(window):
    values = np.random.default_rng(7).uniform(30, 200, 300)
    values[[14, 15, 93, 201]] = np.nan
    weights = np.arange(1, window + 1)
    expected = pd.Series(values).rolling(window).apply(
        lambda x: np.dot(x, weights) / weights.sum(), raw=True)
    np.testing.assert_allclose(weighted_mean(values, window), expected, atol=1e-9, equal_nan=True)


def test_feature_cache_is_scoped_to_source_parameters_and_task():
    calls = []

    @memoized_features("window")
    def prepare(data, params):
        calls.append(params)
        return data.assign(mean=data.Close.rolling(params["window"]).mean())

    frame = pd.DataFrame({"Close": np.arange(20) + 100.})
    reset_feature_cache(True)
    try:
        first = prepare(frame, {"window": 3, "stop": 1})
        assert prepare(frame, {"window": 3, "stop": 2}) is first
        prepare(frame, {"window": 4})
        prepare(frame.copy(), {"window": 3})
        assert len(calls) == 3
    finally:
        reset_feature_cache(False)
    prepare(frame, {"window": 3})
    assert len(calls) == 4


def test_cached_optimizer_preserves_ranking_trades_and_equity(monkeypatch):
    close = 100 + 20 * np.sin(np.arange(120) / 7)
    frame = pd.DataFrame({"Open": close, "High": close + 1, "Low": close - 1,
        "Close": close, "Volume": 1000}, index=pd.date_range("2020-01-01", periods=120))
    parameters = {"short_window": [2, 3], "long_window": [8], "signal_buffer_pct": [0., 0.01]}
    common = dict(scenario_name="test", symbol="SPY", market="US", lot_size=1,
        lot_size_source="test", jobs=1)
    actual, actual_best = trend.optimize_ma_cross_parameters(frame, parameters, **common)
    monkeypatch.setattr(trend, "reset_feature_cache", lambda enabled: reset_feature_cache(False))
    expected, expected_best = trend.optimize_ma_cross_parameters(frame, parameters, **common)
    pd.testing.assert_frame_equal(actual, expected)
    for field in ["history", "events", "trades", "equity_curve"]:
        pd.testing.assert_frame_equal(actual_best[field], expected_best[field])
    assert actual_best["summary"] == expected_best["summary"]
