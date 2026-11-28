"""信号切片用例：选项 / 搜索 / equity / trades 端点。"""

from __future__ import annotations

from strategy_studio.domains.signals.query_api import (
    fetch_signal_segment_equity as _domain_fetch_equity,
)
from strategy_studio.domains.signals.query_api import (
    fetch_signal_segment_options as _domain_fetch_options,
)
from strategy_studio.domains.signals.query_api import (
    fetch_signal_segment_search as _domain_fetch_search,
)
from strategy_studio.domains.signals.query_api import (
    fetch_signal_segment_trades as _domain_fetch_trades,
)


__all__ = [
    "fetch_signal_segment_options",
    "fetch_signal_segment_search",
    "fetch_signal_segment_equity",
    "fetch_signal_segment_trades",
]


def fetch_signal_segment_options() -> dict[str, object]:
    """拉取信号切片过滤选项（kind / market 等下拉元数据）。"""

    return _domain_fetch_options()


def fetch_signal_segment_search(**kwargs: object) -> dict[str, object]:
    """按筛选条件分页拉信号切片。"""

    return _domain_fetch_search(dict(kwargs))


def fetch_signal_segment_equity(**kwargs: object) -> dict[str, object]:
    """拉取指定信号切片对应的 equity 曲线。"""

    return _domain_fetch_equity(dict(kwargs))


def fetch_signal_segment_trades(**kwargs: object) -> dict[str, object]:
    """拉取指定信号切片对应的交易记录。"""

    return _domain_fetch_trades(dict(kwargs))
