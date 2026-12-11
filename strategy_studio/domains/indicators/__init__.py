"""技术指标域。

- :mod:`.catalog`：指标定义与参数归一化（被计算与服务共享）。
- :mod:`.calculator`：核心指标计算逻辑（复用 Yahoo 行情 K 线）。
- :mod:`.service`：业务服务层（计算 / 入库 / 查询 / 重算）。

计算与目录可被 :mod:`strategy_studio.persistence.repositories.indicators`、
:mod:`strategy_studio.domains.backtests` 等跨域代码引用；
服务层只被 HTTP 层 (:mod:`strategy_studio.api`) 调用。

为兼容旧 ``strategy_studio.indicators`` 路径下的 ``from ... import X`` 用法，
``__init__`` 把常用符号再导出一次。
"""

from strategy_studio.domains.indicators.catalog import (
    DEFAULT_INDICATOR_KEYS,
    IndicatorDefinition,
    IndicatorLayer,
    get_indicator_definition,
    list_indicator_definitions,
    list_persisted_indicator_parameters,
    normalize_indicator_parameters,
    parameter_hash,
)

__all__ = [
    "DEFAULT_INDICATOR_KEYS",
    "IndicatorDefinition",
    "IndicatorLayer",
    "calculate_indicator_frame",
    "get_indicator_definition",
    "list_indicator_definitions",
    "list_persisted_indicator_parameters",
    "normalize_indicator_parameters",
    "parameter_hash",
]


def __getattr__(name: str):
    if name == "calculate_indicator_frame":
        from strategy_studio.domains.indicators.calculator import calculate_indicator_frame

        return calculate_indicator_frame
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
