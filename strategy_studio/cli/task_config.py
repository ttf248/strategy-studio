"""CLI 任务编排配置加载与校验。"""
from __future__ import annotations
from strategy_studio.application.tasks.models import (
    CliExecutionConfig,
    CliTaskPlan,
    InstrumentPipelineTaskConfig,
    MarketSignalPipelineTaskConfig,
    MarketUniverseRefreshTaskConfig,
    SignalBacktestTaskConfig,
    SymbolPoolCsvImportTaskConfig,
    SymbolPoolSignalBacktestTaskConfig,
    SymbolPoolUpdateTaskConfig,
    TaskConfig,
    TaskExportConfig,
)

import json
import re
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[2]
SUPPORTED_TASK_KINDS: tuple[str, ...] = (
    "instrument_pipeline",
    "market_universe_refresh",
    "symbol_pool_update",
    "symbol_pool_csv_import",
    "market_signal_pipeline",
    "signal_backtest",
    "symbol_pool_signal_backtest",
)
SUPPORTED_EXPORT_FORMATS: tuple[str, ...] = ("html", "svg", "pdf", "csv")
SUPPORTED_EXECUTION_PROFILES: tuple[str, ...] = ("research", "realistic")
SUPPORTED_BACKTEST_INTERVALS: tuple[str, ...] = ("1d", "15m", "1m")
SUPPORTED_BENCHMARKS: tuple[str, ...] = ("cash_idle", "buy_hold")
# 报告里跑的自动对照基准；与 ``benchmark``（策略主基准，装饰字段）不同。
# 列表里出现的 key 会写入 runs.csv / HTML 顶部 KPI / 样本明细表；
# 缺省或空列表时全部跳过；显式列出子集则只跑子集。
DEFAULT_AUTO_BENCHMARKS: tuple[str, ...] = ("buy_hold", "dca_weekly", "dca_monthly")
SUPPORTED_AUTO_BENCHMARKS: tuple[str, ...] = DEFAULT_AUTO_BENCHMARKS
SUPPORTED_LEFT_SIDE_POLICIES: tuple[str, ...] = ("hold", "force_exit", "both")
SUPPORTED_POSITION_SIZING_KINDS: tuple[str, ...] = ("full", "fixed_fractional", "atr_based", "kelly_fraction")

# ``in_memory`` 字段除了 bool 还接受字符串 ``'fast_persist'``：
#   - False（默认）: 走 WorkPool 派发，每样本一个 BacktestJob + BacktestReport；
#   - True: 走内存通道，末尾用占位 BacktestJob 批量入库；
#   - 'fast_persist': 走内存通道，末尾用 N 个真 BacktestJob + N 个真 BacktestReport
#     一次事务批写，保留 /api/backtest-jobs 的可观测性。
SUPPORTED_IN_MEMORY_MODES: tuple[bool | str, ...] = (False, True, "fast_persist")


def load_cli_task_plan(path: str | Path) -> CliTaskPlan:
    source_path = _resolve_path(path)
    payload = _load_structured_payload(source_path)
    if not isinstance(payload, dict):
        raise ValueError(f"任务配置文件顶层必须是对象：{source_path}")

    version = _normalize_version(payload.get("version"))
    execution = _normalize_execution_config(payload.get("execution") or {})
    runtime_payload = payload.get("market_data_runtime") or {}
    if not isinstance(runtime_payload, dict):
        raise ValueError("market_data_runtime 必须是对象。")

    raw_tasks = payload.get("tasks")
    if not isinstance(raw_tasks, list) or not raw_tasks:
        raise ValueError("tasks 必须是非空数组。")

    tasks = tuple(
        _normalize_task(index + 1, item, source_dir=source_path.parent)
        for index, item in enumerate(raw_tasks)
    )
    return CliTaskPlan(
        version=version,
        source_path=source_path,
        execution=execution,
        market_data_runtime=dict(runtime_payload),
        tasks=tasks,
    )


