from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import Session

from strategy_studio.domains.market_data.derivatives import build_incremental_derivative_plans
from strategy_studio.domains.market_data.runtime_config import MarketDataRuntimeConfig


@pytest.fixture
def planning_db():
    engine = create_engine("sqlite://")
    with engine.begin() as c:
        c.execute(text("CREATE TABLE market_data_bars (series_id INTEGER, bar_time DATETIME)"))
        c.execute(text("CREATE TABLE market_data_indicators (series_id INTEGER, bar_time DATETIME, ema20 FLOAT, ema100 FLOAT)"))
        c.execute(text("CREATE TABLE market_data_signal_segments (series_id INTEGER, signal_key TEXT, start_time DATETIME, end_time DATETIME)"))
        for sid in range(1, 31):
            rows = [{"sid": sid, "time": (datetime(2026, 1, 1) + timedelta(days=i)).strftime("%Y-%m-%d %H:%M:%S.%f"), "ema20": sid+i/10, "ema100": sid+i/100} for i in range(100)]
            c.execute(text("INSERT INTO market_data_bars VALUES (:sid,:time)"), rows)
            c.execute(text("INSERT INTO market_data_indicators VALUES (:sid,:time,:ema20,:ema100)"), rows)
        # 闭环跨越脏区间：必须从段起点回溯；无关信号不能影响回溯边界。
        c.execute(text("INSERT INTO market_data_signal_segments VALUES (1,'ema_cross_20_100','2026-02-01','2026-03-20'), (1,'other','2026-01-01',NULL)"))
    with patch("strategy_studio.domains.market_data.derivatives.list_processing_watermarks", return_value={
        str(sid): SimpleNamespace(summary_json={"runtime_config_hash": make_runtime().fingerprint()})
        for sid in range(1,31)
    }):
        yield engine
    engine.dispose()


def make_runtime():
    return MarketDataRuntimeConfig(
        download_intervals=("1d",), period_by_interval=(("1d", ""),),
        indicator_keys=("ema",), signal_keys=("ema_cross_20_100",), source_path="test.yaml",
    )


def make_series(sid, dirty=datetime(2026, 3, 1), kind="correction"):
    return SimpleNamespace(id=sid, content_dirty_from=dirty, content_change_kind=kind)


def test_batch_plans_keep_individual_rewind_and_seed_with_three_queries(planning_db):
    queries = []
    event.listen(planning_db, "before_cursor_execute", lambda *args: queries.append(args[2]))
    with Session(planning_db) as session:
        plans = build_incremental_derivative_plans(session, series=[make_series(i) for i in range(1,31)], runtime_config=make_runtime())
    assert len(queries) == 3
    assert len(plans) == 30
    for sid, plan in plans.items():
        rewind = datetime(2026,2,1) if sid == 1 else datetime(2026,3,1)
        assert plan["mode"] == "incremental"
        assert plan["affected_start"] == rewind
        assert plan["load_start"] == rewind-timedelta(days=2)
        seed_offset = (rewind-timedelta(days=3)-datetime(2026,1,1)).days
        assert plan["ema_seed_by_span"] == {20:sid+seed_offset/10,100:sid+seed_offset/100}


@pytest.mark.parametrize("case", ["bootstrap", "clean", "missing_context", "missing_seed", "null_seed", "force"])
def test_batch_falls_back_to_full_without_approximation(planning_db, case):
    series=make_series(2)
    if case == "bootstrap": series.content_change_kind="bootstrap"
    if case == "clean": series.content_dirty_from=None
    if case == "missing_context": series.content_dirty_from=datetime(2026,1,2)
    with Session(planning_db) as session:
        if case == "missing_seed": session.execute(text("DELETE FROM market_data_indicators WHERE series_id=2"))
        if case == "null_seed": session.execute(text("UPDATE market_data_indicators SET ema100=NULL WHERE series_id=2"))
        plan=build_incremental_derivative_plans(session,series=[series],runtime_config=make_runtime(),force_full=case=="force")[2]
    assert plan == {"mode":"full", "affected_start":None, "load_start":None, "ema_seed_by_span":{}}


@pytest.mark.parametrize("watermarks", [{}, {"2": SimpleNamespace(summary_json={"runtime_config_hash":"old-configuration"})}])
def test_dirty_data_with_changed_or_missing_configuration_requires_full_history(planning_db, watermarks):
    with Session(planning_db) as session, patch(
        "strategy_studio.domains.market_data.derivatives.list_processing_watermarks", return_value=watermarks,
    ):
        plan=build_incremental_derivative_plans(session,series=[make_series(2)],runtime_config=make_runtime())[2]
    assert plan["mode"] == "full"


@pytest.mark.parametrize("signal_key", ["ema_cross_20_100", "ema_cross_20_100_fast_rising_filtered"])
@pytest.mark.parametrize("correction", [False, True])
def test_daily_signals_seeded_suffix_matches_full_calculation(signal_key, correction):
    import numpy as np
    import pandas as pd
    from strategy_studio.domains.market_data.derivatives import calculate_derivative_payload_for_series

    close=100+np.sin(np.arange(600)/25)*20
    frame=pd.DataFrame({"Date":pd.date_range("2024-01-01",periods=600),"Open":close,"High":close+1,"Low":close-1,"Close":close,"AdjClose":close,"Volume":1000})
    runtime=make_runtime().with_signal_keys((signal_key,))
    series=SimpleNamespace(id=1,interval="1d")
    original=calculate_derivative_payload_for_series(series=series,runtime_config=runtime,market_data_frame=frame)
    seeds={int(item["parameters"]["span"]):float(item["values"].iloc[149]["ema"]) for item in original["indicator_payloads"]}
    if correction:
        frame.loc[300:310,"AdjClose"] *= 1.1
    full=calculate_derivative_payload_for_series(series=series,runtime_config=runtime,market_data_frame=frame)
    suffix=calculate_derivative_payload_for_series(series=series,runtime_config=runtime,market_data_frame=frame.iloc[150:].copy(),ema_seed_by_span=seeds)
    for actual,expected in zip(suffix["indicator_payloads"],full["indicator_payloads"]):
        pd.testing.assert_frame_equal(actual["values"],expected["values"].iloc[150:],check_exact=False,rtol=1e-12,atol=1e-12)
    cutoff=frame.Date.iloc[170].isoformat(sep=" ")
    for kind,time_field in [("events","bar_time"),("segments","start_time")]:
        actual=[row for row in suffix["signal_payloads"][0]["payload"][kind] if row[time_field]>=cutoff]
        expected=[row for row in full["signal_payloads"][0]["payload"][kind] if row[time_field]>=cutoff]
        assert len(actual)>0
        assert actual==expected
