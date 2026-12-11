from __future__ import annotations

from strategy_studio.modules import get_active_module_graph, is_module_enabled

"""行情运行时配置。

用法说明：

1. CLI 主流程推荐在任务 YAML 或公共运行时配置的 `market_data_runtime` 节点内维护运行时配置。
   主示例见 `config/cli-single-instrument-signal-backtest.example.yaml`。
2. 不设置该节点时，系统使用内置默认值：
   - `pipeline` 工作流只下载 `1d` 日 K。
   - 同步完成后继续按代码内默认集合重算指标和信号。
4. 配置文件可控制两类行为：
   - `download_intervals`：决定单合约子任务要下载哪些 K 线周期。
   - `derivative.indicator_keys` / `derivative.signal_keys`：决定同步后自动重算哪些派生项目。
   - `derivative.include_short_segments`：是否生成做空/避险方向的信号闭环段。
5. `period_by_interval` 只影响 Yahoo 下载窗口：
   - `1d` 留空表示尽量拉可用全量日线。
   - `15m` / `1m` 通常设置成 `60d`、`7d` 这类 Yahoo 可接受窗口。
6. `indicator_keys` / `signal_keys` 传空数组 `[]` 表示关闭该类“默认自动重算”。
7. 如果文件顶层包含 `market_data_runtime` 节点，则自动读取该子节点；
   这样 CLI 的“单文件任务编排 YAML”也能直接复用这一段配置。

示例文件见 `config/cli-single-instrument-signal-backtest.example.yaml`。
"""

import json
from hashlib import sha256
from dataclasses import dataclass
from pathlib import Path

from strategy_studio.core.runtime_config import get_runtime_config
from strategy_studio.core.research_prices import RESEARCH_CALCULATION_VERSION

PROJECT_ROOT = Path(__file__).resolve().parents[3]
SUPPORTED_DOWNLOAD_INTERVALS: tuple[str, ...] = ("1d", "15m", "1m")

_PIPELINE_STEP_DEFINITIONS: dict[str, tuple[str, str]] = {
    "1d": ("yahoo_daily", "Yahoo 日线同步"),
    "15m": ("yahoo_15m", "Yahoo 15 分钟同步"),
    "1m": ("yahoo_1m", "Yahoo 1 分钟同步"),
}
_RUNTIME_CONFIG_CACHE: tuple[tuple[str, int] | None, "MarketDataRuntimeConfig"] | None = None


