from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from math import sin
from itertools import count
from threading import Event, Thread
from unittest.mock import patch

import pytest

from strategy_studio.domains.dca.rolling import (
    add_months, eligible_starts, maturity_dates, iterate_rolling, estimate_rolling, strategy_thresholds,
    MODEL_VERSION, MIN_MONTHS, VOLATILITY_FIELDS,
)
from strategy_studio.domains.dca.engine import DcaOpeningInput, DcaSettings, DCA_STRATEGIES, compare_dca, DcaCheckpointEvaluator
from strategy_studio.domains.symbols.buy_order_rules import BuyOrderRule
from strategy_studio.application.use_cases import dca_rolling as service

RULE = BuyOrderRule("US", 1, 1, None, "test", "")


def fixture(size=85, slope=.4, base=100):
    # 每周一一条用于小规模日历边界测试；引擎只使用实际入库交易日。
    days = [date(2018, 1, 1) + timedelta(days=7 * index) for index in range(size)]
    warm = [(days[0] - timedelta(days=300 - index), 100 + index * .01) for index in range(300)]
    prices = {"target": [(day, base + index * slope) for index, day in enumerate(days)],
        "reference": [*warm, *((day, 103 + index * .01) for index, day in enumerate(days))],
        "corporate_actions": [], "volumes": {day: 100000 for day in days}, "currency": "USD", "asset_type": "equity"}
    settings = DcaSettings(days[0], days[-1], investment_mode="quantity", base_quantity=500, frequency="monthly")
    return prices, settings


def result(prices, settings):
    return list(iterate_rolling(prices, settings, RULE))[-1]["data"]


def test_month_end_leap_year_and_holiday_maturity_never_look_back():
    assert add_months(date(2020, 2, 29), 13) == date(2021, 3, 29)
    assert add_months(date(2020, 1, 31), 3) == date(2020, 4, 30)
    assert add_months(date(2020, 1, 31), 13) == date(2021, 2, 28)
    dates = [date(2020, 1, 31), date(2020, 4, 29), date(2020, 5, 4)]
    assert maturity_dates(dates, dates[0]) == [(3, date(2020, 5, 4))]
    assert eligible_starts(dates) == [dates[0]]
    assert eligible_starts(dates[:2]) == []
    dates_13m = [date(2020, 1, 31), date(2021, 2, 26), date(2021, 3, 1)]
    assert dict(maturity_dates(dates_13m, dates_13m[0]))[13] == date(2021, 3, 1)


def test_checkpoints_match_independent_existing_backtest_with_fees_and_actions():
    prices, settings = fixture()
    settings = replace(settings, minimum_fee=1, fee_rate_bps=8, slippage_bps=5)
    dates = [day for day, _ in prices["target"]]
    prices["corporate_actions"] = [(dates[20], "dividend", .5), (dates[30], "split", 2)]
    checkpoints = frozenset((dates[40], dates[60]))
    full = DcaCheckpointEvaluator(prices["target"], prices["reference"], settings,
        corporate_actions=prices["corporate_actions"], trading_volumes=prices["volumes"], order_rule=RULE).calculate(settings.start_date, checkpoints)
    for end in checkpoints:
        independent = compare_dca(prices["target"], prices["reference"], replace(settings, end_date=end),
            corporate_actions=prices["corporate_actions"], trading_volumes=prices["volumes"], order_rule=RULE)
        for row in independent["strategies"]:
            curve = next(item["points"] for item in full["curves"] if item["strategy"] == row["strategy"])
            assert {point["date"] for point in curve} == {day.isoformat() for day in checkpoints}
            point = next(point for point in curve if point["date"] == end.isoformat())
            for field in ("profit", "return_pct", "invested_amount", "buy_count"):
                assert point[field] == pytest.approx(row[field])
            assert point["performance_summary"] == row["performance_summary"]