def task_kind_choices() -> tuple[str, ...]:
    return SUPPORTED_TASK_KINDS


def export_format_choices() -> tuple[str, ...]:
    return SUPPORTED_EXPORT_FORMATS


def execution_profile_choices() -> tuple[str, ...]:
    return SUPPORTED_EXECUTION_PROFILES


def backtest_interval_choices() -> tuple[str, ...]:
    return SUPPORTED_BACKTEST_INTERVALS


def auto_benchmark_choices() -> tuple[str, ...]:
    """报告里可选跑的自动对照基准 key 列表。"""
    return SUPPORTED_AUTO_BENCHMARKS


def default_auto_benchmarks() -> tuple[str, ...]:
    """缺省时跑的自动对照基准 key 列表。"""
    return DEFAULT_AUTO_BENCHMARKS


def _normalize_version(value: object) -> int:
    if value in (None, ""):
        return 1
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"version 必须是整数，收到 {value!r}。") from exc
    if parsed != 1:
        raise ValueError(f"当前仅支持 version=1，收到 {parsed}。")
    return parsed


def _normalize_execution_config(value: object) -> CliExecutionConfig:
    if value in (None, ""):
        return CliExecutionConfig()
    if not isinstance(value, dict):
        raise ValueError("execution 必须是对象。")
    max_processes = _optional_int(value.get("max_processes"), field="execution.max_processes")
    if max_processes is not None and not 1 <= max_processes <= 8:
        raise ValueError("execution.max_processes 必须在 1-8 之间。")
    compute_workers = _optional_int(value.get("compute_workers"), field="execution.compute_workers")
    if compute_workers is not None and not 1 <= compute_workers <= 32:
        raise ValueError("execution.compute_workers 必须在 1-32 之间。")
    skip_download_stage = _optional_bool(
        value.get("skip_download_stage"),
        field="execution.skip_download_stage",
        default=False,
    )
    force_derivative_recalculation = _optional_bool(
        value.get("force_derivative_recalculation"),
        field="execution.force_derivative_recalculation",
        default=False,
    )
    force_read_model_rebuild = _optional_bool(
        value.get("force_read_model_rebuild"),
        field="execution.force_read_model_rebuild",
        default=False,
    )
    progress_interval_seconds = _optional_int(
        value.get("progress_interval_seconds"),
        field="execution.progress_interval_seconds",
    ) or 15
    if not 5 <= progress_interval_seconds <= 300:
        raise ValueError("execution.progress_interval_seconds 必须在 5-300 之间。")
    console_display = str(value.get("console_display") or "compact").strip().lower()
    if console_display not in {"compact", "detailed", "plain"}:
        raise ValueError("execution.console_display 仅支持 compact、detailed 或 plain。")
    derivative_memory_limit_mb = _optional_auto_int(
        value.get("derivative_memory_limit_mb"),
        field="execution.derivative_memory_limit_mb",
    )
    if derivative_memory_limit_mb is not None and derivative_memory_limit_mb < 256:
        raise ValueError("execution.derivative_memory_limit_mb 必须为 auto 或不小于 256。")
    derivative_batch_symbols = _optional_auto_int(
        value.get("derivative_batch_symbols"),
        field="execution.derivative_batch_symbols",
    )
    if derivative_batch_symbols is not None and not 8 <= derivative_batch_symbols <= 256:
        raise ValueError("execution.derivative_batch_symbols 必须为 auto 或在 8-256 之间。")
    return CliExecutionConfig(
        max_processes=max_processes,
        compute_workers=compute_workers,
        skip_download_stage=skip_download_stage,
        force_derivative_recalculation=force_derivative_recalculation,
        force_read_model_rebuild=force_read_model_rebuild,
        progress_interval_seconds=progress_interval_seconds,
        console_display=console_display,  # type: ignore[arg-type]
        derivative_memory_limit_mb=derivative_memory_limit_mb,
        derivative_batch_symbols=derivative_batch_symbols,
    )


