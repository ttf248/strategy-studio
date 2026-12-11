from concurrent.futures import CancelledError, Future
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from math import sin
import multiprocessing
from threading import Event
from unittest.mock import patch

import pytest

from strategy_studio.domains.dca import rolling as rolling
from strategy_studio.domains.dca import rolling_workers as execution
from strategy_studio.domains.dca.engine import DcaCheckpointEvaluator, DcaSettings, simulate_buy
from strategy_studio.domains.symbols.buy_order_rules import BuyOrderRule

RULE = BuyOrderRule("CN", 100, 100, 10000, "test", "")


def market(size=100):
    days = [date(2017, 1, 2) + timedelta(days=i * 7) for i in range(size)]
    prices = {"target": [(day, 10 + sin(i * .3) * 2) for i, day in enumerate(days)],
        "reference": [(days[0] + timedelta(days=i), 100 + sin(i * .1)) for i in range(-600, size * 7)],
        "corporate_actions": [(days[5], "dividend", .13), (days[10] - timedelta(days=1), "split", 2),
                              (days[30], "split", .5), (days[30], "dividend", .17)],
        "volumes": {day: (0 if i % 17 == 0 else 2000) for i, day in enumerate(days)}}
    settings = DcaSettings(days[0], days[-1], frequency="monthly", month_day=31)
    return prices, settings


def evaluator(prices, settings, stopped=None):
    return DcaCheckpointEvaluator(prices["target"], prices["reference"], settings, order_rule=RULE,
        corporate_actions=prices["corporate_actions"], trading_volumes=prices["volumes"], cancelled=stopped)


def statistics(events):
    return {key: value for key, value in events[-1]["data"].items()
            if key not in ("elapsed_ms", "workers", "account_groups")}


def individual_groups(evaluator, dates, starts, cancelled=None):
    for index, start in enumerate(starts):
        maturities = rolling.maturity_dates(dates, start)
        yield rolling.RollingGroup(execution.RollingTask(index, start, frozenset(day for _, day in maturities)),
                                   [(start, maturities)], len(dates))


@pytest.mark.parametrize("base", [None, 300])
@pytest.mark.parametrize("mode", ["close", "bounded_close"])
@pytest.mark.parametrize("investment_mode", ["amount", "ideal_amount", "quantity"])
def test_grouped_statistics_preserve_every_origin_and_match_individual_accounts(base, mode, investment_mode):
    prices, settings = market()
    settings = replace(settings, investment_mode=investment_mode, base_quantity=base, base_amount=base, execution_mode=mode,
        minimum_fee=1, fee_rate_bps=3.5,
        slippage_bps=5, volume_participation_pct=30)
    combined = list(rolling.iterate_rolling(prices, settings, RULE, workers=1))
    with patch.object(rolling, "group_rolling_starts", side_effect=individual_groups):
        independent = list(rolling.iterate_rolling(prices, settings, RULE, workers=1))
    assert statistics(combined) == statistics(independent)
    progress = [event for event in combined if event["type"] == "progress"]
    assert progress[0]["progress_pct"] == 0
    assert progress[-1]["progress_pct"] == 100
    assert all(event["progress_pct"] < 100 for event in progress[:-1])
    assert all(a["progress_pct"] <= b["progress_pct"] for a, b in zip(progress, progress[1:]))
    assert progress[-1]["completed"] == progress[-1]["total"]
    assert "summarizing" in {event["stage"] for event in progress}


def test_equivalent_plans_merge_but_company_action_boundaries_are_kept():
    prices, settings = market()
    dates = rolling.rolling_dates(prices)
    engine = evaluator(prices, settings)
    groups = list(rolling.group_rolling_starts(engine, dates, rolling.eligible_starts(dates)))
    assert len(groups) < len(rolling.eligible_starts(dates))
    assert [start for group in groups for start, _ in group.members] == rolling.eligible_starts(dates)
    for group in groups:
        keys = {engine.execution_plan(start).account_key for start, _ in group.members}
        assert len(keys) == 1
        assert group.task.checkpoints == {day for _, maturities in group.members for _, day in maturities}


def test_fast_account_batches_coalesce_progress_without_dropping_origins():
    prices, settings = market(140)
    clock = [0.0]
    calculate = DcaCheckpointEvaluator.calculate
    def timed_calculate(self, *args, **kwargs):
        clock[0] += .01
        return calculate(self, *args, **kwargs)
    with patch.object(rolling, "perf_counter", side_effect=lambda: clock[0]), \
         patch.object(DcaCheckpointEvaluator, "calculate", timed_calculate):
        events = list(rolling.iterate_rolling(prices, settings, RULE, workers=1))
    data = events[-1]["data"]
    updates = [event for event in events if event["type"] == "progress" and event["stage"] == "computing"]
    assert 1 <= len(updates) <= data["account_groups"] // 10 + 2
    assert updates[-1]["completed"] == data["eligible_starts"]
    assert events[-2]["progress_pct"] == 100