@pytest.mark.parametrize("execution", ["close", "bounded_close"])
@pytest.mark.parametrize("base", [None, 500])
@pytest.mark.parametrize("market", ["US", "CN"])
@pytest.mark.parametrize("mode", ["amount", "ideal_amount", "quantity"])
def test_shared_event_evaluator_matches_daily_accounts_across_starts(market, execution, base, mode):
    # 有意设置休市缺口、同日拆股和分红、非交易日公司行动、部分成交与缺失成交量。
    days = [date(2019, 1, 2) + timedelta(days=i) for i in range(330)
            if (date(2019, 1, 2) + timedelta(days=i)).weekday() < 5 and i % 17 not in (0, 1)]
    target = [(day, round(60 + sin(i * .31) * 16 + i * .02, 4)) for i, day in enumerate(days)]
    reference = [(days[0] + timedelta(days=i), 100 + sin(i * .07) * 20) for i in range(-600, 330)]
    actions = [(days[40] - timedelta(days=1), "dividend", .38), (days[40] - timedelta(days=1), "split", 2),
               (days[83], "split", .5), (days[83], "dividend", .27)]
    volumes = {day: (0 if i % 13 == 0 else 350 + i * 7) for i, day in enumerate(days) if i % 19}
    rule = RULE if market == "US" else BuyOrderRule("CN", 100, 100, 1000, "test", "")
    settings = DcaSettings(days[0], days[-1], investment_mode=mode, base_quantity=base, base_amount=base,
        frequency="monthly" if market == "CN" else "weekly", month_day=31, weekdays=(1, 3, 5),
        execution_mode=execution, minimum_fee=1.3, fee_rate_bps=7.5, slippage_bps=12, volume_participation_pct=33)
    evaluator = DcaCheckpointEvaluator(target, reference, settings, order_rule=rule,
        corporate_actions=actions, trading_volumes=volumes)
    for start in (days[0], days[1], days[39], days[65]):
        checkpoints = frozenset((start, days[80], days[120], days[-1]))
        full = evaluator.calculate(start, checkpoints)
        for end in checkpoints:
            expected = compare_dca(target, reference, replace(settings, start_date=start, end_date=end),
                order_rule=rule, corporate_actions=actions, trading_volumes=volumes)
            for row in expected["strategies"]:
                curve = next(item["points"] for item in full["curves"] if item["strategy"] == row["strategy"])
                point = next(point for point in curve if point["date"] == end.isoformat())
                for field in ("profit", "return_pct", "invested_amount", "buy_count"):
                    assert point[field] == row[field], (market, execution, base, start, end, row["strategy"], field)


@pytest.mark.parametrize("frequency", ["weekly", "monthly"])
def test_cached_schedules_do_not_carry_pre_start_holiday_plans(frequency):
    days = [date(2020, 1, 30), date(2020, 2, 3), date(2020, 2, 6), date(2020, 2, 10), date(2020, 3, 2)]
    settings = DcaSettings(days[0], days[-1], frequency=frequency, month_day=31, weekdays=(3, 5))
    evaluator = DcaCheckpointEvaluator([(day, 10) for day in days], [], settings, order_rule=RULE)
    from strategy_studio.domains.dca.engine import build_schedule
    for start in (days[0], date(2020, 1, 31), days[1], days[2], days[3]):
        visible = [day for day in days if day >= start]
        config = replace(settings, start_date=start)
        assert evaluator.schedule(visible, config) == build_schedule(visible, config)