def _normalize_task(index: int, value: object, *, source_dir: Path) -> TaskConfig:
    if not isinstance(value, dict):
        raise ValueError(f"tasks[{index}] 必须是对象。")
    kind = str(value.get("kind") or "").strip()
    if kind not in SUPPORTED_TASK_KINDS:
        raise ValueError(
            f"tasks[{index}].kind 仅支持 {', '.join(SUPPORTED_TASK_KINDS)}，收到 {kind!r}。"
        )
    name = str(value.get("name") or f"{kind}-{index}").strip() or f"{kind}-{index}"
    if kind == "instrument_pipeline":
        symbol = _require_symbol(value, field=f"tasks[{index}].symbol")
        proxy = _optional_text(value.get("proxy"))
        force = bool(value.get("force", False))
        return InstrumentPipelineTaskConfig(
            kind="instrument_pipeline",
            name=name,
            symbol=symbol,
            proxy=proxy,
            force=force,
        )
    if kind == "market_universe_refresh":
        market = str(value.get("market") or "").strip().upper()
        if market not in {"CN", "HK"}:
            raise ValueError(
                f"tasks[{index}].market_universe_refresh 当前仅支持 market: CN / HK，收到 {market!r}。"
            )
        return MarketUniverseRefreshTaskConfig(
            kind="market_universe_refresh",
            name=name,
            market=market,
            max_symbols=_optional_int(value.get("max_symbols") or value.get("limit"), field=f"tasks[{index}].max_symbols"),
        )
    if kind == "symbol_pool_update":
        pool = str(value.get("pool") or "").strip().lower()
        from strategy_studio.application.use_cases.symbols import SUPPORTED_SYMBOL_POOL_UPDATE_KEYS

        if pool not in {*SUPPORTED_SYMBOL_POOL_UPDATE_KEYS, "all"}:
            supported = ", ".join((*SUPPORTED_SYMBOL_POOL_UPDATE_KEYS, "all"))
            raise ValueError(f"tasks[{index}].pool 仅支持 {supported}，收到 {pool!r}。")
        return SymbolPoolUpdateTaskConfig(kind="symbol_pool_update", name=name, pool=pool)
    if kind == "symbol_pool_csv_import":
        raw_csv_path = str(value.get("csv_path") or "").strip()
        if not raw_csv_path:
            raise ValueError(f"tasks[{index}].csv_path 不能为空。")
        csv_path = Path(raw_csv_path).expanduser()
        if not csv_path.is_absolute():
            csv_path = (source_dir / csv_path).resolve()
        if not csv_path.is_file():
            raise ValueError(f"tasks[{index}].csv_path 文件不存在：{csv_path}")
        pool_key = str(value.get("pool_key") or "").strip().lower()
        if not pool_key or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{1,63}", pool_key):
            raise ValueError(f"tasks[{index}].pool_key 只能包含小写字母、数字、下划线或连字符，长度为 2 到 64。")
        pool_name = str(value.get("pool_name") or "").strip()
        if not pool_name:
            raise ValueError(f"tasks[{index}].pool_name 不能为空。")
        return SymbolPoolCsvImportTaskConfig(
            kind="symbol_pool_csv_import",
            name=name,
            csv_path=str(csv_path),
            pool_key=pool_key,
            pool_name=pool_name,
            description=str(value.get("description") or "").strip(),
            source_date=_optional_text(value.get("source_date")),
            version_date=_optional_text(value.get("version_date")),
            strict=_optional_bool(value.get("strict"), field=f"tasks[{index}].strict", default=False),
        )
    if kind == "market_signal_pipeline":
        return _normalize_market_signal_pipeline_task(index, name, value)

    if kind == "symbol_pool_signal_backtest":
        return _normalize_symbol_pool_signal_backtest_task(index, name, value)

    symbol = _require_symbol(value, field=f"tasks[{index}].symbol")
    interval = str(value.get("interval") or "1d").strip().lower() or "1d"
    if interval not in SUPPORTED_BACKTEST_INTERVALS:
        raise ValueError(
            f"tasks[{index}].interval 仅支持 {', '.join(SUPPORTED_BACKTEST_INTERVALS)}，收到 {interval!r}。"
        )
    signal_key = str(value.get("signal_key") or "").strip()
    if not signal_key:
        raise ValueError(f"tasks[{index}].signal_key 不能为空。")
    from strategy_studio.domains.signals.calculation import get_signal_definition

    signal_key = get_signal_definition(signal_key).key
    signal_parameters = value.get("signal_parameters") or {}
    if not isinstance(signal_parameters, dict):
        raise ValueError(f"tasks[{index}].signal_parameters 必须是对象。")
    execution_profile = str(value.get("execution_profile") or "realistic").strip().lower() or "realistic"
    if execution_profile not in SUPPORTED_EXECUTION_PROFILES:
        raise ValueError(
            f"tasks[{index}].execution_profile 仅支持 {', '.join(SUPPORTED_EXECUTION_PROFILES)}，"
            f"收到 {execution_profile!r}。"
        )
    benchmark = _optional_text(value.get("benchmark"))
    if benchmark is not None and benchmark not in SUPPORTED_BENCHMARKS:
        raise ValueError(
            f"tasks[{index}].benchmark 仅支持 {', '.join(SUPPORTED_BENCHMARKS)}，收到 {benchmark!r}。"
        )
    auto_benchmarks = _normalize_auto_benchmarks(value.get("benchmarks"), index=index)
    left_side_policy = _optional_text(value.get("left_side_policy"))
    if left_side_policy is not None and left_side_policy not in SUPPORTED_LEFT_SIDE_POLICIES:
        raise ValueError(
            f"tasks[{index}].left_side_policy 仅支持 {', '.join(SUPPORTED_LEFT_SIDE_POLICIES)}，"
            f"收到 {left_side_policy!r}。"
        )
    jobs = value.get("jobs")
    if jobs is not None:
        jobs = int(jobs)
        if jobs <= 0:
            raise ValueError(f"tasks[{index}].jobs 必须是正整数。")
    in_memory = _optional_bool(value.get("in_memory"), field=f"tasks[{index}].in_memory", default=False)
    cache_payload = _optional_bool(value.get("cache_payload"), field=f"tasks[{index}].cache_payload", default=False)
    rolling_keys = ("years_total", "window_years", "step_years", "end_date")
    has_rolling_window = any(key in value and value.get(key) not in (None, "") for key in rolling_keys)
    years_total = window_years = step_years = None
    end_date = None
    if has_rolling_window:
        if not in_memory:
            raise ValueError(f"tasks[{index}] 单合约滚动窗口仅支持 in_memory: true。")
        years_total = _positive_int(value.get("years_total", 10), field=f"tasks[{index}].years_total")
        window_years = _positive_int(value.get("window_years", 5), field=f"tasks[{index}].window_years")
        step_years = _positive_int(value.get("step_years", 1), field=f"tasks[{index}].step_years")
        if window_years > years_total:
            raise ValueError(f"tasks[{index}].window_years 不能大于 years_total。")
        end_date = _optional_text(value.get("end_date"))
    return SignalBacktestTaskConfig(
        kind="signal_backtest",
        name=name,
        symbol=symbol,
        interval=interval,
        signal_key=signal_key,
        signal_parameters={str(key): item for key, item in signal_parameters.items()},
        entry_event_types=_normalize_optional_str_list(value.get("entry_event_types"), field=f"tasks[{index}].entry_event_types"),
        exit_event_types=_normalize_optional_str_list(value.get("exit_event_types"), field=f"tasks[{index}].exit_event_types"),
        years_total=years_total,
        window_years=window_years,
        step_years=step_years,
        end_date=end_date,
        validation_start=_optional_text(value.get("validation_start")),
        validation_end=_optional_text(value.get("validation_end")),
        lookback_days=_optional_int(value.get("lookback_days"), field=f"tasks[{index}].lookback_days"),
        validation_ratio=_optional_float(value.get("validation_ratio"), field=f"tasks[{index}].validation_ratio"),
        execution_profile=execution_profile,
        commission_bps=_optional_float(value.get("commission_bps"), field=f"tasks[{index}].commission_bps"),
        slippage_bps=_optional_float(value.get("slippage_bps"), field=f"tasks[{index}].slippage_bps"),
        max_position_ratio=_optional_float(value.get("max_position_ratio"), field=f"tasks[{index}].max_position_ratio"),
        stop_loss_pct=_optional_float(value.get("stop_loss_pct"), field=f"tasks[{index}].stop_loss_pct"),
        cooldown_bars=_optional_int(value.get("cooldown_bars"), field=f"tasks[{index}].cooldown_bars"),
        benchmark=benchmark,
        benchmarks=auto_benchmarks,
        left_side_policy=left_side_policy,
        force_exit_loss_pct=_optional_float(value.get("force_exit_loss_pct"), field=f"tasks[{index}].force_exit_loss_pct"),
        position_sizing_kind=_validate_optional_position_sizing_kind(value.get("position_sizing_kind"), index=index),
        risk_per_trade_pct=_optional_float(value.get("risk_per_trade_pct"), field=f"tasks[{index}].risk_per_trade_pct"),
        jobs=jobs,
        export=_normalize_export_config(value.get("export"), index=index),
        in_memory=in_memory,
        cache_payload=cache_payload,
    )