def test_spawn_parallel_is_deterministic_and_reaps_all_workers():
    prices, settings = market()
    before = {child.pid for child in multiprocessing.active_children()}
    serial = list(rolling.iterate_rolling(prices, settings, RULE, workers=1))
    parallel = list(rolling.iterate_rolling(prices, settings, RULE, workers=2))
    assert statistics(serial) == statistics(parallel)
    assert parallel[-1]["data"]["workers"] == 2
    assert {child.pid for child in multiprocessing.active_children()} == before


def test_cancelling_spawn_wait_interrupts_computation_and_releases_processes():
    prices, settings = market(350)
    stopped = Event()
    engine = evaluator(prices, settings, stopped)
    days = rolling.rolling_dates(prices)
    tasks = [execution.RollingTask(i, days[i], frozenset(days[i:])) for i in range(50)]
    before = {child.pid for child in multiprocessing.active_children()}
    events = execution.iterate_calculations(tasks, engine, prices, settings, RULE, 2, stopped)
    next(events)  # 进程已启动，可能返回心跳或首个结果。
    stopped.set()
    with pytest.raises(CancelledError):
        next(events)
    assert {child.pid for child in multiprocessing.active_children()} == before
    fresh = list(execution.iterate_calculations(tasks[:1], evaluator(prices, settings), prices, settings, RULE, 2, Event()))
    assert any(event is not None for event in fresh)
    assert {child.pid for child in multiprocessing.active_children()} == before


def test_worker_failure_also_reaps_processes():
    prices, settings = market()
    before = {child.pid for child in multiprocessing.active_children()}
    broken_task = execution.RollingTask(0, settings.start_date, None)
    with pytest.raises(TypeError):
        list(execution.iterate_calculations([broken_task], evaluator(prices, settings), prices, settings, RULE, 2, Event()))
    assert {child.pid for child in multiprocessing.active_children()} == before


def test_submission_is_bounded_and_close_waits_for_shutdown():
    prices, settings = market()
    submitted, shutdown = [], []
    class Pool:
        def __init__(self, **kwargs):
            pass
        def submit(self, fn, batch):
            submitted.append(batch)
            result = Future()
            result.set_result([(task.index, {}) for task in batch])
            return result
        def shutdown(self, **kwargs):
            shutdown.append(kwargs)
    tasks = [execution.RollingTask(i, settings.start_date, frozenset()) for i in range(1000)]
    with patch.object(execution, "ProcessPoolExecutor", Pool):
        events = execution.iterate_calculations(tasks, evaluator(prices, settings), prices, settings, RULE, 2, Event())
        assert next(events) == (0, {})
        assert len(submitted) == 2 * 2 + 1
        events.close()
    assert shutdown == [{"wait": True, "cancel_futures": True}]


def test_small_work_and_cpu_limits_avoid_unnecessary_processes():
    assert execution.worker_count(100, 100) == 1
    cpu_function = "process_cpu_count" if hasattr(execution.os, "process_cpu_count") else "cpu_count"
    with patch.object(execution.os, cpu_function, return_value=2):
        assert execution.worker_count(10_000_000, 100) == 1
    with patch.object(execution.os, cpu_function, return_value=32):
        assert execution.worker_count(10_000_000, 100) == 4


@pytest.mark.parametrize("mode", ["close", "bounded_close"])
@pytest.mark.parametrize("fees", [False, True])
def test_compact_orders_match_details_for_quote_limits_rounding_and_missing_data(mode, fees):
    prices, settings = market()
    settings = replace(settings, execution_mode=mode, fee_rate_bps=7.5 if fees else 0,
        minimum_fee=1 if fees else 0, slippage_bps=5, volume_participation_pct=40)
    engine = evaluator(prices, settings)
    for price, previous, volume, quantity in [("10", None, None, "1000"), ("10", "9", 0, "1000"),
            ("10", "9", None, "1000"), ("10", "9", 100, "1000"), ("10", "11", 250, "10000"),
            ("10.005", "10", 100000, "1000"), (".005", ".006", 100000, "100")]:
        args = int(quantity), Decimal(price), Decimal(previous) if previous else None, volume
        detailed = simulate_buy(*args, RULE, settings, require_volume=True)
        compact = engine.buy(*args)
        assert {key: compact[key] for key in ("units", "amount", "fee")} == {
            key: detailed[key] for key in ("units", "amount", "fee")}
