"""指标用例：backfill / check。

把 ``strategy_studio.domains.indicators.service`` 的"单标的回填 + 覆
盖检查"提到 use_case 层；CLI / API 共用同一份契约。
"""

from __future__ import annotations

from strategy_studio.domains.indicators.service import (
    backfill_indicators_for_symbol,
    check_indicators_for_symbol,
)


__all__ = [
    "backfill_indicators",
    "check_indicators",
]


def backfill_indicators(
    *,
    symbol: str,
    interval: str,
    indicator_keys: list[str] | None,
    provider_key: str | None,
    adjustment_kind: str | None,
) -> dict[str, object]:
    return backfill_indicators_for_symbol(
        symbol=symbol,
        interval=interval,
        indicator_keys=indicator_keys,
        provider_key=provider_key,
        adjustment_kind=adjustment_kind,
    )


def check_indicators(
    *,
    symbol: str,
    interval: str,
    indicator_keys: list[str] | None,
    provider_key: str | None,
    adjustment_kind: str | None,
) -> dict[str, object]:
    return check_indicators_for_symbol(
        symbol=symbol,
        interval=interval,
        indicator_keys=indicator_keys,
        provider_key=provider_key,
        adjustment_kind=adjustment_kind,
    )