def _normalize_symbol_pool_signal_backtest_task(
    index: int,
    name: str,
    value: dict[str, Any],
) -> SymbolPoolSignalBacktestTaskConfig:
    symbol_pool = str(value.get("symbol_pool") or value.get("symbol_set") or "").strip().lower()
    if not symbol_pool:
        raise ValueError(f"tasks[{index}].symbol_pool 不能为空。")
    interval = str(value.get("interval") or "1d").strip().lower() or "1d"
    if interval not in SUPPORTED_BACKTEST_INTERVALS:
        raise ValueError(
            f"tasks[{index}].interval 仅支持 {', '.join(SUPPORTED_BACKTEST_INTERVALS)}，收到 {interval!r}。"
        )
    signal_key = str(value.get("signal_key") or "").strip()
    if not signal_key:
        raise ValueError(f"tasks[{index}].signal_key 不能为空。")
    from strategy_studio.domains.signals.calculation import get_signal_definition

    signal_key = get_signal_definition(signal_key).key
    signal_parameters = value.get("signal_parameters") or {}
    if not isinstance(signal_parameters, dict):
        raise ValueError(f"tasks[{index}].signal_parameters 必须是对象。")
    execution_profile = str(value.get("execution_profile") or "realistic").strip().lower() or "realistic"
    if execution_profile not in SUPPORTED_EXECUTION_PROFILES:
        raise ValueError(
            f"tasks[{index}].execution_profile 仅支持 {', '.join(SUPPORTED_EXECUTION_PROFILES)}，"
            f"收到 {execution_profile!r}。"
        )
    benchmark = _optional_text(value.get("benchmark"))
    if benchmark is not None and benchmark not in SUPPORTED_BENCHMARKS:
        raise ValueError(
            f"tasks[{index}].benchmark 仅支持 {', '.join(SUPPORTED_BENCHMARKS)}，收到 {benchmark!r}。"
        )
    auto_benchmarks = _normalize_auto_benchmarks(value.get("benchmarks"), index=index)
    left_side_policy = _optional_text(value.get("left_side_policy"))
    if left_side_policy is not None and left_side_policy not in SUPPORTED_LEFT_SIDE_POLICIES:
        raise ValueError(
            f"tasks[{index}].left_side_policy 仅支持 {', '.join(SUPPORTED_LEFT_SIDE_POLICIES)}，"
            f"收到 {left_side_policy!r}。"
        )
    years_total = _positive_int(value.get("years_total", 10), field=f"tasks[{index}].years_total")
    window_years = _positive_int(value.get("window_years", 5), field=f"tasks[{index}].window_years")
    step_years = _positive_int(value.get("step_years", 1), field=f"tasks[{index}].step_years")
    if window_years > years_total:
        raise ValueError(f"tasks[{index}].window_years 不能大于 years_total。")
    export_config = _normalize_export_config(value.get("export"), index=index)
    if export_config.format == "pdf":
        raise ValueError(f"tasks[{index}].export.format=pdf 暂不支持合约池汇总报告，请使用 html、svg 或 csv。")
    return SymbolPoolSignalBacktestTaskConfig(
        kind="symbol_pool_signal_backtest",
        name=name,
        symbol_pool=symbol_pool,
        interval=interval,
        signal_key=signal_key,
        signal_parameters={str(key): item for key, item in signal_parameters.items()},
        entry_event_types=_normalize_optional_str_list(value.get("entry_event_types"), field=f"tasks[{index}].entry_event_types"),
        exit_event_types=_normalize_optional_str_list(value.get("exit_event_types"), field=f"tasks[{index}].exit_event_types"),
        years_total=years_total,
        window_years=window_years,
        step_years=step_years,
        end_date=_optional_text(value.get("end_date")),
        lookback_days=_optional_int(value.get("lookback_days"), field=f"tasks[{index}].lookback_days"),
        execution_profile=execution_profile,
        commission_bps=_optional_float(value.get("commission_bps"), field=f"tasks[{index}].commission_bps"),
        slippage_bps=_optional_float(value.get("slippage_bps"), field=f"tasks[{index}].slippage_bps"),
        max_position_ratio=_optional_float(value.get("max_position_ratio"), field=f"tasks[{index}].max_position_ratio"),
        stop_loss_pct=_optional_float(value.get("stop_loss_pct"), field=f"tasks[{index}].stop_loss_pct"),
        cooldown_bars=_optional_int(value.get("cooldown_bars"), field=f"tasks[{index}].cooldown_bars"),
        benchmark=benchmark,
        benchmarks=auto_benchmarks,
        left_side_policy=left_side_policy,
        force_exit_loss_pct=_optional_float(value.get("force_exit_loss_pct"), field=f"tasks[{index}].force_exit_loss_pct"),
        position_sizing_kind=_validate_optional_position_sizing_kind(value.get("position_sizing_kind"), index=index),
        risk_per_trade_pct=_optional_float(value.get("risk_per_trade_pct"), field=f"tasks[{index}].risk_per_trade_pct"),
        jobs=_optional_int(value.get("jobs"), field=f"tasks[{index}].jobs"),
        max_symbols=_optional_int(value.get("max_symbols"), field=f"tasks[{index}].max_symbols"),
        download=bool(value.get("download", True)),
        force_download=bool(value.get("force_download", False)),
        download_limit=_optional_int(value.get("download_limit"), field=f"tasks[{index}].download_limit"),
        export=export_config,
        in_memory=_normalize_in_memory_mode(value.get("in_memory"), field=f"tasks[{index}].in_memory"),
        in_memory_workers=_optional_int(value.get("in_memory_workers"), field=f"tasks[{index}].in_memory_workers"),
        cache_payload=_optional_bool(value.get("cache_payload"), field=f"tasks[{index}].cache_payload", default=False),
    )


