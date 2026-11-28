"""整池定投：复用单标的引擎，持久化输入快照供按需明细使用。"""
from dataclasses import asdict
from datetime import date
from hashlib import sha256
import json
from functools import cmp_to_key
from strategy_studio.application.use_cases.symbols import fetch_symbol_pool_detail
from strategy_studio.application.use_cases import dca_rolling
from strategy_studio.application.use_cases.dca_prices import load_research_prices
from strategy_studio.domains.dca.engine import DcaSettings, compare_dca, calculate_dca_details
from strategy_studio.domains.symbols.buy_order_rules import resolve_buy_order_rule, BuyOrderRule
from strategy_studio.persistence.repositories import dca_pools as repo


def list_jobs(mode):
    return repo.list_jobs(mode)


def get_job(job_id):
    return repo.get_job(job_id)


def delete_job(job_id):
    return repo.delete_job(job_id)


def cancel_job(job_id):
    repo.cancel_job(job_id)
    return repo.get_job(job_id)


def retry_job(job_id):
    repo.retry_job(job_id)
    return repo.get_job(job_id)

HISTORY_VERSION = "pool-history-v1"
HISTORY_ACCOUNT_FIELDS = ("average_cost", "break_even_price", "max_single_contribution", "max_monthly_contribution",
                          "average_invested_amount", "funding_days", "max_loss_amount", "max_loss_pct",
                          "longest_loss_days", "current_loss_days", "first_recovery_days")
HISTORY_RESULT_FIELDS = ("base_contributions", "market_value", "cash_balance", "purchase_amount", "fees",
                         "dividend_income", "units", "position_pct", "contribution_count", "skip_count",
                         "excess_profit", "excess_return_pp", "net_contribution_vs_fixed")
ROLLING_DETAIL_FIELDS = {
    "paired_outperform_rate_pct": ("paired", "outperform_rate_pct"),
    "paired_median_return_gap_pp": ("paired", "median_return_gap_pp"),
    "paired_sample_count": ("paired", "sample_count"),
    "drawdown_p50": ("risk", "max_drawdown_pct", "p50"),
    "drawdown_p90": ("risk", "max_drawdown_pct", "p90"),
    "drawdown_maximum": ("risk", "max_drawdown_pct", "maximum"),
    "loss_days_p50": ("risk", "longest_loss_days", "p50"),
    "loss_days_p90": ("risk", "longest_loss_days", "p90"),
    "unrecovered_rate_pct": ("risk", "unrecovered_rate_pct"),
    "mean_profit_time_pct": ("time_exposure", "profit_time_pct", "mean"),
}
SORT_FIELDS = {"symbol", "data_start_date", "status", "return_pct", "invested_amount", "final_value", "profit", "buy_count",
               "highest_return", "lowest_return", "max_drawdown", "win_rate_pct", "sample_count",
               "median_return_pct", "p10_return_pct", "p90_return_pct", "best_return_pct", "worst_return_pct",
               "supplemental_contributions", "xirr_pct", "profit_time_pct", "win_count", "flat_count", "loss_count",
               "first_90_months", "first_all_win_months", "sustained_all_win_months",
               "return_retreat_pp", "eligible_count", "unavailable_count",
               *HISTORY_ACCOUNT_FIELDS, *HISTORY_RESULT_FIELDS, *ROLLING_DETAIL_FIELDS}
TIME_FIELDS = ("observed_days", "profit_days", "flat_days", "loss_days", "profit_time_pct", "flat_time_pct", "loss_time_pct")
STATUS_SORT_ORDER = {status: index for index, status in enumerate(("pending", "running", "succeeded", "insufficient", "failed", "cancelled"))}


def create_job(pool_key, mode, parameters):
    pool = fetch_symbol_pool_detail(pool_key)
    return repo.get_job(repo.create_job(pool, mode, parameters))


def history_settings(parameters):
    return DcaSettings(**{**parameters, "start_date": date.fromisoformat(parameters["start_date"]),
                          "end_date": date.fromisoformat(parameters["end_date"])})


def history_calculation(symbol, parameters):
    settings = history_settings(parameters)
    symbol, prices = load_research_prices(symbol, settings)
    rule = resolve_buy_order_rule(symbol, prices["asset_type"])
    # 日期与映射键显式编码，避免 JSONB 丢失原始行情输入。
    snapshot = {**prices, "volumes": [[str(day), value] for day, value in prices["volumes"].items()], "rule": asdict(rule)}
    snapshot = json.loads(json.dumps(snapshot, default=str, allow_nan=False))
    result = {"symbol": symbol, "currency": prices["currency"], "model_version": HISTORY_VERSION,
        "fingerprint": sha256(json.dumps({"prices": snapshot, "parameters": parameters, "model": HISTORY_VERSION}, sort_keys=True).encode()).hexdigest(),
        **compare_dca(prices["target"], prices["reference"], settings, order_rule=rule,
                      corporate_actions=prices["corporate_actions"], trading_volumes=prices["volumes"])}
    return result, snapshot


