"""K 线定投对比只读用例。"""
from dataclasses import replace
from datetime import date, timedelta

from strategy_studio.domains.dca.engine import DcaOpeningInput, DcaSettings, DcaStrategy, calculate_dca_details, compare_dca, resolve_base_quantity
from strategy_studio.domains.symbols.buy_order_rules import resolve_buy_order_rule
from strategy_studio.application.use_cases.dca_prices import load_research_prices


def get_dca_comparison(*, symbol: str, settings: DcaSettings, include_curves: bool = False,
                       opening_input: DcaOpeningInput | None = None) -> dict[str, object]:
    symbol, prices = load_research_prices(symbol, settings)
    return {"symbol": symbol, "currency": prices["currency"], "currency_source": prices.get("currency_source", "行情元数据"),
            **compare_dca(prices["target"], prices["reference"], settings,
                          order_rule=resolve_buy_order_rule(symbol, prices["asset_type"]),
                          corporate_actions=prices["corporate_actions"], trading_volumes=prices["volumes"],
                          include_curves=include_curves, opening_input=opening_input)}


def get_dca_details(*, symbol: str, settings: DcaSettings, strategy: DcaStrategy,
                    opening_input: DcaOpeningInput | None = None) -> dict[str, object]:
    symbol, prices = load_research_prices(symbol, settings)
    return {"symbol": symbol, "currency": prices["currency"], "currency_source": prices.get("currency_source", "行情元数据"),
            **calculate_dca_details(prices["target"], prices["reference"], settings, strategy,
                                    order_rule=resolve_buy_order_rule(symbol, prices["asset_type"]),
                                    corporate_actions=prices["corporate_actions"], trading_volumes=prices["volumes"],
                                    opening_input=opening_input)}


def get_dca_mode_comparison(*, symbol: str, settings: DcaSettings,
                            opening_input: DcaOpeningInput | None = None) -> dict[str, object]:
    # 一次读取行情；金额基准按真实费用设置解析一次，再用于两种金额模式。
    symbol, prices = load_research_prices(symbol, settings)
    rule = resolve_buy_order_rule(symbol, prices["asset_type"])
    common = dict(order_rule=rule, corporate_actions=prices["corporate_actions"], trading_volumes=prices["volumes"], opening_input=opening_input)
    amount = compare_dca(prices["target"], prices["reference"], replace(settings, investment_mode="amount"), **common)
    base_amount = amount["parameters"]["base_amount"]
    if base_amount is None or amount["quantity_reference"] is None:
        raise ValueError("区间没有可用于解析金额基准的行情。")
    quantity = resolve_base_quantity(replace(settings, investment_mode="quantity"), rule)
    shares = compare_dca(prices["target"], prices["reference"], replace(settings,
        investment_mode="quantity", base_quantity=quantity), **common)
    # 保留自动基准的校准日，不能因将已解析金额传回而新增首日买入。
    start = settings.start_date
    if shares["quantity_reference"]["calibration_only"]:
        start = max(start, date.fromisoformat(shares["quantity_reference"]["price_date"]) + timedelta(days=1))
        if start > settings.end_date:
            raise ValueError("缺少起点前价格时，三模式对照至少需要校准日之后的行情。")
        amount = compare_dca(prices["target"], prices["reference"], replace(settings, start_date=start,
            investment_mode="amount", base_amount=base_amount), **common)
    ideal = compare_dca(prices["target"], prices["reference"], replace(settings, start_date=start,
        investment_mode="ideal_amount", base_amount=base_amount), **common)
    impacts = []
    for actual, theoretical in zip(amount["strategies"], ideal["strategies"]):
        valid = actual["status"] == theoretical["status"] == "ok"
        impacts.append({"strategy": actual["strategy"], **{f"{field}_difference": theoretical[field] - actual[field] if valid else None
            for field in ("profit", "return_pct", "invested_amount", "cash_balance", "units", "buy_count")}})
    return {"symbol": symbol, "currency": prices["currency"], "base_amount": base_amount, "base_quantity": quantity,
        "quantity_anchor_amount": quantity * shares["quantity_reference"]["price"], "effective_start_date": start.isoformat(),
        "modes": [{"symbol": symbol, "currency": prices["currency"], "currency_source": prices.get("currency_source", "行情元数据"), **row}
                  for row in (amount, ideal, shares)], "execution_impacts": impacts}