@pytest.mark.parametrize("slope,kind", [(1, "win_count"), (0, "flat_count"), (-.4, "loss_count")])
def test_every_mature_start_is_counted_once_and_flat_is_not_profitable(slope, kind):
    prices, settings = fixture(slope=slope)
    events = list(iterate_rolling(prices, settings, RULE))
    data = events[-1]["data"]
    dates = [day for day, _ in prices["target"]]
    assert events[0]["completed"] == 0
    assert events[-2]["completed"] == len(eligible_starts(dates))
    assert data["future_profit_guaranteed"] is False
    assert data["min_months"] == MIN_MONTHS == 3
    assert data["model_version"] == MODEL_VERSION
    for period in data["duration_rows"]:
        expected = sum(add_months(day, period["months"]) <= dates[-1] for day in dates)
        for row in period["strategies"]:
            assert row["eligible_count"] == row["sample_count"] == expected
            assert row[kind] == expected
            assert row["win_count"] + row["flat_count"] + row["loss_count"] == expected
            assert row["win_rate_pct"] == (100 if slope > 0 else 0)
    assert all(row["first_all_win_months"] == (3 if slope > 0 else None) for row in data["strategies"])


def test_missing_warmup_and_no_fills_are_explicit_not_successful_samples():
    prices, settings = fixture()
    prices["reference"] = []
    data = result(prices, settings)
    for period in data["duration_rows"]:
        alipay = next(row for row in period["strategies"] if row["strategy"] == "alipay")
        assert alipay["sample_count"] == 0
        assert alipay["unavailable_count"] == alipay["eligible_count"]
        assert alipay["unavailable_reasons"]
        assert alipay["win_rate_pct"] is None
        assert not alipay["threshold_eligible"]
    prices, settings = fixture(base=10000)
    prices["volumes"] = dict.fromkeys(prices["volumes"], 0)
    data = result(prices, replace(settings, investment_mode="quantity", base_quantity=1))
    assert all(row["sample_count"] == 0 for period in data["duration_rows"] for row in period["strategies"])
    assert all(value is None for period in data["duration_rows"] for row in period["strategies"]
               for group in row["extrema"].values() for value in group.values())


def test_worst_window_replays_exactly_in_existing_engine():
    prices, settings = fixture(slope=-.4)
    data = result(prices, settings)
    for row in data["duration_rows"][0]["strategies"]:
        worst = row["extrema"]["terminal"]["lowest_return"]["window"]
        independent = compare_dca(prices["target"], prices["reference"], replace(settings,
            start_date=date.fromisoformat(worst["start_date"]), end_date=date.fromisoformat(worst["end_date"])), order_rule=RULE)
        single = next(item for item in independent["strategies"] if item["strategy"] == row["strategy"])
        assert worst["return_pct"] == pytest.approx(single["return_pct"], abs=.0001)
        assert worst["profit"] == pytest.approx(single["profit"], abs=.0051)


def test_three_year_terminal_and_path_extrema_match_every_independent_window():
    prices, settings = fixture(size=166)
    prices["target"] = [(day, 100 + sin(i * .16) * 35 + i * .04) for i, (day, _) in enumerate(prices["target"])]
    settings = replace(settings, minimum_fee=1, fee_rate_bps=8, slippage_bps=5)
    dates = [day for day, _ in prices["target"]]
    prices["corporate_actions"] = [(dates[45], "dividend", .5), (dates[80], "split", 2)]
    data = result(prices, settings)
    period = next(item for item in data["duration_rows"] if item["months"] == 36)
    independent = {key: [] for key in DCA_STRATEGIES}
    for start in eligible_starts(dates):
        end = dict(maturity_dates(dates, start)).get(36)
        if end is None:
            continue
        output = compare_dca(prices["target"], prices["reference"], replace(settings, start_date=start, end_date=end),
            order_rule=RULE, corporate_actions=prices["corporate_actions"], trading_volumes=prices["volumes"])
        for row in output["strategies"]:
            if row["buy_count"] and row["invested_amount"]:
                independent[row["strategy"]].append((start.isoformat(), end.isoformat(), row))
    fields = {"highest_return": ("return_pct", max), "lowest_return": ("return_pct", min),
              "highest_profit": ("profit", max), "lowest_profit": ("profit", min)}
    for row in period["strategies"]:
        windows = independent[row["strategy"]]
        assert row["sample_count"] == len(windows)
        for group in ("terminal", "path"):
            for name, (field, choose) in fields.items():
                def metric(item):
                    return item[2][field] if group == "terminal" else item[2]["performance_summary"][name][field]
                expected = choose(windows, key=metric)
                actual = row["extrema"][group][name]
                assert actual["value"] == pytest.approx(metric(expected))
                assert (actual["window"]["start_date"], actual["window"]["end_date"]) == expected[:2]
                assert actual["window"]["return_pct"] == expected[2]["return_pct"]
                assert actual["window"]["profit"] == pytest.approx(expected[2]["profit"], abs=.0051)
                if group == "path":
                    assert actual["point"] == expected[2]["performance_summary"][name]
                assert actual["window"]["start_date"] <= actual["point"]["date"] <= actual["window"]["end_date"]
        worst = max(windows, key=lambda item: item[2]["max_drawdown_pct"])
        assert row["extrema"]["path"]["max_drawdown"]["drawdown"] == worst[2]["performance_summary"]["max_drawdown"]
        retreat = max(windows, key=lambda item: item[2]["performance_summary"]["highest_return"]["return_pct"] - item[2]["return_pct"])
        assert row["extrema"]["path"]["largest_return_retreat"]["value"] == pytest.approx(
            retreat[2]["performance_summary"]["highest_return"]["return_pct"] - retreat[2]["return_pct"])