def detail(job_id, symbol, strategy):
    mode, parameters, result, snapshot = repo.read_detail(job_id, symbol)
    if result is None:
        raise ValueError("该股票尚无计算结果。")
    if mode == "rolling":
        return result
    if result.get("model_version") != HISTORY_VERSION:
        raise ValueError("算法版本已变化，请重新计算后查看明细。")
    prices = dict(snapshot)
    for key in ("target", "reference", "corporate_actions"):
        prices[key] = [(date.fromisoformat(row[0]), *row[1:]) for row in prices[key]]
    prices["volumes"] = {date.fromisoformat(day): value for day, value in prices["volumes"]}
    return {"symbol": symbol, "currency": result["currency"],
        **calculate_dca_details(prices["target"], prices["reference"], history_settings(parameters), strategy,
            order_rule=BuyOrderRule(**snapshot["rule"]), corporate_actions=prices["corporate_actions"], trading_volumes=prices["volumes"])}


def project_item(item, mode, strategy, months):
    result = item.pop("result") or {}
    row = {**item, "currency": result.get("currency", ""), "data_start_date": result.get("data_start_date"),
           "data_end_date": result.get("valuation_date") or result.get("data_end_date"),
           "fingerprint": result.get("fingerprint"), "model_version": result.get("model_version")}
    if mode == "history":
        metric = next((r for r in result.get("strategies", []) if r["strategy"] == strategy), {})
        row.update({key: metric.get(key) for key in ("invested_amount", "final_value", "profit", "return_pct", "buy_count",
                                                   "supplemental_contributions", "xirr_pct", "xirr_reason", *HISTORY_RESULT_FIELDS)})
        performance = metric.get("performance_summary") or {}
        for key in ("highest_return", "lowest_return"):
            point = performance.get(key) or {}
            row[key] = point.get("return_pct")
            row[key + "_point"] = {field: point.get(field) for field in ("return_pct", "profit", "date", "invested_amount")} if point else None
        row["max_drawdown"] = (performance.get("max_drawdown") or {}).get("drawdown_pct")
        if metric.get("max_drawdown_pct") is not None:
            row["max_drawdown"] = metric["max_drawdown_pct"]
        peak, terminal = row["highest_return"], row["return_pct"]
        row["return_retreat_pp"] = max(0, peak - terminal) if peak is not None and terminal is not None else None
        account = metric.get("account_metrics") or {}
        row.update({key: account.get(key) for key in HISTORY_ACCOUNT_FIELDS})
        row.update({key: account.get(key) for key in ("has_loss", "first_recovery_date", "sustained_recovery_date")})
        row["profit_time_pct"] = account.get("profit_time_pct")
        row["time_breakdown"] = {key: account.get(key) for key in TIME_FIELDS} if account else None
        available = metric.get("status") == "ok"
        reason = metric.get("reason") or "区间内没有有效定投交易。"
    else:
        duration = next((r for r in result.get("duration_rows", []) if r["months"] == months), {})
        metric = next((r for r in duration.get("strategies", []) if r["strategy"] == strategy), {})
        row.update({key: metric.get(key) for key in ("sample_count", "win_rate_pct", "median_return_pct", "p10_return_pct",
                   "p90_return_pct", "best_return_pct", "worst_return_pct", "win_count", "flat_count", "loss_count",
                   "eligible_count", "unavailable_count")})
        for key, path in ROLLING_DETAIL_FIELDS.items():
            value = metric
            for part in path:
                value = value.get(part) if isinstance(value, dict) else None
            row[key] = value
        exposure = metric.get("time_exposure") or {}
        row["mean_time_breakdown"] = {key: (exposure.get(key) or {}).get("mean") for key in TIME_FIELDS} if exposure else None
        threshold = next((r for r in result.get("strategies", []) if r["strategy"] == strategy), {})
        row.update({key: threshold.get(key) for key in ("first_90_months", "first_all_win_months", "sustained_all_win_months")})
        available = bool(metric.get("sample_count"))
        reason = f"没有持满 {months} 个月的有效样本。"
    if row["status"] == "succeeded" and not available:
        row.update(status="insufficient", reason=reason)
    return row


def results(job_id, strategy="fixed", months=24, page=1, page_size=20, query="", currency="", status="", sort=None, descending=True):
    job = repo.get_job(job_id)
    sort = sort or ("return_pct" if job["mode"] == "history" else "win_rate_pct")
    if sort not in SORT_FIELDS:
        raise ValueError("不支持的排序字段。")
    rows = [project_item(item, job["mode"], strategy, months) for item in repo.read_items(job_id)]
    currencies = sorted({row["currency"] for row in rows if row["currency"]})
    counts = {key: sum(row["status"] == key for row in rows) for key in ("succeeded", "failed", "insufficient", "pending", "running", "cancelled")}
    rows = [row for row in rows if (not query or query.casefold() in (row["symbol"] + row["name"]).casefold())
            and (not currency or row["currency"] == currency) and (not status or row["status"] == status)]
    def compare(a, b):
        for key in ([sort, "median_return_pct"] if sort == "win_rate_pct" else [sort]):
            x, y = a.get(key), b.get(key)
            if key == "status":
                x, y = STATUS_SORT_ORDER.get(x), STATUS_SORT_ORDER.get(y)
            elif key == "data_start_date":
                x, y = x or None, y or None
            if x is None or y is None:
                if x is not y:
                    return 1 if x is None else -1
            elif x != y:
                return (-1 if x > y else 1) * (1 if descending else -1)
        return (a["symbol"] > b["symbol"]) - (a["symbol"] < b["symbol"])
    rows.sort(key=cmp_to_key(compare))
    return {"items": rows[(page - 1) * page_size:page * page_size], "total": len(rows), "currencies": currencies, "counts": counts}
