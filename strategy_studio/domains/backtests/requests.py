from __future__ import annotations

"""回测请求模型与轻量参数规则。"""

from dataclasses import dataclass

from strategy_studio.domains.market_data.adapters.yahoo import INTRADAY_INTERVALS
from strategy_studio.domains.signals.definitions import SIGNAL_DEFINITIONS


SUPPORTED_BACKTEST_INTERVALS = frozenset({"1d", *INTRADAY_INTERVALS})


def resolve_signal_trade_event_types(
    signal_key: str | None,
    *,
    entry_event_types: list[str] | None,
    exit_event_types: list[str] | None,
) -> tuple[list[str], list[str]]:
    """将未填写的信号买卖事件解析为定义里的默认买/卖事件。"""

    if entry_event_types is not None or exit_event_types is not None:
        return list(entry_event_types or []), list(exit_event_types or [])
    normalized = str(signal_key or "").strip().lower()
    try:
        events = list(SIGNAL_DEFINITIONS[normalized].event_types)
    except KeyError as exc:
        raise ValueError(f"不支持的行情信号：{signal_key}") from exc
    if len(events) >= 2:
        return [events[0]], [events[1]]
    if len(events) == 1:
        return [events[0]], []
    return [], []


@dataclass(frozen=True)
class BacktestRequest:
    symbol: str
    interval: str | None = None
    backtest_mode: str = "strategy"
    strategy_kind: str | None = None
    signal_key: str | None = None
    signal_parameters: dict[str, object] | None = None
    entry_event_types: list[str] | None = None
    exit_event_types: list[str] | None = None
    market_data_provider: str | None = None
    market_data_adjustment_kind: str | None = None
    validation_start: str | None = None
    validation_end: str | None = None
    lookback_days: int | None = None
    validation_ratio: float | None = None
    execution_profile: str | None = None
    commission_bps: float | None = None
    slippage_bps: float | None = None
    max_position_ratio: float | None = None
    stop_loss_pct: float | None = None
    cooldown_bars: int | None = None
    benchmark: str | None = None
    # 报告里自动跑的对照基准 key 列表；缺省 / None / 空 表示走默认值 3 组。
    benchmarks: tuple[str, ...] | None = None
    left_side_policy: str | None = None
    force_exit_loss_pct: float | None = None
    position_sizing_kind: str | None = None
    risk_per_trade_pct: float | None = None
    jobs: int | None = None
    template_id: int | None = None
    template_snapshot: dict[str, object] | None = None
    parameter_space: dict[str, object] | None = None
    task_run_key: str | None = None
    task_run_item_id: int | None = None


def validate_backtest_interval(interval: str | None) -> str:
    normalized_interval = (interval or "1d").strip().lower() or "1d"
    if normalized_interval not in SUPPORTED_BACKTEST_INTERVALS:
        supported = ", ".join(sorted(SUPPORTED_BACKTEST_INTERVALS))
        raise ValueError(f"不支持的回测周期: {normalized_interval}。当前支持: {supported}")
    return normalized_interval
