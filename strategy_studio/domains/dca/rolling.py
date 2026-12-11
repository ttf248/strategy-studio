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

MODEL_VERSION = "dca-rolling-v11"
MIN_MONTHS = 3
MIN_THRESHOLD_SAMPLES = 30
MIN_ENTRY_SPAN_DAYS = 365
AUTO_BUDGET_MS = 1000
VOLATILITY_FIELDS = (
    "annualized_volatility_pct",
    "downside_volatility_pct",
    "sharpe_ratio",
    "sortino_ratio",
    "calmar_ratio",
    "ulcer_index",
)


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


def eligible_starts(dates, start_step="daily"):
    if start_step not in ("daily", "weekly"):
        raise ValueError("滚动起点抽样步长仅支持 daily 或 weekly。")
    if not dates:
        return []
    eligible = [day for day in dates if add_months(day, MIN_MONTHS) <= dates[-1]]
    if start_step == "daily":
        return eligible
    sampled = []
    last_week = None
    for day in eligible:
        week_key = day.isocalendar()[:2]
        if week_key != last_week:
            sampled.append(day)
            last_week = week_key
    return sampled


@dataclass
class RollingGroup:
    task: RollingTask
    members: list
    work: int


_CENT = Decimal(".01")


def _round_cent(value: float) -> float:
    scaled = value * 100.0
    nearest = round(scaled)
    if abs(scaled - nearest) < 0.4999:
        return nearest / 100.0
    return float(Decimal(str(value)).quantize(_CENT, rounding=ROUND_HALF_UP))


def group_rolling_starts(evaluator, dates, starts, cancelled=None):
    """仅合并相邻的等价账户，输出顺序与原起点顺序一致。"""
    previous_key = object()
    members, checkpoints = [], set()
    first_days_span = 0
    index = 0
    total_dates = len(dates)
    for start in starts:
        if cancelled is not None and cancelled.is_set():
            raise CancelledError()
        try:
            plan = evaluator.execution_plan(start)
            key = (plan.account_key, start) if evaluator.opening_input is not None else plan.account_key
            days_span = total_dates - bisect_left(dates, start)
        except (ValueError, ArithmeticError) as exc:
            # 校验失败仍由原引擎给出失败原因，不丢掉不可评估的起点。
            key, days_span = ("unavailable", str(exc)), 0
        if members and key != previous_key:
            work = 4 * (max(first_days_span, len(checkpoints)) + sum(len(maturities) for _, maturities in members))
            yield RollingGroup(RollingTask(index, members[0][0], frozenset(checkpoints)), members, max(1, work))
            index += 1
            members, checkpoints = [], set()
            first_days_span = 0
        maturities = maturity_dates(dates, start)
        if not members:
            first_days_span = days_span
        members.append((start, maturities))
        checkpoints.update(day for _, day in maturities)
        previous_key = key
    if members:
        work = 4 * (max(first_days_span, len(checkpoints)) + sum(len(maturities) for _, maturities in members))
        yield RollingGroup(RollingTask(index, members[0][0], frozenset(checkpoints)), members, max(1, work))


def estimate_rolling(prices, settings, rule, *, opening_input=None, start_step="daily"):
    """按真实合并后的工作量估时，计入准备、并行效率与 spawn 启动成本。"""
    dates = rolling_dates(prices)
    starts = eligible_starts(dates, start_step=start_step)
    if not starts:
        return {"status": "insufficient", "eligible_starts": 0, "estimated_ms": 0, "auto_allowed": False,
                "pilot_ms": 0, "reason": f"至少需要完整 {MIN_MONTHS} 个月本地日线，当前历史不足。"}
    begun = perf_counter()
    evaluator = DcaCheckpointEvaluator(prices["target"], prices["reference"], settings, order_rule=rule,
        corporate_actions=prices["corporate_actions"], trading_volumes=prices["volumes"], opening_input=opening_input)
    groups = list(group_rolling_starts(evaluator, dates, starts))
    work = sum(group.work for group in groups)
    workers = worker_count(work, len(groups))
    preparation_ms = (perf_counter() - begun) * 1000
    size = min(512, len(dates))
    pilot_dates = dates[:size]
    pilot = DcaCheckpointEvaluator(prices["target"][:size], prices["reference"],
        replace(settings, end_date=pilot_dates[-1]), order_rule=rule,
        corporate_actions=prices["corporate_actions"], trading_volumes=prices["volumes"], opening_input=opening_input)
    pilot_groups = list(group_rolling_starts(pilot, pilot_dates, eligible_starts(pilot_dates, start_step=start_step)))[:3]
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


def _tie_order(item):
    window = item["window"]
    moment = item.get("point", item.get("peak", item.get("drawdown", {})))
    return window["start_date"], window["end_date"], moment.get("date", moment.get("trough_date", ""))


