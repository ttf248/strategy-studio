from __future__ import annotations

"""策略能力服务。"""

from strategy_studio.core.cache import TTLCache
from strategy_studio.core.strategy.registry import get_strategy_spec, strategy_choices


# 前端当前只开放这三种回测周期；分钟策略在注册表里是更宽的 intraday family，
# 但回测工作台和模板体系目前只运营 15m / 1m 两档，因此这里显式收窄给 UI。
UI_SUPPORTED_INTERVALS = ("1d", "15m", "1m")
UI_INTERVAL_DISPLAY_ORDER = ("1d", "15m", "1m")
UI_INTERVAL_DEFAULT_ORDER = ("15m", "1d", "1m")


# 子任务 3：策略能力列表是"启动后基本不变"的静态数据；缓存 60 秒既吸收
# 高频轮询，又允许热更新新策略时不必重启后端。
_strategy_capabilities_cache = TTLCache(default_ttl_seconds=60.0)


def _normalize_ui_supported_intervals(supported_intervals: tuple[str, ...] | None) -> list[str]:
    if supported_intervals is None:
        return [item for item in UI_INTERVAL_DISPLAY_ORDER if item in UI_SUPPORTED_INTERVALS]
    if "__intraday__" in supported_intervals:
        allowed = {"15m", "1m"}
        return [item for item in UI_INTERVAL_DISPLAY_ORDER if item in allowed]
    allowed = {str(item) for item in supported_intervals}
    return [item for item in UI_INTERVAL_DISPLAY_ORDER if item in allowed]


def _pick_default_interval(intervals: list[str]) -> str:
    for interval in UI_INTERVAL_DEFAULT_ORDER:
        if interval in intervals:
            return interval
    return intervals[0] if intervals else "1d"


def _detect_interval_mode(intervals: list[str]) -> str:
    if len(intervals) == 1:
        return "single"
    if all(item != "1d" for item in intervals):
        return "intraday_family"
    return "multi"


def _build_strategy_capabilities() -> list[dict[str, object]]:
    payloads: list[dict[str, object]] = []
    for strategy_kind in strategy_choices():
        spec = get_strategy_spec(strategy_kind)
        intervals = _normalize_ui_supported_intervals(spec.supported_intervals)
        if not intervals:
            continue
        payloads.append(
            {
                "strategy_kind": spec.kind,
                "display_name": spec.display_name,
                "supported_intervals": intervals,
                "default_interval": _pick_default_interval(intervals),
                "interval_mode": _detect_interval_mode(intervals),
            }
        )
    return payloads


def list_strategy_capabilities() -> list[dict[str, object]]:
    """返回回测工作台直接可消费的策略能力摘要。

    子任务 3：结果只依赖注册表，不依赖数据库，缓存 60s。调用方若需立即看到
    新注册的策略可调用 ``invalidate_strategy_capabilities_cache``。
    """

    cached = _strategy_capabilities_cache.get("strategy_capabilities")
    if cached is not None:
        return cached  # type: ignore[return-value]
    payloads = _build_strategy_capabilities()
    _strategy_capabilities_cache.set("strategy_capabilities", payloads)
    return payloads


def invalidate_strategy_capabilities_cache() -> None:
    """主动失效策略能力缓存（仅在动态注册 / 热更新场景调用）。"""

    _strategy_capabilities_cache.invalidate()
