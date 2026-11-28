"""任意交易日起点的定投到期研究；样本重叠，结果不是未来收益保证。"""
from array import array
from bisect import bisect_left
from calendar import monthrange
from collections import Counter
from concurrent.futures import CancelledError
from contextlib import closing
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from math import isfinite
from time import perf_counter
from threading import Event

from strategy_studio.domains.dca.engine import DCA_STRATEGIES, DcaCheckpointEvaluator
from strategy_studio.domains.dca.rolling_workers import RollingTask, iterate_calculations, worker_count

MODEL_VERSION = "dca-rolling-v9"
MIN_MONTHS = 13
MIN_THRESHOLD_SAMPLES = 30
MIN_ENTRY_SPAN_DAYS = 365
AUTO_BUDGET_MS = 1000


def add_months(day: date, months: int) -> date:
    year, month = divmod(day.year * 12 + day.month - 1 + months, 12)
    return date(year, month + 1, min(day.day, monthrange(year, month + 1)[1]))


def rolling_dates(prices):
    rows = prices["target"]
    if any(value is None or not isfinite(float(value)) or float(value) <= 0 for _, value in rows):
        raise ValueError("本地历史日线存在无效收盘价，请先修复行情再研究。")
    dates = sorted(day for day, _ in rows)
    if len(dates) != len(set(dates)):
        raise ValueError("本地历史日线存在重复日期。")
    return dates


def maturity_dates(dates, start):
    last = dates[-1]
    maximum = (last.year - start.year) * 12 + last.month - start.month
    result = []
    for months in range(MIN_MONTHS, maximum + 1):
        maturity = add_months(start, months)
        index = bisect_left(dates, maturity)
        if index < len(dates):
            result.append((months, dates[index]))
    return result


def eligible_starts(dates):
    return [day for day in dates if add_months(day, MIN_MONTHS) <= dates[-1]] if dates else []


@dataclass
class RollingGroup:
    task: RollingTask
    members: list
    work: int


def group_rolling_starts(evaluator, dates, starts, cancelled=None):
    """仅合并相邻的等价账户，输出顺序与原起点顺序一致。"""
    previous_key = object()
    members, checkpoints, account_days = [], set(), set()
    index = 0
    for start in starts:
        if cancelled is not None and cancelled.is_set():
            raise CancelledError()
        try:
            plan = evaluator.execution_plan(start)
            key = plan.account_key
            events = set(evaluator.dates[bisect_left(evaluator.dates, start):])
            for action_day, _, _ in plan.actions:
                position = bisect_left(dates, action_day)
                if position < len(dates):
                    events.add(dates[position])
        except (ValueError, ArithmeticError) as exc:
            # 校验失败仍由原引擎给出失败原因，不丢掉不可评估的起点。
            key, events = ("unavailable", str(exc)), set()
        if members and key != previous_key:
            work = 4 * (len(account_days | checkpoints) + sum(len(maturities) for _, maturities in members))
            yield RollingGroup(RollingTask(index, members[0][0], frozenset(checkpoints)), members, max(1, work))
            index += 1
            members, checkpoints = [], set()
        maturities = maturity_dates(dates, start)
        members.append((start, maturities))
        checkpoints.update(day for _, day in maturities)
        previous_key, account_days = key, events
    if members:
        work = 4 * (len(account_days | checkpoints) + sum(len(maturities) for _, maturities in members))
        yield RollingGroup(RollingTask(index, members[0][0], frozenset(checkpoints)), members, max(1, work))


def estimate_rolling(prices, settings, rule):
    """按真实合并后的工作量估时，计入准备、并行效率与 spawn 启动成本。"""
    dates = rolling_dates(prices)
    starts = eligible_starts(dates)
    if not starts:
        return {"status": "insufficient", "eligible_starts": 0, "estimated_ms": 0, "auto_allowed": False,
                "pilot_ms": 0, "reason": "至少需要完整 13 个月本地日线，当前历史不足。"}
    begun = perf_counter()
    evaluator = DcaCheckpointEvaluator(prices["target"], prices["reference"], settings, order_rule=rule,
        corporate_actions=prices["corporate_actions"], trading_volumes=prices["volumes"])
    groups = list(group_rolling_starts(evaluator, dates, starts))
    work = sum(group.work for group in groups)
    workers = worker_count(work, len(groups))
    preparation_ms = (perf_counter() - begun) * 1000
    size = min(512, len(dates))
    pilot_dates = dates[:size]
    pilot = DcaCheckpointEvaluator(prices["target"][:size], prices["reference"],
        replace(settings, end_date=pilot_dates[-1]), order_rule=rule,
        corporate_actions=prices["corporate_actions"], trading_volumes=prices["volumes"])
    pilot_groups = list(group_rolling_starts(pilot, pilot_dates, eligible_starts(pilot_dates)))[:3]
    begun = perf_counter()
    for group in pilot_groups:
        pilot.calculate(group.task.start, group.task.checkpoints)
    pilot_ms = max(.01, (perf_counter() - begun) * 1000)
    pilot_work = sum(group.work for group in pilot_groups)
    efficiency = workers * .75 if workers > 1 else 1
    estimate = round(preparation_ms + pilot_ms * work / pilot_work / efficiency * 1.25 + (1200 if workers > 1 else 0))
    return {"status": "ready", "eligible_starts": len(starts), "estimated_ms": estimate,
            "auto_allowed": estimate <= AUTO_BUDGET_MS, "pilot_ms": round(pilot_ms, 2), "reason": None,
            "account_groups": len(groups), "workers": workers}