@dataclass(frozen=True, slots=True)
class MarketDataRuntimeConfig:
    download_intervals: tuple[str, ...]
    period_by_interval: tuple[tuple[str, str], ...]
    indicator_keys: tuple[str, ...]
    signal_keys: tuple[str, ...]
    signal_parameters_by_key: tuple[tuple[str, tuple[tuple[str, object], ...]], ...] = ()
    include_short_segments: bool = False
    daily_overlap_calendar_days: int = 5
    daily_action_lookback_days: int = 45
    daily_full_audit_interval_days: int = 31
    source_path: str = ""

    def period_for_interval(self, interval: str) -> str | None:
        normalized_interval = interval.strip().lower()
        period_map = dict(self.period_by_interval)
        value = period_map.get(normalized_interval, "").strip()
        return value or None

    def build_pipeline_steps(self) -> tuple[dict[str, object], ...]:
        return tuple(
            {
                "key": _PIPELINE_STEP_DEFINITIONS[interval][0],
                "label": _PIPELINE_STEP_DEFINITIONS[interval][1],
                "provider": "yahoo",
                "interval": interval,
                "period": self.period_for_interval(interval),
            }
            for interval in self.download_intervals
        )

    def to_summary(self) -> dict[str, object]:
        return {
            "download_intervals": list(self.download_intervals),
            "period_by_interval": {key: value for key, value in self.period_by_interval},
            "indicator_keys": list(self.indicator_keys),
            "signal_keys": list(self.signal_keys),
            "signal_parameters": {
                signal_key: {key: value for key, value in parameters}
                for signal_key, parameters in self.signal_parameters_by_key
            },
            "include_short_segments": self.include_short_segments,
            "daily_sync": {
                "overlap_calendar_days": self.daily_overlap_calendar_days,
                "action_lookback_days": self.daily_action_lookback_days,
                "full_audit_interval_days": self.daily_full_audit_interval_days,
            },
            "source_path": self.source_path,
        }

    def with_signal_keys(self, signal_keys: tuple[str, ...]) -> "MarketDataRuntimeConfig":
        """返回仅替换信号集合的任务级运行时配置。"""

        allowed = set(signal_keys)
        return MarketDataRuntimeConfig(
            download_intervals=self.download_intervals,
            period_by_interval=self.period_by_interval,
            indicator_keys=self.indicator_keys,
            signal_keys=tuple(signal_keys),
            signal_parameters_by_key=tuple(
                item for item in self.signal_parameters_by_key
                if item[0] in allowed
            ),
            include_short_segments=self.include_short_segments,
            daily_overlap_calendar_days=self.daily_overlap_calendar_days,
            daily_action_lookback_days=self.daily_action_lookback_days,
            daily_full_audit_interval_days=self.daily_full_audit_interval_days,
            source_path=self.source_path,
        )

    def with_download_intervals(self, download_intervals: tuple[str, ...]) -> "MarketDataRuntimeConfig":
        """返回仅替换下载周期集合的任务级运行时配置。"""

        allowed = {str(item or "").strip().lower() for item in download_intervals if str(item or "").strip()}
        normalized_intervals = tuple(str(item or "").strip().lower() for item in download_intervals if str(item or "").strip())
        return MarketDataRuntimeConfig(
            download_intervals=normalized_intervals,
            period_by_interval=tuple(
                item for item in self.period_by_interval
                if str(item[0] or "").strip().lower() in allowed
            ),
            indicator_keys=self.indicator_keys,
            signal_keys=self.signal_keys,
            signal_parameters_by_key=self.signal_parameters_by_key,
            include_short_segments=self.include_short_segments,
            daily_overlap_calendar_days=self.daily_overlap_calendar_days,
            daily_action_lookback_days=self.daily_action_lookback_days,
            daily_full_audit_interval_days=self.daily_full_audit_interval_days,
            source_path=self.source_path,
        )

    def fingerprint(self) -> str:
        """返回不含文件路径的配置指纹，用于判断同日水位是否仍适用。"""

        payload = {
            "calculation_version": RESEARCH_CALCULATION_VERSION,
            "download_intervals": list(self.download_intervals),
            "period_by_interval": {key: value for key, value in self.period_by_interval},
            "indicator_keys": list(self.indicator_keys),
            "signal_keys": list(self.signal_keys),
            "signal_parameters": {
                signal_key: {key: value for key, value in parameters}
                for signal_key, parameters in self.signal_parameters_by_key
            },
            "include_short_segments": self.include_short_segments,
            "daily_overlap_calendar_days": self.daily_overlap_calendar_days,
            "daily_action_lookback_days": self.daily_action_lookback_days,
            "daily_full_audit_interval_days": self.daily_full_audit_interval_days,
        }
        raw_value = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return sha256(raw_value.encode("utf-8")).hexdigest()

    def signal_parameters_for(self, signal_key: str) -> dict[str, object]:
        normalized_key = signal_key.strip().lower()
        for stored_key, parameters in self.signal_parameters_by_key:
            if stored_key == normalized_key:
                return {key: value for key, value in parameters}
        return {}


def clear_market_data_runtime_config_cache() -> None:
    global _RUNTIME_CONFIG_CACHE
    _RUNTIME_CONFIG_CACHE = None


def load_market_data_runtime_config() -> MarketDataRuntimeConfig:
    active_payload = get_runtime_config().market_data_runtime
    if active_payload:
        return _normalize_runtime_config(active_payload, source_path=str(get_runtime_config().source_path or "runtime_config"))

    path = _resolve_runtime_config_path()
    cache_key = (_cache_key_for_path(path), get_active_module_graph().resolved_modules)
    global _RUNTIME_CONFIG_CACHE
    if _RUNTIME_CONFIG_CACHE and _RUNTIME_CONFIG_CACHE[0] == cache_key:
        return _RUNTIME_CONFIG_CACHE[1]

    if path is None:
        config = _build_default_runtime_config()
    else:
        payload = _load_runtime_config_payload(path)
        config = _normalize_runtime_config(payload, source_path=str(path))
    _RUNTIME_CONFIG_CACHE = (cache_key, config)
    return config