def _normalize_market_signal_pipeline_task(
    index: int,
    name: str,
    value: dict[str, Any],
) -> MarketSignalPipelineTaskConfig:
    symbol_pool = _optional_text(value.get("symbol_pool") or value.get("symbol_set"))
    market = _optional_text(value.get("market"))
    if not symbol_pool and not market:
        raise ValueError(f"tasks[{index}] 必须配置 symbol_pool 或 market，二者同时配置时表示在合约池内按市场过滤。")
    interval = str(value.get("interval") or "all").strip().lower() or "all"
    if interval != "all" and interval not in SUPPORTED_BACKTEST_INTERVALS:
        raise ValueError(
            f"tasks[{index}].interval 仅支持 all 或 {', '.join(SUPPORTED_BACKTEST_INTERVALS)}，收到 {interval!r}。"
        )
    raw_signal_keys = value.get("signal_keys") or ("ema_cross_20_100",)
    if isinstance(raw_signal_keys, str):
        signal_key_items = [raw_signal_keys]
    elif isinstance(raw_signal_keys, list | tuple):
        signal_key_items = list(raw_signal_keys)
    else:
        raise ValueError(f"tasks[{index}].signal_keys 必须是数组或字符串。")
    from strategy_studio.domains.signals.calculation import get_signal_definition

    normalized_signal_keys: list[str] = []
    for raw_key in signal_key_items:
        signal_key = get_signal_definition(str(raw_key)).key
        if signal_key not in normalized_signal_keys:
            normalized_signal_keys.append(signal_key)
    if not normalized_signal_keys:
        raise ValueError(f"tasks[{index}].signal_keys 不能为空。")
    return MarketSignalPipelineTaskConfig(
        kind="market_signal_pipeline",
        name=name,
        symbol_pool=symbol_pool.lower() if symbol_pool else None,
        market=market.upper() if market else None,
        interval=interval,
        signal_keys=tuple(normalized_signal_keys),
        force_download=bool(value.get("force_download", value.get("force", False))),
        max_symbols=_optional_int(value.get("max_symbols") or value.get("limit"), field=f"tasks[{index}].max_symbols"),
        proxy=_optional_text(value.get("proxy")),
        include_historical_pool_members=_optional_bool(
            value.get("include_historical_pool_members"),
            field=f"tasks[{index}].include_historical_pool_members",
            default=False,
        ),
    )


