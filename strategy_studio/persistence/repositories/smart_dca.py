"""定投区间和均线预热数据读取，完整区间不使用 bars 接口条数上限。"""

from datetime import date, datetime, time, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from strategy_studio.domains.dca.engine import DcaSettings
from strategy_studio.domains.symbols.quote_currency import resolve_quote_currency
from strategy_studio.persistence.models import MarketDataBar, MarketDataCorporateAction
from strategy_studio.persistence.repositories.market_data import get_active_market_data_series_for_symbol


def load_dca_rolling_prices(session: Session, symbol: str, parameters: dict) -> tuple[DcaSettings, dict]:
    """完整本地历史，不使用图表条数限制，也不读取今天以后的模拟价格。"""
    series = get_active_market_data_series_for_symbol(session, symbol=symbol, interval="1d")
    if series is None:
        raise ValueError("当前标的没有本地日线，请先同步行情。")
    first = session.execute(select(func.min(MarketDataBar.bar_time)).where(
        MarketDataBar.series_id == series.id,
        MarketDataBar.bar_time <= datetime.combine(date.today(), time.max),
    )).scalar_one_or_none()
    if first is None:
        raise ValueError("当前标的没有本地历史日线。")
    settings = DcaSettings(start_date=first.date(), end_date=date.today(), **parameters)
    return settings, load_dca_prices(session, symbol, settings)


def load_dca_scenario_prices(session: Session, symbol: str, reference_symbol: str, ma_window: int) -> dict[str, object]:
    series = get_active_market_data_series_for_symbol(session, symbol=symbol, interval="1d")
    if series is None:
        raise ValueError("当前标的没有本地日线，请先同步行情。")
    latest = session.execute(select(MarketDataBar.bar_time).where(
        MarketDataBar.series_id == series.id, MarketDataBar.close > 0,
        MarketDataBar.bar_time <= datetime.combine(date.today(), time.max),
    ).order_by(MarketDataBar.bar_time.desc()).limit(1)).scalar_one_or_none()
    if latest is None:
        raise ValueError("当前标的没有有效收盘价。")
    settings = DcaSettings(start_date=latest.date() - timedelta(days=3 * 366), end_date=latest.date(),
                           reference_symbol=reference_symbol, ma_window=ma_window)
    prices = load_dca_prices(session, symbol, settings)
    adjusted = session.execute(select(MarketDataBar.bar_time, MarketDataBar.adj_close).where(
        MarketDataBar.series_id == series.id, MarketDataBar.bar_time <= latest,
        MarketDataBar.adj_close > 0,
    ).order_by(MarketDataBar.bar_time.desc()).limit(254)).all()
    prices["adjusted"] = [(row.bar_time.date(), float(row.adj_close)) for row in reversed(adjusted)]
    return prices


def load_dca_prices(session: Session, symbol: str, settings: DcaSettings) -> dict[str, object]:
    result: dict[str, object] = {"target": [], "reference": [], "currency": "", "asset_type": "equity",
                                "corporate_actions": [], "volumes": {}}
    for current_symbol in dict.fromkeys((symbol, settings.reference_symbol)):
        series = get_active_market_data_series_for_symbol(session, symbol=current_symbol, interval="1d")
        if series is None:
            continue
        start = datetime.combine(settings.start_date, time.min)
        end = datetime.combine(settings.end_date, time.max)
        statement = select(MarketDataBar.bar_time, MarketDataBar.close, MarketDataBar.adj_close,
                           MarketDataBar.volume).where(MarketDataBar.series_id == series.id)
        warmup = settings.ma_window if current_symbol == settings.reference_symbol else 1
        preceding = session.execute(statement.where(MarketDataBar.bar_time < start)
                                    .order_by(MarketDataBar.bar_time.desc()).limit(warmup)).all()
        window = session.execute(statement.where(MarketDataBar.bar_time >= start, MarketDataBar.bar_time <= end)
                                 .order_by(MarketDataBar.bar_time)).all()
        rows = [*reversed(preceding), *window]
        if current_symbol == symbol:
            # Yahoo Close 已按拆股调整；委托须还原当时股价，不能用低价复权股数绕过资金门槛。
            # 查询全序列拆股（包括可视期之后），只用于撤销数据单位调整，不参与策略判断。
            actions = session.execute(select(MarketDataCorporateAction.effective_time,
                                              MarketDataCorporateAction.action_type,
                                              MarketDataCorporateAction.action_value)
                .where(MarketDataCorporateAction.series_id == series.id)
                .order_by(MarketDataCorporateAction.effective_time)).all()
            restored, restored_actions = restore_yahoo_execution_prices(
                [(row.bar_time.date(), row.close) for row in rows],
                [(row.effective_time.date(), row.action_type, row.action_value) for row in actions])
            volumes = restore_yahoo_trading_volumes([(row.bar_time.date(), row.volume) for row in rows],
                [(row.effective_time.date(), row.action_type, row.action_value) for row in actions])
            currency, currency_source = resolve_quote_currency(symbol, series.currency, series.instrument.asset_type)
            result.update(target=restored, currency=currency, currency_source=currency_source, asset_type=series.instrument.asset_type,
                          corporate_actions=restored_actions,
                          volumes=volumes)
        if current_symbol == settings.reference_symbol:
            result["reference"] = [(row.bar_time.date(), row.adj_close) for row in rows]
    return result


def restore_yahoo_execution_prices(rows, actions):
    """撤销 Yahoo Close / 每股股息的后续拆股调整；拆股日使用拆股后股价。"""
    factors = _split_factors({day for day, _ in rows} | {day for day, kind, _ in actions if kind == "dividend"}, actions)
    prices = [(day, float(Decimal(str(value)) * factors[day]) if value is not None else None) for day, value in rows]
    restored_actions = [(day, kind, float(Decimal(str(value)) * factors[day]) if kind == "dividend" else value)
                        for day, kind, value in actions]
    return prices, restored_actions


def restore_yahoo_trading_volumes(rows, actions):
    """成交量与价格按互逆拆股因子还原，保证参与率与当时股数单位一致。"""
    factors = _split_factors({day for day, _ in rows}, actions)
    return {day: int(Decimal(str(value)) / factors[day]) if value is not None else None for day, value in rows}


def _split_factors(dates, actions):
    splits = sorted((day, Decimal(str(value))) for day, kind, value in actions if kind == "split")
    if any(not value.is_finite() or value <= 0 for _, value in splits):
        raise ValueError("拆股数据无效，无法还原成交股价。")
    dates = sorted(dates, reverse=True)
    factor, cursor, factors = Decimal(1), len(splits) - 1, {}
    for day in dates:
        while cursor >= 0 and splits[cursor][0] > day:
            factor *= splits[cursor][1]
            cursor -= 1
        factors[day] = factor
    return factors