def market_data_runtime_config_from_summary(value: object) -> MarketDataRuntimeConfig | None:
    """从入队任务快照恢复运行时配置；无有效快照时返回 None。"""

    if not isinstance(value, dict):
        return None
    payload = {
        "download_intervals": value.get("download_intervals"),
        "period_by_interval": value.get("period_by_interval"),
        "derivative": {
            "indicator_keys": value.get("indicator_keys"),
            "signal_keys": value.get("signal_keys"),
            "signal_parameters": value.get("signal_parameters"),
            "include_short_segments": value.get("include_short_segments"),
        },
        "daily_sync": value.get("daily_sync"),
    }
    source_path = str(value.get("source_path") or "")
    return _normalize_runtime_config(payload, source_path=source_path)


def _build_default_runtime_config() -> MarketDataRuntimeConfig:
    return _normalize_runtime_config({}, source_path="")


def _resolve_runtime_config_path() -> Path | None:
    return None


def _cache_key_for_path(path: Path | None) -> tuple[str, int] | None:
    if path is None:
        return None
    stat = path.stat()
    return (str(path), stat.st_mtime_ns)


def _load_runtime_config_payload(path: Path) -> dict[str, object]:
    if not path.exists():
        raise ValueError(f"行情运行时配置文件不存在：{path}。")
    payload = _load_structured_payload(path)
    if not isinstance(payload, dict):
        raise ValueError(f"行情运行时配置文件顶层必须是对象：{path}")
    nested_payload = payload.get("market_data_runtime")
    if nested_payload is not None:
        if not isinstance(nested_payload, dict):
            raise ValueError("行情运行时配置 market_data_runtime 必须是对象。")
        payload = nested_payload
    return payload


def _normalize_runtime_config(payload: dict[str, object], *, source_path: str) -> MarketDataRuntimeConfig:
    default_period_map = {"1d": "", "15m": "60d", "1m": "7d"}
    raw_period_map = payload.get("period_by_interval")
    if raw_period_map is None:
        normalized_period_map = default_period_map.copy()
    elif isinstance(raw_period_map, dict):
        normalized_period_map = default_period_map.copy()
        for interval in SUPPORTED_DOWNLOAD_INTERVALS:
            if interval in raw_period_map:
                normalized_period_map[interval] = str(raw_period_map.get(interval) or "").strip()
    else:
        raise ValueError("行情运行时配置 period_by_interval 必须是对象。")

    download_intervals = _normalize_download_intervals(payload.get("download_intervals"))
    derivative_payload = payload.get("derivative")
    if derivative_payload is None:
        derivative_payload = {}
    if not isinstance(derivative_payload, dict):
        raise ValueError("行情运行时配置 derivative 必须是对象。")

    indicator_keys = _normalize_indicator_keys(derivative_payload.get("indicator_keys")) if is_module_enabled("indicators") else ()
    signal_keys = _normalize_signal_keys(derivative_payload.get("signal_keys")) if is_module_enabled("signals") else ()
    signal_parameters_by_key = _normalize_signal_parameters(derivative_payload.get("signal_parameters"), signal_keys) if signal_keys else {}
    include_short_segments = _normalize_include_short_segments(derivative_payload.get("include_short_segments"))
    daily_sync_payload = payload.get("daily_sync") or {}
    if not isinstance(daily_sync_payload, dict):
        raise ValueError("行情运行时配置 daily_sync 必须是对象。")

    return MarketDataRuntimeConfig(
        download_intervals=download_intervals,
        period_by_interval=tuple((interval, normalized_period_map[interval]) for interval in SUPPORTED_DOWNLOAD_INTERVALS),
        indicator_keys=indicator_keys,
        signal_keys=signal_keys,
        signal_parameters_by_key=signal_parameters_by_key,
        include_short_segments=include_short_segments,
        daily_overlap_calendar_days=_normalize_daily_sync_days(daily_sync_payload, "overlap_calendar_days", 5),
        daily_action_lookback_days=_normalize_daily_sync_days(daily_sync_payload, "action_lookback_days", 45),
        daily_full_audit_interval_days=_normalize_daily_sync_days(daily_sync_payload, "full_audit_interval_days", 31),
        source_path=source_path,
    )