def _keep_extreme(target, key, candidate, highest=True):
    prior = target[key]
    if prior is None:
        target[key] = candidate
        return
    cval = candidate["value"]
    pval = prior["value"]
    if (cval > pval if highest else cval < pval) or (cval == pval and _tie_order(candidate) < _tie_order(prior)):
        target[key] = candidate


def _record_extrema(extrema, window, point):
    term_map = extrema["terminal"]
    path_map = extrema["path"]
    summary = point["performance_summary"]
    term_ret = point["return_pct"]
    term_profit = point["profit"]
    terminal = None

    for name, val, highest in (
        ("highest_return", term_ret, True),
        ("lowest_return", term_ret, False),
        ("highest_profit", term_profit, True),
        ("lowest_profit", term_profit, False),
    ):
        prior = term_map[name]
        if prior is None or (val >= prior["value"] if highest else val <= prior["value"]):
            if terminal is None:
                terminal = {
                    "date": window["end_date"],
                    "return_pct": term_ret,
                    "profit": term_profit,
                    "invested_amount": point["invested_amount"],
                }
            _keep_extreme(term_map, name, {"value": val, "window": window, "point": terminal}, highest)

    if summary:
        for name, (field, highest) in POINT_EXTREMES.items():
            moment = summary[name]
            val = moment[field]
            prior = path_map[name]
            if prior is None or (val >= prior["value"] if highest else val <= prior["value"]):
                _keep_extreme(path_map, name, {"value": val, "window": window, "point": moment}, highest)
        drawdown = summary["max_drawdown"]
        if drawdown:
            dd_val = drawdown["drawdown_pct"]
            prior = path_map["max_drawdown"]
            if prior is None or dd_val >= prior["value"]:
                _keep_extreme(path_map, "max_drawdown", {"value": dd_val, "window": window, "drawdown": drawdown})
        peak = summary["highest_return"]
        retreat_val = peak["return_pct"] - term_ret
        if retreat_val < 0:
            retreat_val = 0
        prior = path_map["largest_return_retreat"]
        if prior is None or retreat_val >= prior["value"]:
            _keep_extreme(path_map, "largest_return_retreat", {"value": retreat_val, "window": window, "peak": peak})


def _empty_bucket():
    return {"eligible_count": 0, "win_count": 0, "loss_count": 0, "flat_count": 0,
            "returns": array("d"), "profits": array("d"), "invested_amounts": array("d"),
            "unavailable_reasons": Counter(), "extrema": _empty_extrema(),
            "first_start": None, "last_start": None,
            "paired_count": 0, "outperform_count": 0, "tie_count": 0, "underperform_count": 0,
            "return_gaps": array("d"), "contribution_gaps": array("d"),
            "loss_path_count": 0, "unrecovered_count": 0, "first_unrecovered_count": 0,
            "recovery_sample_count": 0, "recovery_recovered_count": 0, "recovery_days": array("d"),
            "recovery_days_saved": array("d"), "recovered_while_hold_unrecovered": 0,
            "excess_profit_vs_hold": array("d"),
            "time_exposure": {key: array("d") for key in ("observed_days", "profit_days", "flat_days", "loss_days",
                "profit_time_pct", "flat_time_pct", "loss_time_pct")},
            "volatility": {key: array("d") for key in VOLATILITY_FIELDS},
            "risk": {key: array("d") for key in ("max_loss_amount", "max_loss_pct", "longest_loss_days", "longest_profit_days", "max_drawdown_pct", "first_recovery_days")}}


def _recovery_bins(rec_days, unrecovered_count, total_samples):
    buckets = [
        ("le_30", "≤1个月", sum(d <= 30 for d in rec_days)),
        ("d31_90", "1-3个月", sum(30 < d <= 90 for d in rec_days)),
        ("d91_180", "3-6个月", sum(90 < d <= 180 for d in rec_days)),
        ("d181_365", "6-12个月", sum(180 < d <= 365 for d in rec_days)),
        ("gt_365", ">1年", sum(d > 365 for d in rec_days)),
        ("unrecovered", "到期未回本", unrecovered_count),
    ]
    return [
        {"key": key, "label": label, "count": cnt,
         "pct": round(cnt / total_samples * 100, 2) if total_samples else 0.0}
        for key, label, cnt in buckets
    ]