def _normalize_export_config(value: object, *, index: int) -> TaskExportConfig:
    if value in (None, ""):
        return TaskExportConfig()
    if not isinstance(value, dict):
        raise ValueError(f"tasks[{index}].export 必须是对象。")
    fmt = str(value.get("format") or "html").strip().lower() or "html"
    if fmt not in SUPPORTED_EXPORT_FORMATS:
        raise ValueError(
            f"tasks[{index}].export.format 仅支持 {', '.join(SUPPORTED_EXPORT_FORMATS)}，收到 {fmt!r}。"
        )
    path = _optional_text(value.get("path")) or ""
    return TaskExportConfig(format=fmt, path=path)


def _resolve_path(path: str | Path) -> Path:
    candidate = Path(path).expanduser()
    if not candidate.is_absolute():
        candidate = (PROJECT_ROOT / candidate).resolve()
    return candidate


def _load_structured_payload(path: Path) -> object:
    if not path.exists():
        raise ValueError(f"任务配置文件不存在：{path}")
    if path.suffix.lower() == ".json":
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ValueError(f"任务配置 JSON 解析失败：{path}，{exc}") from exc
    try:
        import yaml
    except ModuleNotFoundError as exc:
        raise ValueError("读取 YAML 任务配置需要安装 PyYAML。") from exc
    try:
        payload = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:  # type: ignore[attr-defined]
        raise ValueError(f"任务配置 YAML 解析失败：{path}，{exc}") from exc
    return {} if payload is None else payload