def _normalize_download_intervals(value: object) -> tuple[str, ...]:
    if value is None:
        return ("1d",)
    if not isinstance(value, list):
        raise ValueError("行情运行时配置 download_intervals 必须是数组。")
    normalized: list[str] = []
    for item in value:
        interval = str(item or "").strip().lower()
        if interval not in SUPPORTED_DOWNLOAD_INTERVALS:
            raise ValueError(
                "行情运行时配置 download_intervals 仅支持 "
                f"{', '.join(SUPPORTED_DOWNLOAD_INTERVALS)}，收到 {item!r}。"
            )
        if interval not in normalized:
            normalized.append(interval)
    if not normalized:
        raise ValueError("行情运行时配置 download_intervals 不能为空。")
    return tuple(normalized)


def _normalize_indicator_keys(value: object) -> tuple[str, ...]:
    from strategy_studio.domains.indicators.catalog import DEFAULT_INDICATOR_KEYS, get_indicator_definition

    if value is None:
        return tuple(DEFAULT_INDICATOR_KEYS)
    if not isinstance(value, list):
        raise ValueError("行情运行时配置 derivative.indicator_keys 必须是数组。")
    normalized: list[str] = []
    for item in value:
        key = get_indicator_definition(str(item or "").strip()).key
        if key not in normalized:
            normalized.append(key)
    return tuple(normalized)


def _normalize_signal_keys(value: object) -> tuple[str, ...]:
    from strategy_studio.domains.signals.service import DEFAULT_SIGNAL_KEYS
    from strategy_studio.domains.signals.calculation import get_signal_definition

    if value is None:
        return tuple(DEFAULT_SIGNAL_KEYS)
    if not isinstance(value, list):
        raise ValueError("行情运行时配置 derivative.signal_keys 必须是数组。")
    normalized: list[str] = []
    for item in value:
        key = get_signal_definition(str(item or "").strip()).key
        if key not in normalized:
            normalized.append(key)
    return tuple(normalized)


def _normalize_signal_parameters(
    value: object,
    signal_keys: tuple[str, ...],
) -> tuple[tuple[str, tuple[tuple[str, object], ...]], ...]:
    from strategy_studio.domains.signals.calculation import get_signal_definition, normalize_signal_parameters

    if value is None:
        return ()
    if not isinstance(value, dict):
        raise ValueError("行情运行时配置 derivative.signal_parameters 必须是对象。")
    allowed_keys = set(signal_keys)
    normalized: list[tuple[str, tuple[tuple[str, object], ...]]] = []
    for raw_key, raw_parameters in value.items():
        signal_key = get_signal_definition(str(raw_key or "").strip()).key
        if signal_key not in allowed_keys:
            continue
        if raw_parameters is None:
            continue
        if not isinstance(raw_parameters, dict):
            raise ValueError(f"行情运行时配置 derivative.signal_parameters.{signal_key} 必须是对象。")
        parameters = normalize_signal_parameters(signal_key, raw_parameters)
        normalized.append((signal_key, tuple(parameters.items())))
    normalized.sort(key=lambda item: item[0])
    return tuple(normalized)


def _normalize_include_short_segments(value: object) -> bool:
    if value is None:
        return False
    if isinstance(value, bool):
        return value
    raise ValueError("行情运行时配置 derivative.include_short_segments 必须是布尔值。")


def _normalize_daily_sync_days(payload: dict[str, object], key: str, default: int) -> int:
    value = payload.get(key, default)
    if isinstance(value, bool):
        raise ValueError(f"行情运行时配置 daily_sync.{key} 必须是正整数。")
    try:
        normalized = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"行情运行时配置 daily_sync.{key} 必须是正整数。") from exc
    if normalized < 1:
        raise ValueError(f"行情运行时配置 daily_sync.{key} 必须是正整数。")
    return normalized


def _load_structured_payload(path: Path) -> object:
    if path.suffix.lower() == ".json":
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ValueError(f"行情运行时配置文件 JSON 解析失败：{path}，{exc}") from exc

    try:
        import yaml
    except ModuleNotFoundError as exc:
        raise ValueError(
            "读取 YAML 配置需要安装 PyYAML。"
            "请先执行 `python -m pip install -r requirements.txt`。"
        ) from exc

    try:
        payload = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:  # type: ignore[attr-defined]
        raise ValueError(f"行情运行时配置文件 YAML 解析失败：{path}，{exc}") from exc
    return {} if payload is None else payload