def test_extreme_ties_are_order_independent_and_compare_unrounded_values():
    from strategy_studio.domains.dca.rolling import _keep_extreme
    early = dict(value=1.00003, window=dict(start_date="2020-01-01", end_date="2023-01-01"), point=dict(date="2021-01-01"))
    late = dict(value=1.00003, window=dict(start_date="2020-01-02", end_date="2023-01-02"), point=dict(date="2021-01-02"))
    higher = {**late, "value": 1.00004}
    for candidates in ((higher, late, early), (early, late, higher)):
        target = {"lowest_return": None}
        for candidate in candidates:
            _keep_extreme(target, "lowest_return", candidate, highest=False)
        assert target["lowest_return"] == early


def test_flat_windows_have_real_zero_extrema_and_no_drawdown():
    prices, settings = fixture(slope=0)
    data = result(prices, replace(settings, investment_mode="ideal_amount", base_amount=100))
    row = data["duration_rows"][0]["strategies"][0]
    assert row["extrema"]["path"]["max_drawdown"] is None
    assert row["extrema"]["path"]["largest_return_retreat"]["value"] == 0
    for group in ("terminal", "path"):
        for name in ("highest_return", "lowest_return", "highest_profit", "lowest_profit"):
            entry = row["extrema"][group][name]
            assert entry["value"] == 0
            assert entry["window"]["start_date"] == row["first_start"]


def test_threshold_requires_complete_coverage_and_does_not_assume_monotonic_returns():
    def period(months, wins, eligible=True):
        return {"months": months, "strategies": [{"months": months, "strategy": key, "threshold_eligible": eligible,
            "sample_count": 100, "eligible_count": 100, "win_rate_pct": wins} for key in DCA_STRATEGIES]}
    rows = [period(13, 100), period(14, 80), period(15, 100), period(16, 100, False)]
    for row in strategy_thresholds(rows):
        assert row["first_all_win_months"] == 13
        assert row["sustained_all_win_months"] == 15
    rows[-1]["strategies"][0]["eligible_count"] = 101
    assert strategy_thresholds(rows)[0]["sustained_all_win_months"] is None
    assert all(row["first_all_win_months"] is None for row in strategy_thresholds([period(13, 100, False)]))


def test_bounded_real_pilot_and_automatic_gate():
    prices, settings = fixture()
    with patch("strategy_studio.domains.dca.rolling.perf_counter", side_effect=count(0, .001)):
        assert estimate_rolling(prices, settings, RULE)["auto_allowed"] is True
    with patch("strategy_studio.domains.dca.rolling.perf_counter", side_effect=count(0, 1)):
        assert estimate_rolling(prices, settings, RULE)["auto_allowed"] is False
    short, short_settings = fixture(size=10)
    assert estimate_rolling(short, short_settings, RULE)["status"] == "insufficient"
    prices["target"][0] = (prices["target"][0][0], None)
    with pytest.raises(ValueError, match="无效收盘价"):
        estimate_rolling(prices, settings, RULE)


