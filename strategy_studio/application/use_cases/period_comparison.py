"""当前合约与选定基准在同一起止日的复权持有收益。"""

from datetime import date

from strategy_studio.core.period_returns import period_return
from strategy_studio.persistence.repositories.market_data import get_daily_period_endpoints
from strategy_studio.persistence.session import managed_session


def get_period_comparison(
    *, symbol: str, start_date: date, end_date: date, benchmark_symbol: str = "510300.SS",
) -> dict[str, object]:
    symbol, benchmark_symbol = symbol.strip().upper(), benchmark_symbol.strip().upper()
    if not symbol or not benchmark_symbol:
        raise ValueError("合约和基准代码不能为空。")
    if start_date > end_date:
        raise ValueError("区间开始日期不能晚于结束日期。")
    with managed_session() as session:
        endpoints = get_daily_period_endpoints(session, symbol=symbol, start_date=start_date, end_date=end_date)
        asset = period_return(symbol, endpoints)
        benchmark = period_return(benchmark_symbol, [])
        if asset["status"] == "ok":
            dates = (endpoints[0][0], endpoints[-1][0])
            benchmark_endpoints = endpoints if symbol == benchmark_symbol else get_daily_period_endpoints(
                session, symbol=benchmark_symbol, start_date=dates[0], end_date=dates[1],
            )
            benchmark = period_return(benchmark_symbol, benchmark_endpoints, required_dates=dates)
        else:
            benchmark["reason"] = "当前合约缺少有效区间价格，无法确定同期基准。"
    comparable = asset["status"] == benchmark["status"] == "ok"
    return {
        "symbol": symbol, "benchmark_symbol": benchmark_symbol,
        "start_date": start_date.isoformat(), "end_date": end_date.isoformat(),
        "asset": asset, "benchmark": benchmark,
        "excess_return_pp": float(asset["return_pct"]) - float(benchmark["return_pct"]) if comparable else None,
        "reason": None if comparable else asset["reason"] or benchmark["reason"],
    }