def _require_symbol(payload: dict[str, Any], *, field: str) -> str:
    symbol = str(payload.get("symbol") or "").strip().upper()
    if not symbol:
        raise ValueError(f"{field} 不能为空。")
    return symbol


def _optional_text(value: object) -> str | None:
    if value in (None, ""):
        return None
    return str(value).strip() or None


def _optional_bool(value: object, *, field: str, default: bool = False) -> bool:
    if value in (None, ""):
        return default
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in {"1", "true", "yes", "on"}:
        return True
    if text in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"{field} 必须是布尔值，收到 {value!r}。")


def _normalize_in_memory_mode(value: object, *, field: str) -> bool | str:
    """解析合约池任务的 ``in_memory`` 三态值。

    返回值会原样存进 :class:`SymbolPoolSignalBacktestTaskConfig.in_memory`，
    业务层再按 ``True / False / 'fast_persist'`` 分支派发。``'fast_persist'``
    是新增的"内存执行 + 1 事务写 N 个真 BacktestJob"通道，详见
    :func:`strategy_studio.application.tasks.executor._execute_symbol_pool_signal_backtest_fast_persist`。
    """

    if value in (None, ""):
        return False
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in {"1", "true", "yes", "on"}:
        return True
    if text in {"0", "false", "no", "off"}:
        return False
    if text in {"fast_persist", "fastpersist", "fast-persist", "batch_persist", "batch"}:
        return "fast_persist"
    raise ValueError(
        f"{field} 仅支持布尔值或 'fast_persist'，收到 {value!r}。"
    )


