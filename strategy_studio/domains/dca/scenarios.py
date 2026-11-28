"""已有持仓的条件情景模拟；行情生成与真实定投执行核心分离。"""
from __future__ import annotations

from calendar import monthrange
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
import hashlib
import json
import math

import numpy as np

from .engine import (DCA_STRATEGIES, DcaOpeningPosition, DcaSettings,
                       simulate_dca_position)

MODEL_VERSION = "dca-scenario-v5"
SCENARIOS = ("fall", "flat", "rise", "volatile")
LABELS = ("大幅下跌", "低波动横盘", "大幅上涨", "高波动震荡")


def _valid(rows):
    return [(day, float(value)) for day, value in rows if value is not None and math.isfinite(float(value)) and value > 0]


def _returns(rows):
    rows = _valid(rows)
    return {rows[i][0]: math.log(rows[i][1] / rows[i - 1][1]) for i in range(1, len(rows))}


def scenario_context(symbol, prices, rule, ma_window):
    target = _valid(prices["target"])
    if not target:
        raise ValueError("没有有效的持仓估值价格。")
    as_of, price = target[-1]
    returns = _returns(prices["adjusted"])
    sample = list(returns.values())[-252:]
    sigma = float(np.std(sample, ddof=1) * np.sqrt(252)) if len(sample) >= 60 else None
    reference = _valid(prices["reference"])
    ref_returns = _returns(reference)
    paired = [(returns[day], ref_returns[day]) for day in sorted(returns.keys() & ref_returns.keys())[-252:]]
    correlation, beta, ref_sigma = 0.0, 0.0, 0.0
    reference_error = None
    if len(reference) < ma_window:
        reference_error = f"参考标的不足 {ma_window} 根有效日线，均线算法不可计算。"
    elif len(paired) < 60:
        reference_error = "参考标的与当前标的不足 60 个共同收益样本，无法校准联合情景。"
    else:
        values = np.asarray(paired)
        stds = np.std(values, axis=0, ddof=1)
        ref_sigma = float(stds[1] * np.sqrt(252))
        if min(stds) > 1e-12:
            correlation = float(np.clip(np.corrcoef(values.T)[0, 1], -1, 1))
            beta = correlation * float(stds[1] / stds[0])
    volumes = [int(value) for day, value in sorted(prices["volumes"].items()) if day <= as_of and value and value > 0][-20:]
    volume = int(np.median(volumes)) if volumes else None
    fingerprint = hashlib.sha256(json.dumps(
        {"prices": {**prices, "volumes": sorted(prices["volumes"].items())}, "rule": rule.as_dict(), "model": MODEL_VERSION},
        default=str, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    warnings = ["价格与收益均为条件情景假设，不是未来价格预测或真实盈利概率。",
                "采用周一至周五模拟日历，未扣除当地市场节假日；未来分红、拆股和现金利息未模拟。"]
    age = (date.today() - as_of).days
    if age > 3:
        warnings.append(f"本地收盘价距今天 {age} 天；模拟从该估值日之后开始，不是实时行情。")
    if sigma is None:
        warnings.append("不足 60 个收益样本，请明确填写并确认人工年化波动率，建议参考值 30%。")
    if volume is None:
        warnings.append("缺少有效成交量，实际交易模式需先补齐行情；理想金额模式不使用成交量。")
    if reference and reference[-1][0] < as_of:
        warnings.append(f"参考标的最新行情为 {reference[-1][0]}，联合模拟从本次估值日之后开始。")
    return {"symbol": symbol, "currency": prices["currency"], "currency_source": prices["currency_source"],
            "valuation_date": as_of.isoformat(), "price": price, "age_days": age,
            "fingerprint": fingerprint, "model_version": MODEL_VERSION, "order_rule": rule.as_dict(),
            "annual_volatility_pct": None if sigma is None else sigma * 100, "sample_count": len(sample),
            "reference_error": reference_error, "correlation": correlation, "beta": beta,
            "reference_volatility": ref_sigma, "reference_price": reference[-1][1] if reference else None,
            "reference_sample_count": len(paired), "assumed_volume": volume, "warnings": warnings}


def future_dates(as_of: date, months: int):
    index = as_of.year * 12 + as_of.month - 1 + months
    year, month = index // 12, index % 12 + 1
    end = date(year, month, min(as_of.day, monthrange(year, month)[1]))
    return [as_of + timedelta(days=i) for i in range(1, (end - as_of).days + 1)
            if (as_of + timedelta(days=i)).weekday() < 5]


def generate_path(context, assumptions, *, months, seed, scenario_index, path_id, manual_volatility=None, same_reference=False):
    days = future_dates(date.fromisoformat(context["valuation_date"]), months)
    sigma_pct = manual_volatility if manual_volatility is not None else context["annual_volatility_pct"]
    if sigma_pct is None:
        raise ValueError("历史样本不足，请在情景假设中确认人工年化波动率。")
    sigma = sigma_pct / 100 * assumptions["volatility_multiplier"]
    rho, beta = context["correlation"], context["beta"]
    ref_sigma = context["reference_volatility"] * assumptions["volatility_multiplier"]
    rng = np.random.Generator(np.random.PCG64(np.random.SeedSequence([seed, scenario_index, path_id])))
    shocks = rng.standard_normal((len(days), 2))
    decay = 2 ** (-1 / assumptions["half_life_days"])
    trend = math.log1p(assumptions["return_pct"] / 100)
    target, reference = [], []
    noise = ref_noise = 0.0
    for i, day in enumerate(days):
        noise = decay * noise + sigma / math.sqrt(252) * shocks[i, 0]
        ref_noise = decay * ref_noise + ref_sigma / math.sqrt(252) * (rho * shocks[i, 0] + math.sqrt(max(0, 1 - rho * rho)) * shocks[i, 1])
        factor = math.exp(trend * (i + 1) / len(days) + noise)
        target.append((day, context["price"] * factor))
        if context["reference_price"] is not None:
            ref_factor = factor if same_reference else math.exp(beta * trend * (i + 1) / len(days) + ref_noise)
            reference.append((day, context["reference_price"] * ref_factor))
    return target, reference


def quantiles(values):
    q = np.quantile(np.asarray(values, dtype=float), [.1, .5, .9], axis=0)
    return {name: value.tolist() for name, value in zip(("p10", "p50", "p90"), q)}


def simulate_scenarios(*args, **kwargs):
    """单路径明细和离线调用消费同一计算迭代器。"""
    for event in iterate_scenarios(*args, **kwargs):
        if event["type"] == "result":
            return event["data"]
    raise ValueError("情景计算未返回完整结果。")


def iterate_scenarios(context, prices, rule, settings: DcaSettings, *, cost, units,
                       months, seed, assumptions, manual_volatility=None, path_count=200,
                       selected_scenario=None, path_id=None, strategy=None):
    if context["assumed_volume"] is None and settings.investment_mode != "ideal_amount":
        raise ValueError("缺少有效成交量，请先补齐行情再模拟。")
    as_of = date.fromisoformat(context["valuation_date"])
    days = future_dates(as_of, months)
    settings = replace(settings, start_date=as_of + timedelta(days=1), end_date=days[-1])
    opening = DcaOpeningPosition(as_of, Decimal(str(units)), Decimal(str(cost)),
                                 Decimal(str(context["price"])))
    initial_value = float(opening.units * opening.price)
    initial_profit = float(opening.units * opening.price - opening.cost)
    common = {"context": context, "seed": seed, "path_count": path_count, "months": months,
              "opening": {"cost": float(cost), "units": float(units),
                          "market_value": initial_value, "profit": initial_profit,
                          "average_cost": float(cost) / float(units)}, "assumptions": assumptions}
    volumes = dict.fromkeys(days, context["assumed_volume"])
    scenarios = []
    total = path_count * len(SCENARIOS) if path_id is None else 1
    completed = 0
    yield {"type": "progress", "completed": 0, "total": total, "scenario": None, "stage": "准备计算"}
    for si, (key, label, assumption) in enumerate(zip(SCENARIOS, LABELS, assumptions)):
        if selected_scenario is not None and selected_scenario != key:
            continue
        metrics = {key: [] for key in DCA_STRATEGIES}
        curves = {key: [] for key in DCA_STRATEGIES}
        hold_curves, price_curves, errors = [], [], {}
        ids = [path_id] if path_id is not None else range(path_count)
        for pid in ids:
            target, reference = generate_path(context, assumption, months=months, seed=seed, scenario_index=si,
                path_id=pid, manual_volatility=manual_volatility, same_reference=context["symbol"] == settings.reference_symbol)
            active = tuple(k for k in DCA_STRATEGIES if k != "alipay" or not context["reference_error"])
            if strategy is not None:
                active = tuple(k for k in active if k in (strategy, "fixed"))
            outcome = simulate_dca_position([(as_of, context["price"]), *target],
                [*_valid(prices["reference"])[-settings.ma_window:], *reference], settings,
                opening=opening, order_rule=rule, trading_volumes=volumes, strategies=active,
                include_details=path_id is not None)
            if path_id is not None:
                result = next((row for row in outcome["strategies"] if row["strategy"] == strategy), None)
                if result is None or result["status"] != "ok":
                    raise ValueError(context["reference_error"] or (result or {}).get("reason") or "策略不可计算。")
                transactions, equity = result.pop("transactions"), result.pop("equity_curve")
                account_history = result.pop("account_history")
                previous = context["price"]
                bars = []
                for day, close in target:
                    bars.append({"symbol": context["symbol"], "interval": "1d", "bar_time": f"{day} 00:00:00",
                        "open": previous, "high": max(previous, close), "low": min(previous, close),
                        "close": close, "adj_close": close, "volume": context["assumed_volume"], "source": "dca-scenario"})
                    previous = close
                yield {"type": "result", "data": {**common, "scenario": key, "path_id": pid,
                    "price_bars": bars,
                    "details": {**{k: v for k, v in outcome.items() if k != "strategies"},
                        "symbol": context["symbol"], "currency": context["currency"], "currency_source": context["currency_source"],
                        "result": result, "transactions": transactions, "equity_curve": equity, "account_history": account_history}}}
                return
            fixed = next(row for row in outcome["strategies"] if row["strategy"] == "fixed")
            hold = [float(units) * (value - context["price"]) for _, value in target]
            hold_curves.append([0, *hold])
            price_curves.append([context["price"], *(value for _, value in target)])
            for result in outcome["strategies"]:
                name = result["strategy"]
                if result["status"] != "ok":
                    errors[name] = result["reason"]
                    continue
                curve = next(item["points"] for item in outcome["curves"] if item["strategy"] == name)
                curves[name].append([0, *(point["profit"] for point in curve)])
                metrics[name].append({**result, "path_id": pid,
                    "excess_hold": result["profit"] - hold[-1],
                    "excess_fixed": result["profit"] - fixed["profit"]})
            completed += 1
            yield {"type": "progress", "completed": completed, "total": total,
                   "scenario": key, "stage": f"{label} · 路径 {pid + 1}/{path_count}"}
        strategies = []
        for name in DCA_STRATEGIES:
            rows = metrics[name]
            if not rows:
                strategies.append({"strategy": name, "status": "unavailable", "reason": errors.get(name) or context["reference_error"]})
                continue
            fields = ("profit", "return_pct", "total_profit", "total_return_pct", "final_value", "market_value",
                      "cash_balance", "max_drawdown_pct", "pending_units", "unfilled_units", "buy_count", "skip_count",
                      "units", "excess_hold", "excess_fixed", "additional_contributions", "fees", "base_contributions", "supplemental_contributions", "budget_cash")
            stats = {field: quantiles([row[field] for row in rows]) for field in fields}
            representatives = {q: min(rows, key=lambda row: (abs(row["profit"] - stats["profit"][q]), row["path_id"]))["path_id"]
                               for q in ("p10", "p50", "p90")}
            strategies.append({"strategy": name, "status": "ok", "metrics": stats,
                "loss_fraction": sum(row["profit"] < 0 for row in rows) / len(rows),
                "recovery_fraction": sum(row["total_profit"] >= 0 for row in rows) / len(rows),
                "representatives": representatives, "profit_curve": quantiles(curves[name])})
        scenarios.append({"key": key, "label": label, "strategies": strategies,
                          "price_curve": quantiles(price_curves), "hold_profit_curve": quantiles(hold_curves)})
    yield {"type": "progress", "completed": completed, "total": total, "scenario": None, "stage": "汇总收益分布"}
    yield {"type": "result", "data": {**common, "dates": [as_of.isoformat(), *(day.isoformat() for day in days)], "scenarios": scenarios}}