def _percentile(values, fraction):
    if not values:
        return None
    ordered = sorted(values)
    position = (len(ordered) - 1) * fraction
    lower = int(position)
    upper = min(len(ordered) - 1, lower + 1)
    return round(ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower), 4)


POINT_EXTREMES = {"highest_return": ("return_pct", True), "lowest_return": ("return_pct", False),
                  "highest_profit": ("profit", True), "lowest_profit": ("profit", False)}


def _empty_extrema():
    return {"terminal": dict.fromkeys(POINT_EXTREMES),
            "path": dict.fromkeys((*POINT_EXTREMES, "max_drawdown", "largest_return_retreat"))}


def _keep_extreme(target, key, candidate, highest=True):
    prior = target[key]
    def tie_order(item):
        window = item["window"]
        moment = item.get("point", item.get("peak", item.get("drawdown", {})))
        return window["start_date"], window["end_date"], moment.get("date", moment.get("trough_date", ""))
    if prior is None or (candidate["value"] > prior["value"] if highest else candidate["value"] < prior["value"]) or (
            candidate["value"] == prior["value"] and tie_order(candidate) < tie_order(prior)):
        target[key] = candidate


def _record_extrema(extrema, window, point):
    terminal = {"date": window["end_date"], **{key: point[key] for key in ("return_pct", "profit", "invested_amount")}}
    summary = point["performance_summary"]
    for name, (field, highest) in POINT_EXTREMES.items():
        _keep_extreme(extrema["terminal"], name, {"value": terminal[field], "window": window, "point": terminal}, highest)
        if summary:
            moment = summary[name]
            _keep_extreme(extrema["path"], name, {"value": moment[field], "window": window, "point": moment}, highest)
    if summary:
        drawdown = summary["max_drawdown"]
        if drawdown:
            _keep_extreme(extrema["path"], "max_drawdown", {"value": drawdown["drawdown_pct"], "window": window, "drawdown": drawdown})
        peak = summary["highest_return"]
        _keep_extreme(extrema["path"], "largest_return_retreat", {
            "value": max(0, peak["return_pct"] - terminal["return_pct"]), "window": window, "peak": peak})


def _empty_bucket():
    return {"eligible_count": 0, "win_count": 0, "loss_count": 0, "flat_count": 0,
            "returns": array("d"), "unavailable_reasons": Counter(), "extrema": _empty_extrema(),
            "first_start": None, "last_start": None,
            "paired_count": 0, "outperform_count": 0, "tie_count": 0, "underperform_count": 0,
            "return_gaps": array("d"), "contribution_gaps": array("d"),
            "loss_path_count": 0, "unrecovered_count": 0, "first_unrecovered_count": 0,
            "time_exposure": {key: array("d") for key in ("observed_days", "profit_days", "flat_days", "loss_days",
                "profit_time_pct", "flat_time_pct", "loss_time_pct")},
            "risk": {key: array("d") for key in ("max_loss_amount", "max_loss_pct", "longest_loss_days", "longest_profit_days", "max_drawdown_pct", "first_recovery_days")}}