@pytest.fixture
def prepared(tmp_path):
    prices, settings = fixture()
    metadata = {"fingerprint": "a" * 64, "symbol": "SPY", "model_version": MODEL_VERSION, "start_step": "daily"}
    plan = {"status": "ready", "auto_allowed": False, "reason": None}
    service._CACHE.clear()
    service._PLANS.clear()
    with patch.object(service, "_DISK_CACHE_DIR", tmp_path), \
         patch.object(service, "_prepare", return_value=(metadata, plan, prices, settings, RULE, None)):
        yield metadata, plan, prices, settings
    service._CACHE.clear()
    service._PLANS.clear()


def test_snapshot_gate_manual_gate_cache_and_cancel_release_slot(prepared):
    with pytest.raises(ValueError, match="已变化"):
        service.stream_dca_rolling(symbol="SPY", fingerprint="b" * 64)
    with pytest.raises(ValueError, match="耗时较长"):
        service.stream_dca_rolling(symbol="SPY", fingerprint="a" * 64, automatic=True)
    first = service.stream_dca_rolling(symbol="SPY", fingerprint="a" * 64)
    assert next(first)["type"] == "progress"
    second = service.stream_dca_rolling(symbol="SPY", fingerprint="a" * 64)
    assert next(second)["type"] == "error"
    second.close()
    first.close()
    assert not service._CACHE
    run = service.stream_dca_rolling(symbol="SPY", fingerprint="a" * 64)
    assert list(run)[-1]["type"] == "result"
    with patch.object(service, "iterate_rolling", side_effect=AssertionError("缓存命中不能再次扫描")):
        cached = list(service.stream_dca_rolling(symbol="SPY", fingerprint="a" * 64, automatic=True))
    assert cached[0]["data"]["cached"] is True


def test_cancel_during_worker_step_closes_generator_when_step_finishes():
    started, release, finished = Event(), Event(), Event()
    def work():
        try:
            started.set()
            assert release.wait(2)
            yield {"type": "progress"}
        finally:
            finished.set()
    events = service._CancellableEvents(work())
    outcomes = []
    def advance():
        try:
            next(events)
        except StopIteration:
            outcomes.append("cancelled")
    worker = Thread(target=advance)
    worker.start()
    assert started.wait(2)
    events.close()
    release.set()
    worker.join(2)
    assert not worker.is_alive()
    assert outcomes == ["cancelled"] and finished.is_set()


def test_fingerprint_includes_prices_actions_volumes_rules_and_parameters():
    prices, settings = fixture()
    with patch.object(service, "open_session"), patch.object(service, "load_dca_rolling_prices", return_value=(settings, prices)), \
         patch.object(service, "resolve_buy_order_rule", return_value=RULE), \
         patch.object(service, "estimate_rolling", return_value={"status": "ready"}):
        first = service._prepare(" spy ", {})[0]
        assert first["symbol"] == "SPY"
        with patch.object(service, "MODEL_VERSION", "different-model-version"):
            assert service._prepare("SPY", {})[0]["fingerprint"] != first["fingerprint"]
        prices["target"][-1] = (prices["target"][-1][0], 200)
        second = service._prepare("SPY", {})[0]
        assert second["fingerprint"] != first["fingerprint"]
        prices["volumes"][prices["target"][-1][0]] = 4
        third = service._prepare("SPY", {})[0]
        assert third["fingerprint"] != second["fingerprint"]
        fourth = service._prepare("SPY", {"opening_amount": Decimal("10000"), "opening_return_pct": Decimal("-20")})[0]
        assert fourth["fingerprint"] != third["fingerprint"]
        assert fourth["opening"]["holding_amount"] == 10000.0