def _optional_int(value: object, *, field: str) -> int | None:
    if value in (None, ""):
        return None
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} 必须是整数，收到 {value!r}。") from exc


def _optional_auto_int(value: object, *, field: str) -> int | None:
    if value in (None, "") or str(value).strip().lower() == "auto":
        return None
    return _optional_int(value, field=field)


def _positive_int(value: object, *, field: str) -> int:
    parsed = _optional_int(value, field=field)
    if parsed is None or parsed <= 0:
        raise ValueError(f"{field} 必须是正整数。")
    return parsed


def _optional_float(value: object, *, field: str) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} 必须是数字，收到 {value!r}。") from exc


def _normalize_optional_str_list(value: object, *, field: str) -> list[str] | None:
    if value in (None, ""):
        return None
    if not isinstance(value, list):
        raise ValueError(f"{field} 必须是数组。")
    normalized: list[str] = []
    for item in value:
        text = str(item or "").strip()
        if text:
            normalized.append(text)
    return normalized


def _normalize_auto_benchmarks(value: object, *, index: int) -> tuple[str, ...] | None:
    """读取 ``tasks[i].benchmarks``：缺省返回 None（外层默认走全部 3 组）。"""
    if value in (None, ""):
        return None
    if isinstance(value, str):
        # 兼容 ``benchmarks: none`` / ``benchmarks: all`` 这类单值写法。
        token = value.strip().lower()
        if token in {"none", "off", "disable"}:
            return ()
        if token in {"all", "*", "default"}:
            return None
        items = [value]
    elif isinstance(value, list):
        items = list(value)
    else:
        raise ValueError(
            f"tasks[{index}].benchmarks 必须是数组或字符串，收到 {value!r}。"
        )
    normalized: list[str] = []
    seen: set[str] = set()
    for item in items:
        text = str(item or "").strip()
        if not text or text in seen:
            continue
        if text not in SUPPORTED_AUTO_BENCHMARKS:
            raise ValueError(
                f"tasks[{index}].benchmarks 仅支持 {', '.join(SUPPORTED_AUTO_BENCHMARKS)}，"
                f"收到 {text!r}。"
            )
        seen.add(text)
        normalized.append(text)
    return tuple(normalized)


def _validate_optional_position_sizing_kind(value: object, *, index: int) -> str | None:
    if value in (None, ""):
        return None
    text = str(value).strip().lower()
    if text not in SUPPORTED_POSITION_SIZING_KINDS:
        raise ValueError(
            f"tasks[{index}].position_sizing_kind 仅支持 {', '.join(SUPPORTED_POSITION_SIZING_KINDS)}，收到 {value!r}。"
        )
    return text
