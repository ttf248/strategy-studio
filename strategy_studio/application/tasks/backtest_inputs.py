"""回测样本、时间窗口、信号事件与行情准备。"""
from __future__ import annotations

from datetime import date
from sqlalchemy import select
from strategy_studio.application.tasks.models import (
    SignalBacktestTaskConfig,
    SymbolPoolSignalBacktestTaskConfig,
)
from strategy_studio.domains.market_data.sync import enqueue_market_data_sync
from strategy_studio.persistence.repositories.symbol_pools import (
    list_symbol_pool_keys,
    list_symbol_pool_members_as_specs,
)
from strategy_studio.domains.watermarks.service import (
    MARKET_DATA_PIPELINE_PROCESS_KEY,
    list_already_processed_entities,
)
from strategy_studio.domains.signals.calculation import get_signal_definition
from strategy_studio.persistence.models import DataProvider, Instrument, MarketDataBar, MarketDataSeries
from strategy_studio.persistence.session import managed_session

def _resolve_signal_trade_event_types(
    signal_key: str,
    *,
    entry_event_types: list[str] | None,
    exit_event_types: list[str] | None,
) -> tuple[list[str], list[str]]:
    """解析信号回测默认买卖事件。

    YAML/API 未填写 entry/exit 时，使用信号定义中的默认事件顺序：
    第一个事件作为入场，第二个事件作为出场。显式传空数组时保留空数组，
    便于做“只验证数据和信号、不交易”的空仓基线。
    """

    if entry_event_types is not None or exit_event_types is not None:
        return list(entry_event_types or []), list(exit_event_types or [])
    events = list(get_signal_definition(signal_key).event_types)
    if len(events) >= 2:
        return [events[0]], [events[1]]
    if len(events) == 1:
        return [events[0]], []
    return [], []

def _pool_symbols_missing_klines(specs, interval: str) -> list[str]:
    """返回库内没有 K 线的 symbol；供内存通道判断是否仍要触发 Yahoo 下载。

    该判断只用于辅助日志：是否真正走 Yahoo pipeline 走
    :func:`_pool_download_done_today`，与本函数无关；保留它只是为了在
    触发下载后给用户一个"补哪些"的预期。
    """

    symbols = [str(spec.symbol).upper() for spec in specs if str(spec.symbol).strip()]
    if not symbols:
        return []
    with managed_session() as session:
        rows = session.execute(
            select(Instrument.symbol)
            .join(MarketDataSeries, MarketDataSeries.instrument_id == Instrument.id)
            .join(DataProvider, MarketDataSeries.provider_id == DataProvider.id)
            .join(MarketDataBar, MarketDataBar.series_id == MarketDataSeries.id)
            .where(DataProvider.provider_key == "yahoo")
            .where(MarketDataSeries.interval == interval)
            .where(MarketDataSeries.adjustment_kind == "raw")
            .where(Instrument.symbol.in_(symbols))
            .group_by(Instrument.symbol)
        ).all()
    present = {str(row.symbol).upper() for row in rows}
    return [symbol for symbol in symbols if symbol not in present]

def _pool_download_done_today(specs) -> bool:
    """判断合约池是否今天已经走完 Yahoo pipeline 全部 symbol。

    走的是 :data:`MARKET_DATA_PIPELINE_PROCESS_KEY` 这条 process key 的水位
    服务：只有当池里 **所有** symbol 在当前业务日期都登记了成功水位，
    才认为今天已经下载完。否则需要走一次完整 Yahoo pipeline，
    pipeline 内部会按 symbol 维度跳过已处理的、只补缺失的。
    """

    symbols = [str(spec.symbol).upper() for spec in specs if str(spec.symbol).strip()]
    if not symbols:
        return True
    with managed_session() as session:
        processed = list_already_processed_entities(
            session,
            domain="market_data",
            process_key=MARKET_DATA_PIPELINE_PROCESS_KEY,
            entity_keys=symbols,
        )
    return {s for s in symbols if s} <= processed

def _enqueue_single_symbol_download(
    task: SignalBacktestTaskConfig,
    *,
    run_key: str,
    task_run_item_id: int,
) -> int:
    """单合约版本的 Yahoo pipeline 触发；目前不再使用，保留以备用户后续
    期望在 signal_backtest 里直接触发下载时复用。"""

    payload = enqueue_market_data_sync(
        symbol=task.symbol,
        symbol_set=None,
        market=None,
        interval="all",
        proxy=None,
        period=None,
        provider="yahoo",
        mode="pipeline",
        force=False,
        requested_via="cli-task",
        requested_by="cli",
        task_run_key=run_key,
        task_run_item_id=task_run_item_id,
    )
    job_id = int(payload["ingestion_job_id"])
    return job_id


def _load_symbol_pool_specs(task: SymbolPoolSignalBacktestTaskConfig):
    with managed_session() as session:
        specs = list_symbol_pool_members_as_specs(session, task.symbol_pool, limit=task.max_symbols)
        if specs:
            return specs
        available_keys = list_symbol_pool_keys(session)
    raise RuntimeError(f"未知或空合约池：{task.symbol_pool}，可选：{', '.join(available_keys)}")

def _build_rolling_windows(
    *,
    years_total: int,
    window_years: int,
    step_years: int,
    end_date_text: str | None,
) -> list[dict[str, str]]:
    end_date = date.fromisoformat(end_date_text) if end_date_text else date.today()
    first_window_end = _shift_years(end_date, -(years_total - window_years))
    windows: list[dict[str, str]] = []
    current_end = first_window_end
    while current_end <= end_date:
        current_start = _shift_years(current_end, -window_years)
        windows.append(
            {
                "start": current_start.isoformat(),
                "end": current_end.isoformat(),
                "label": f"{current_start.isoformat()}~{current_end.isoformat()}",
            }
        )
        if current_end == end_date:
            break
        next_end = _shift_years(current_end, step_years)
        current_end = min(next_end, end_date)
    return windows

def _shift_years(value: date, years: int) -> date:
    try:
        return value.replace(year=value.year + years)
    except ValueError:
        return value.replace(year=value.year + years, month=2, day=28)

def _enqueue_pool_download(task: SymbolPoolSignalBacktestTaskConfig, *, run_key: str, task_run_item_id: int) -> int:
    payload = enqueue_market_data_sync(
        symbol=None,
        symbol_set=task.symbol_pool,
        market=None,
        interval="all",
        proxy=None,
        period=None,
        provider="yahoo",
        mode="pipeline",
        force=task.force_download,
        limit=task.download_limit or task.max_symbols,
        requested_via="cli-task",
        requested_by="cli",
        task_run_key=run_key,
        task_run_item_id=task_run_item_id,
    )
    job_id = int(payload["ingestion_job_id"])
    return job_id