def test_rolling_populates_profit_distribution_recovery_and_volatility_quantiles():
    prices, settings = fixture(size=80)
    prices["target"] = [(day, round(100 + sin(i * .25) * 20 + i * .12, 4)) for i, (day, _) in enumerate(prices["target"])]
    data = result(prices, replace(settings, frequency="weekly", weekdays=(1,)))
    months_available = [row["months"] for row in data["duration_rows"]]
    assert 3 in months_available and 6 in months_available and 12 in months_available
    period_12 = next(row for row in data["duration_rows"] if row["months"] == 12)
    fixed = next(row for row in period_12["strategies"] if row["strategy"] == "fixed")
    assert fixed["p25_return_pct"] is not None and fixed["p75_return_pct"] is not None
    assert fixed["worst_return_pct"] <= fixed["p10_return_pct"] <= fixed["p25_return_pct"] <= fixed["median_return_pct"] <= fixed["p75_return_pct"] <= fixed["p90_return_pct"] <= fixed["best_return_pct"]
    assert fixed["median_invested_amount"] > 0
    pd = fixed["profit_distribution"]
    assert pd["worst"] <= pd["p10"] <= pd["p25"] <= pd["p50"] <= pd["p75"] <= pd["p90"] <= pd["best"]
    rec = fixed["recovery"]
    assert rec["sample_count"] >= 0
    assert rec["recovered_count"] + rec["unrecovered_count"] == rec["sample_count"]
    if rec["recovered_count"] > 0:
        assert rec["min_days"] <= rec["p25_days"] <= rec["p50_days"] <= rec["p75_days"] <= rec["p90_days"] <= rec["max_days"]
    vol = fixed["volatility"]
    for field in VOLATILITY_FIELDS:
        assert field in vol
        assert vol[field]["p50"] is not None


def test_rolling_with_opening_position_matches_independent_windows_and_computes_recovery():
    prices, settings = fixture(size=45)
    # 先小跌再回升，确保既有水下也有部分回本样本。
    prices["target"] = [(day, round(100 - 10 * sin(i * .18) + i * .8, 4)) for i, (day, _) in enumerate(prices["target"])]
    settings = replace(settings, investment_mode="ideal_amount", base_amount=1000, frequency="weekly", weekdays=(1,))
    opening = DcaOpeningInput(holding_amount=Decimal("10000"), holding_return_pct=Decimal("-20"))
    data = list(iterate_rolling(prices, settings, RULE, opening_input=opening))[-1]["data"]
    period_6 = next(row for row in data["duration_rows"] if row["months"] == 6)
    fixed = next(row for row in period_6["strategies"] if row["strategy"] == "fixed")
    dates = [day for day, _ in prices["target"]]
    independent_profits = []
    independent_recovered = 0
    for start in eligible_starts(dates):
        end = dict(maturity_dates(dates, start)).get(6)
        if end is None:
            continue
        single = compare_dca(prices["target"], prices["reference"], replace(settings, start_date=start, end_date=end),
            order_rule=RULE, trading_volumes=prices["volumes"], opening_input=opening)
        row = next(item for item in single["strategies"] if item["strategy"] == "fixed")
        independent_profits.append(row["total_profit"])
        if row["recovery_summary"]["recovered"]:
            independent_recovered += 1
    assert fixed["sample_count"] == len(independent_profits)
    assert fixed["profit_distribution"]["worst"] == pytest.approx(min(independent_profits), abs=.01)
    assert fixed["profit_distribution"]["best"] == pytest.approx(max(independent_profits), abs=.01)
    assert fixed["recovery"]["sample_count"] == len(independent_profits)
    assert fixed["recovery"]["recovered_count"] == independent_recovered
    assert fixed["recovery"]["median_excess_profit_vs_hold"] is not None
    bins = fixed["recovery"]["bins"]
    assert len(bins) == 6
    assert sum(b["count"] for b in bins) == fixed["recovery"]["sample_count"]


