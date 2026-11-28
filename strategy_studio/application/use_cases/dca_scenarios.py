"""情景模拟只读用例；每次请求校验行情快照，不保存用户持仓。"""
from datetime import date

from strategy_studio.domains.dca.scenarios import scenario_context, iterate_scenarios
from strategy_studio.domains.dca.engine import DcaSettings
from strategy_studio.domains.symbols.buy_order_rules import resolve_buy_order_rule
from strategy_studio.persistence.repositories.smart_dca import load_dca_scenario_prices
from strategy_studio.persistence.session import open_session


def _context(symbol, reference_symbol, ma_window):
    symbol, reference_symbol = symbol.strip().upper(), reference_symbol.strip().upper()
    # 复用算法参数校验，避免不同入口对代码和均线窗口采用不同规则。
    DcaSettings(start_date=date.today(), end_date=date.today(), reference_symbol=reference_symbol, ma_window=ma_window)
    if not symbol:
        raise ValueError("请选择持仓标的。")
    with open_session() as session:
        prices = load_dca_scenario_prices(session, symbol, reference_symbol, ma_window)
    rule = resolve_buy_order_rule(symbol, prices["asset_type"])
    context = scenario_context(symbol, prices, rule, ma_window)
    return context, prices, rule


def get_dca_scenario_context(*, symbol, reference_symbol="510300.SS", ma_window=250):
    return _context(symbol, reference_symbol, ma_window)[0]


def get_dca_scenarios(**kwargs):
    for event in stream_dca_scenarios(**kwargs):
        if event["type"] == "result":
            return event["data"]
    raise ValueError("情景计算未返回完整结果。")


def stream_dca_scenarios(*, symbol, fingerprint, model_version, cost, units, months, seed,
                      manual_volatility, assumptions, parameters, scenario=None, path_id=None, strategy=None):
    context, prices, rule = _context(symbol, parameters["reference_symbol"], parameters["ma_window"])
    if context["fingerprint"] != fingerprint or context["model_version"] != model_version:
        raise ValueError("行情快照或模型已变化，请刷新估值并重新开始情景模拟。")
    settings = DcaSettings(start_date=date.today(), end_date=date.today(), **parameters)
    return iterate_scenarios(context, prices, rule, settings, cost=cost, units=units,
        months=months, seed=seed, assumptions=assumptions, manual_volatility=manual_volatility,
        selected_scenario=scenario, path_id=path_id, strategy=strategy)