def _summarize(months, key, bucket):
    values = bucket["returns"]
    profits = bucket["profits"]
    count = len(values)
    eligible = bucket["eligible_count"]
    first, last = bucket["first_start"], bucket["last_start"]
    span = (date.fromisoformat(last) - date.fromisoformat(first)).days if first and last else 0
    rec_samples = bucket["recovery_sample_count"]
    rec_days = bucket["recovery_days"]
    return {"strategy": key, "months": months, "eligible_count": eligible, "sample_count": count,
            "unavailable_count": eligible - count, "win_count": bucket["win_count"],
            "loss_count": bucket["loss_count"], "flat_count": bucket["flat_count"],
            "win_rate_pct": round(bucket["win_count"] / count * 100, 4) if count else None,
            "worst_return_pct": round(min(values), 4) if values else None,
            "p10_return_pct": _percentile(values, .1), "p25_return_pct": _percentile(values, .25),
            "median_return_pct": _percentile(values, .5), "p75_return_pct": _percentile(values, .75),
            "p90_return_pct": _percentile(values, .9), "best_return_pct": round(max(values), 4) if values else None,
            "median_invested_amount": _percentile(bucket["invested_amounts"], .5),
            "profit_distribution": {
                "worst": round(min(profits), 2) if profits else None,
                "p10": _percentile(profits, .1),
                "p25": _percentile(profits, .25),
                "p50": _percentile(profits, .5),
                "p75": _percentile(profits, .75),
                "p90": _percentile(profits, .9),
                "best": round(max(profits), 2) if profits else None,
            },
            "recovery": {
                "sample_count": rec_samples,
                "recovered_count": bucket["recovery_recovered_count"],
                "unrecovered_count": rec_samples - bucket["recovery_recovered_count"],
                "recovery_rate_pct": round(bucket["recovery_recovered_count"] / rec_samples * 100, 4) if rec_samples else None,
                "min_days": round(min(rec_days), 2) if rec_days else None,
                "p25_days": _percentile(rec_days, .25),
                "p50_days": _percentile(rec_days, .5),
                "p75_days": _percentile(rec_days, .75),
                "p90_days": _percentile(rec_days, .9),
                "max_days": round(max(rec_days), 2) if rec_days else None,
                "median_days_saved_vs_hold": _percentile(bucket["recovery_days_saved"], .5),
                "recovered_while_hold_unrecovered_count": bucket["recovered_while_hold_unrecovered"],
                "median_excess_profit_vs_hold": _percentile(bucket["excess_profit_vs_hold"], .5),
                "bins": _recovery_bins(rec_days, rec_samples - bucket["recovery_recovered_count"], rec_samples),
            },
            "volatility": {
                field: {
                    "mean": round(sum(items) / len(items), 4) if items else None,
                    "p50": _percentile(items, .5),
                    "p90": _percentile(items, .9),
                }
                for field, items in bucket["volatility"].items()
            },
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


def _record_group(buckets, group, simulation, iso_cache=None):
    results = {row["strategy"]: row for row in simulation["strategies"]}
    curves = {row["strategy"]: {point["date"]: point for point in row["points"]} for row in simulation["curves"]}
    fixed_curve = curves.get("fixed", {})
    for start, maturities in group.members:
        start_text = iso_cache[start] if iso_cache is not None else start.isoformat()
        for months, end in maturities:
            end_text = iso_cache[end] if iso_cache is not None else end.isoformat()
            period = buckets.get(months)
            if period is None:
                period = {key: _empty_bucket() for key in DCA_STRATEGIES}
                buckets[months] = period
            fixed = fixed_curve.get(end_text)
            fixed_ok = bool(fixed and fixed["buy_count"] and fixed["invested_amount"])
            if fixed_ok:
                fixed_return = fixed.get("total_return_pct")
                if fixed_return is None:
                    fixed_return = fixed["return_pct"]
                fixed_invested = fixed["invested_amount"]
            for key in DCA_STRATEGIES:
                bucket = period[key]
                bucket["eligible_count"] += 1
                point = curves.get(key, {}).get(end_text)
                if not point or not point["buy_count"] or not point["invested_amount"]:
                    bucket["unavailable_reasons"][results[key].get("reason") or "到期前未实际买入"] += 1
                    continue
                raw_profit = point.get("total_profit", point["profit"])
                profit = _round_cent(raw_profit)
                value = point.get("total_return_pct")
                if value is None:
                    value = point["return_pct"]
                inv_amt = point["invested_amount"]
                bucket["returns"].append(value)
                bucket["profits"].append(profit)
                bucket["invested_amounts"].append(inv_amt)
                bucket["win_count" if profit > 0 else "loss_count" if profit < 0 else "flat_count"] += 1
                if bucket["first_start"] is None:
                    bucket["first_start"] = start_text
                bucket["last_start"] = start_text
                risk = point["account_metrics"]
                for field, items in bucket["time_exposure"].items():
                    v = risk[field]
                    if v is not None:
                        items.append(v)
                risk_metrics = point.get("risk_metrics")
                if risk_metrics:
                    for field, items in bucket["volatility"].items():
                        metric_value = risk_metrics.get(field)
                        if metric_value is not None:
                            items.append(metric_value)
                for field, values in bucket["risk"].items():
                    metric = point["max_drawdown_pct"] if field == "max_drawdown_pct" else risk[field]
                    if metric is not None:
                        values.append(metric)
                bucket["loss_path_count"] += risk["has_loss"]
                bucket["unrecovered_count"] += risk["current_loss_days"] > 0
                bucket["first_unrecovered_count"] += risk["has_loss"] and risk["first_recovery_days"] is None
                rec = point.get("recovery_summary")
                if rec is not None:
                    bucket["recovery_sample_count"] += 1
                    if rec["recovered"]:
                        bucket["recovery_recovered_count"] += 1
                        if rec["recovery_days"] is not None:
                            bucket["recovery_days"].append(rec["recovery_days"])
                    if rec["recovery_days_saved_vs_hold"] is not None:
                        bucket["recovery_days_saved"].append(rec["recovery_days_saved_vs_hold"])
                    if rec["recovered_while_hold_unrecovered"]:
                        bucket["recovered_while_hold_unrecovered"] += 1
                    if rec["excess_profit_vs_hold"] is not None:
                        bucket["excess_profit_vs_hold"].append(rec["excess_profit_vs_hold"])
                elif risk["has_loss"]:
                    bucket["recovery_sample_count"] += 1
                    if risk["first_recovery_days"] is not None:
                        bucket["recovery_recovered_count"] += 1
                        bucket["recovery_days"].append(risk["first_recovery_days"])
                if fixed_ok:
                    gap = value - fixed_return
                    bucket["paired_count"] += 1
                    bucket["return_gaps"].append(gap)
                    bucket["contribution_gaps"].append(inv_amt - fixed_invested)
                    bucket["outperform_count" if gap > 1e-8 else "underperform_count" if gap < -1e-8 else "tie_count"] += 1
                window = {"start_date": start_text, "end_date": end_text, "return_pct": value,
                    "profit": profit, "invested_amount": inv_amt, "buy_count": point["buy_count"]}
                _record_extrema(bucket["extrema"], window, point)


def iterate_rolling(prices, settings, rule, *, cancelled=None, workers=None, opening_input=None, start_step="daily"):
    dates = rolling_dates(prices)
    starts = eligible_starts(dates, start_step=start_step)
    if not starts:
        raise ValueError(f"至少需要完整 {MIN_MONTHS} 个月本地日线。")
    cancelled = cancelled if cancelled is not None else Event()
    begun = perf_counter()
    completed = completed_work = 0

    def progress(stage, percent, remaining=None):
        return {"type": "progress", "completed": completed, "total": len(starts),
                "elapsed_ms": round((perf_counter() - begun) * 1000), "stage": stage,
                "progress_pct": round(percent, 2), "remaining_ms": remaining}

    yield progress("preparing", 0)
    buckets, groups = {}, []
    iso_cache = {day: day.isoformat() for day in dates}
    try:
        evaluator = DcaCheckpointEvaluator(prices["target"], prices["reference"], settings, order_rule=rule,
            corporate_actions=prices["corporate_actions"], trading_volumes=prices["volumes"], cancelled=cancelled,
            opening_input=opening_input)
        prepared_starts = 0
        for group in group_rolling_starts(evaluator, dates, starts, cancelled):
            groups.append(group)
            prepared_starts += len(group.members)
            if len(groups) % 32 == 0:
                yield progress("preparing", 2 * prepared_starts / len(starts))
        total_work = sum(group.work for group in groups)
        count = worker_count(total_work, len(groups)) if workers is None else max(1, min(8, workers, len(groups)))
        rate_time, rate_work, rate = perf_counter(), 0, None
        emitted_at = rate_time
        with closing(iterate_calculations([group.task for group in groups], evaluator,
                prices, settings, rule, count, cancelled, opening_input=opening_input)) as calculations:
            for outcome in calculations:
                if cancelled.is_set():
                    raise CancelledError()
                if outcome is not None:
                    index, simulation = outcome
                    group = groups[index]
                    _record_group(buckets, group, simulation, iso_cache=iso_cache)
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
    yield {"type": "result", "data": {"model_version": MODEL_VERSION, "start_step": start_step, "duration_rows": rows,
        "strategies": strategy_thresholds(rows), "eligible_starts": len(starts),
        "min_months": MIN_MONTHS, "max_months": rows[-1]["months"],
        "elapsed_ms": round((perf_counter() - begun) * 1000), "future_profit_guaranteed": False,
        "threshold_min_samples": MIN_THRESHOLD_SAMPLES, "threshold_min_entry_span_days": MIN_ENTRY_SPAN_DAYS,
        "account_groups": len(groups), "workers": count}}