def test_weekly_start_step_samples_one_day_per_iso_week_and_changes_fingerprint():
    days = [date(2022, 1, 3) + timedelta(days=i) for i in range(260) if (date(2022, 1, 3) + timedelta(days=i)).weekday() < 5]
    daily = eligible_starts(days, "daily")
    weekly = eligible_starts(days, "weekly")
    assert len(weekly) < len(daily) // 3
    assert len({d.isocalendar()[:2] for d in weekly}) == len(weekly)
    prices = {
        "target": [(d, 100.0 + i * 0.1) for i, d in enumerate(days)],
        "reference": [],
        "corporate_actions": [],
        "volumes": {d: 10000 for d in days},
        "currency": "USD",
        "asset_type": "equity",
    }
    settings = DcaSettings(days[0], days[-1], investment_mode="ideal_amount", base_amount=500, frequency="monthly")
    data = list(iterate_rolling(prices, settings, RULE, start_step="weekly"))[-1]["data"]
    assert data["start_step"] == "weekly"
    assert data["eligible_starts"] == len(weekly)


def test_disk_cache_persists_rolling_result_across_memory_clear(tmp_path):
    prices, settings = fixture(size=40)
    fp = "c" * 64
    metadata = {"fingerprint": fp, "symbol": "SPY", "model_version": MODEL_VERSION, "start_step": "daily"}
    plan = {"status": "ready", "auto_allowed": True, "reason": None}
    service._CACHE.clear()
    service._PLANS.clear()
    with patch.object(service, "_DISK_CACHE_DIR", tmp_path), \
         patch.object(service, "_prepare", return_value=(metadata, plan, prices, settings, RULE, None)):
        events = list(service.stream_dca_rolling(symbol="SPY", fingerprint=fp))
        assert events[-1]["type"] == "result"
        assert (tmp_path / f"{fp}.json.gz").is_file()
        # 模拟进程重启清空内存缓存，应直接从磁盘持久化缓存命中。
        service._CACHE.clear()
        with patch.object(service, "iterate_rolling", side_effect=AssertionError("应命中磁盘缓存")):
            ctx = service.get_dca_rolling_context(symbol="SPY")
            assert ctx["result"] is not None and ctx["result"]["cached"] is True
            streamed = list(service.stream_dca_rolling(symbol="SPY", fingerprint=fp, automatic=True))
            assert streamed[0]["data"]["cached"] is True
    service._CACHE.clear()
    service._PLANS.clear()


def test_disk_cache_context_hit_skips_estimate_rolling_pilot(tmp_path):
    prices, settings = fixture(size=40)
    service._CACHE.clear()
    service._PLANS.clear()
    with patch.object(service, "_DISK_CACHE_DIR", tmp_path), \
         patch.object(service, "open_session"), \
         patch.object(service, "load_dca_rolling_prices", return_value=(settings, prices)), \
         patch.object(service, "resolve_buy_order_rule", return_value=RULE):
        ctx1 = service.get_dca_rolling_context(symbol="SPY")
        fp = ctx1["fingerprint"]
        events = list(service.stream_dca_rolling(symbol="SPY", fingerprint=fp))
        assert events[-1]["type"] == "result"
        assert (tmp_path / f"{fp}.json.gz").is_file()
        # 模拟冷启动清空内存缓存与计划缓存，磁盘命中应跳过试算。
        service._CACHE.clear()
        service._PLANS.clear()
        with patch.object(service, "estimate_rolling", side_effect=AssertionError("磁盘缓存命中不应重复试算")):
            ctx2 = service.get_dca_rolling_context(symbol="SPY")
            assert ctx2["estimated_ms"] == 0
            assert ctx2["auto_allowed"] is True
            assert ctx2["result"] is not None and ctx2["result"]["cached"] is True
    service._CACHE.clear()
    service._PLANS.clear()