def _summarize(months, key, bucket):
    values = bucket["returns"]
    count = len(values)
    eligible = bucket["eligible_count"]
    first, last = bucket["first_start"], bucket["last_start"]
    span = (date.fromisoformat(last) - date.fromisoformat(first)).days if first and last else 0
    return {"strategy": key, "months": months, "eligible_count": eligible, "sample_count": count,
            "unavailable_count": eligible - count, "win_count": bucket["win_count"],
            "loss_count": bucket["loss_count"], "flat_count": bucket["flat_count"],
            "win_rate_pct": round(bucket["win_count"] / count * 100, 4) if count else None,
            "worst_return_pct": round(min(values), 4) if values else None,
            "median_return_pct": _percentile(values, .5), "p10_return_pct": _percentile(values, .1),
            "p90_return_pct": _percentile(values, .9), "best_return_pct": round(max(values), 4) if values else None,
            "first_start": first, "last_start": last, "entry_span_days": span,
            "threshold_eligible": count == eligible and count >= MIN_THRESHOLD_SAMPLES and span >= MIN_ENTRY_SPAN_DAYS,
            "unavailable_reasons": dict(bucket["unavailable_reasons"]), "extrema": bucket["extrema"],
            "time_exposure": {key: {"mean": sum(items) / len(items) if items else None,
                "p50": _percentile(items, .5), "p90": _percentile(items, .9), "maximum": max(items) if items else None}
                for key, items in bucket["time_exposure"].items()},
            "paired": {"sample_count": bucket["paired_count"], "excluded_count": eligible - bucket["paired_count"],
                "outperform_count": bucket["outperform_count"], "tie_count": bucket["tie_count"], "underperform_count": bucket["underperform_count"],
                "outperform_rate_pct": bucket["outperform_count"] / bucket["paired_count"] * 100 if bucket["paired_count"] else None,
                "median_return_gap_pp": _percentile(bucket["return_gaps"], .5),
                "median_net_contribution": _percentile(bucket["contribution_gaps"], .5)},
            "risk": {"loss_path_count": bucket["loss_path_count"], "unrecovered_count": bucket["unrecovered_count"],
                "first_unrecovered_count": bucket["first_unrecovered_count"],
                "unrecovered_rate_pct": bucket["unrecovered_count"] / bucket["loss_path_count"] * 100 if bucket["loss_path_count"] else None,
                "first_recovered_count": len(bucket["risk"]["first_recovery_days"]),
                **{key: {"p50": _percentile(values, .5), "p90": _percentile(values, .9), "maximum": max(values) if values else None}
                   for key, values in bucket["risk"].items()}}}


def strategy_thresholds(rows):
    summaries = []
    for key in DCA_STRATEGIES:
        series = [next(item for item in row["strategies"] if item["strategy"] == key) for row in rows]
        first_all = next((row["months"] for row in series if row["threshold_eligible"] and row["win_rate_pct"] == 100), None)
        first_90 = next((row["months"] for row in series if row["threshold_eligible"] and row["win_rate_pct"] >= 90), None)
        # 所有更长期限的已成熟窗口也必须盈利；尾部小样本不能单独建立门槛。
        sustained = None
        suffix_all = True
        for row in reversed(series):
            suffix_all = suffix_all and row["sample_count"] == row["eligible_count"] and row["win_rate_pct"] == 100
            if suffix_all and row["threshold_eligible"]:
                sustained = row["months"]
        summaries.append({"strategy": key, "first_90_months": first_90, "first_all_win_months": first_all,
                          "sustained_all_win_months": sustained})
    return summaries


def _record_group(buckets, group, simulation):
    results = {row["strategy"]: row for row in simulation["strategies"]}
    curves = {row["strategy"]: {point["date"]: point for point in row["points"]} for row in simulation["curves"]}
    for start, maturities in group.members:
        start_text = start.isoformat()
        for months, end in maturities:
            end_text = end.isoformat()
            if months not in buckets:
                buckets[months] = {key: _empty_bucket() for key in DCA_STRATEGIES}
            period = buckets[months]
            for key in DCA_STRATEGIES:
                bucket = period[key]
                bucket["eligible_count"] += 1
                point = curves.get(key, {}).get(end_text)
                if not point or not point["buy_count"] or not point["invested_amount"]:
                    bucket["unavailable_reasons"][results[key].get("reason") or "到期前未实际买入"] += 1
                    continue
                profit = float(Decimal(str(point["profit"])).quantize(Decimal(".01"), rounding=ROUND_HALF_UP))
                value = point["return_pct"]
                bucket["returns"].append(value)
                bucket["win_count" if profit > 0 else "loss_count" if profit < 0 else "flat_count"] += 1
                bucket["first_start"] = bucket["first_start"] or start_text
                bucket["last_start"] = start_text
                risk = point["account_metrics"]
                for field, items in bucket["time_exposure"].items():
                    if risk[field] is not None:
                        items.append(risk[field])
                for field, values in bucket["risk"].items():
                    metric = point["max_drawdown_pct"] if field == "max_drawdown_pct" else risk[field]
                    if metric is not None:
                        values.append(metric)
                bucket["loss_path_count"] += risk["has_loss"]
                bucket["unrecovered_count"] += risk["current_loss_days"] > 0
                bucket["first_unrecovered_count"] += risk["has_loss"] and risk["first_recovery_days"] is None
                fixed = curves.get("fixed", {}).get(end_text)
                if fixed and fixed["buy_count"] and fixed["invested_amount"]:
                    gap = value - fixed["return_pct"]
                    bucket["paired_count"] += 1
                    bucket["return_gaps"].append(gap)
                    bucket["contribution_gaps"].append(point["invested_amount"] - fixed["invested_amount"])
                    bucket["outperform_count" if gap > 1e-8 else "underperform_count" if gap < -1e-8 else "tie_count"] += 1
                window = {"start_date": start_text, "end_date": end_text, "return_pct": value,
                    "profit": profit, "invested_amount": point["invested_amount"], "buy_count": point["buy_count"]}
                _record_extrema(bucket["extrema"], window, point)


def iterate_rolling(prices, settings, rule, *, cancelled=None, workers=None):
    dates = rolling_dates(prices)
    starts = eligible_starts(dates)
    if not starts:
        raise ValueError("至少需要完整 13 个月本地日线。")
    cancelled = cancelled if cancelled is not None else Event()
    begun = perf_counter()
    completed = completed_work = 0

    def progress(stage, percent, remaining=None):
        return {"type": "progress", "completed": completed, "total": len(starts),
                "elapsed_ms": round((perf_counter() - begun) * 1000), "stage": stage,
                "progress_pct": round(percent, 2), "remaining_ms": remaining}

    yield progress("preparing", 0)
    buckets, groups = {}, []
    try:
        evaluator = DcaCheckpointEvaluator(prices["target"], prices["reference"], settings, order_rule=rule,
            corporate_actions=prices["corporate_actions"], trading_volumes=prices["volumes"], cancelled=cancelled)
        prepared_starts = 0
        for group in group_rolling_starts(evaluator, dates, starts, cancelled):
            groups.append(group)
            prepared_starts += len(group.members)
            if len(groups) % 32 == 0:
                yield progress("preparing", 2 * prepared_starts / len(starts))
        total_work = sum(group.work for group in groups)
        count = worker_count(total_work, len(groups)) if workers is None else max(1, min(4, workers, len(groups)))
        rate_time, rate_work, rate = perf_counter(), 0, None
        emitted_at = rate_time
        with closing(iterate_calculations([group.task for group in groups], evaluator,
                prices, settings, rule, count, cancelled)) as calculations:
            for outcome in calculations:
                if cancelled.is_set():
                    raise CancelledError()
                if outcome is not None:
                    index, simulation = outcome
                    group = groups[index]
                    _record_group(buckets, group, simulation)
                    completed += len(group.members)
                    completed_work += group.work
                now = perf_counter()
                if now - rate_time >= .3 and completed_work > rate_work:
                    observed = (completed_work - rate_work) / (now - rate_time)
                    rate = observed if rate is None else rate * .7 + observed * .3
                    rate_time, rate_work = now, completed_work
                remaining = round((total_work - completed_work) / rate * 1000) if rate else None
                # 聚合每组结果，但不为每组触发线程池切换、网络写入和整页渲染。
                if now - emitted_at >= .1 or completed == len(starts):
                    yield progress("computing", 2 + 96 * completed_work / total_work, remaining)
                    emitted_at = now
        if cancelled.is_set():
            return
    except CancelledError:
        if cancelled.is_set():
            return
        raise
    yield progress("summarizing", 99)
    rows = [{"months": months, "strategies": [_summarize(months, key, bucket) for key, bucket in period.items()]}
            for months, period in sorted(buckets.items())]
    if cancelled.is_set():
        return
    yield progress("complete", 100, 0)
    yield {"type": "result", "data": {"model_version": MODEL_VERSION, "duration_rows": rows,
        "strategies": strategy_thresholds(rows), "eligible_starts": len(starts),
        "min_months": MIN_MONTHS, "max_months": rows[-1]["months"],
        "elapsed_ms": round((perf_counter() - begun) * 1000), "future_profit_guaranteed": False,
        "threshold_min_samples": MIN_THRESHOLD_SAMPLES, "threshold_min_entry_span_days": MIN_ENTRY_SPAN_DAYS,
        "account_groups": len(groups), "workers": count}}
