from __future__ import annotations

'任务编排数据模型；不依赖 CLI 或存储。'

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

@dataclass(frozen=True, slots=True)
class TaskExportConfig:
    format: Literal["html", "svg", "pdf", "csv"] = "html"
    path: str = ""

@dataclass(frozen=True, slots=True)
class CliExecutionConfig:
    max_processes: int | None = None
    compute_workers: int | None = None
    skip_download_stage: bool = False
    # 默认按 K 线与运行时配置的指纹跳过无变化的派生计算；仅排障或修复历史数据时强制全量重算。
    force_derivative_recalculation: bool = False
    # 在 K 线及配置没有变化时，force 仍会全量计算；该开关仅用于强制删建 Signals 读模型缓存。
    force_read_model_rebuild: bool = False
    progress_interval_seconds: int = 15
    console_display: Literal["compact", "detailed", "plain"] = "compact"
    derivative_memory_limit_mb: int | None = None
    derivative_batch_symbols: int | None = None

@dataclass(frozen=True, slots=True)
class InstrumentPipelineTaskConfig:
    kind: Literal["instrument_pipeline"]
    name: str
    symbol: str
    proxy: str | None = None
    force: bool = False

@dataclass(frozen=True, slots=True)
class MarketUniverseRefreshTaskConfig:
    kind: Literal["market_universe_refresh"]
    name: str
    market: str
    max_symbols: int | None = None

@dataclass(frozen=True, slots=True)
class SymbolPoolUpdateTaskConfig:
    kind: Literal["symbol_pool_update"]
    name: str
    pool: str

@dataclass(frozen=True, slots=True)
class SymbolPoolCsvImportTaskConfig:
    kind: Literal["symbol_pool_csv_import"]
    name: str
    csv_path: str
    pool_key: str
    pool_name: str
    description: str = ""
    source_date: str | None = None
    version_date: str | None = None
    strict: bool = False

@dataclass(frozen=True, slots=True)
class MarketSignalPipelineTaskConfig:
    kind: Literal["market_signal_pipeline"]
    name: str
    symbol_pool: str | None
    market: str | None
    interval: str = "all"
    signal_keys: tuple[str, ...] = ("ema_cross_20_100",)
    force_download: bool = False
    max_symbols: int | None = None
    proxy: str | None = None
    # true 时将同池历史版本中已退出当前成分的代码也纳入下载与派生计算。
    include_historical_pool_members: bool = False

@dataclass(frozen=True, slots=True)
class SignalBacktestTaskConfig:
    kind: Literal["signal_backtest"]
    name: str
    symbol: str
    interval: str
    signal_key: str
    signal_parameters: dict[str, object]
    entry_event_types: list[str] | None
    exit_event_types: list[str] | None
    years_total: int | None
    window_years: int | None
    step_years: int | None
    end_date: str | None
    validation_start: str | None
    validation_end: str | None
    lookback_days: int | None
    validation_ratio: float | None
    execution_profile: str
    commission_bps: float | None
    slippage_bps: float | None
    max_position_ratio: float | None
    stop_loss_pct: float | None
    cooldown_bars: int | None
    benchmark: str | None
    # 报告里自动跑的对照基准 key 列表；缺省时跑全部 3 组基准。
    # 与 ``benchmark``（策略主基准）不同；该字段决定 runs.csv / HTML KPI / 样本明细表
    # 是否出现对应基准列或卡片。
    benchmarks: tuple[str, ...] | None
    left_side_policy: str | None
    force_exit_loss_pct: float | None
    jobs: int | None
    export: TaskExportConfig
    position_sizing_kind: str | None = None
    risk_per_trade_pct: float | None = None
    # True 时跳过 WorkPool 派发与 BacktestReport 持久化，
    # 在 CLI 主进程里一次性预加载 K 线 + 信号事件，直接渲染报告到本地。
    in_memory: bool = False
    # 内存通道：把单标的 K 线 / 信号事件缓存到本地 pickle，二次运行直接命中。
    cache_payload: bool = False

@dataclass(frozen=True, slots=True)
class SymbolPoolSignalBacktestTaskConfig:
    kind: Literal["symbol_pool_signal_backtest"]
    name: str
    symbol_pool: str
    interval: str
    signal_key: str
    signal_parameters: dict[str, object]
    entry_event_types: list[str] | None
    exit_event_types: list[str] | None
    years_total: int
    window_years: int
    step_years: int
    end_date: str | None
    lookback_days: int | None
    execution_profile: str
    commission_bps: float | None
    slippage_bps: float | None
    max_position_ratio: float | None
    stop_loss_pct: float | None
    cooldown_bars: int | None
    benchmark: str | None
    # 报告里自动跑的对照基准 key 列表；缺省时跑全部 3 组基准。
    benchmarks: tuple[str, ...] | None
    left_side_policy: str | None
    force_exit_loss_pct: float | None
    jobs: int | None
    max_symbols: int | None
    download: bool
    force_download: bool
    download_limit: int | None
    export: TaskExportConfig
    position_sizing_kind: str | None = None
    risk_per_trade_pct: float | None = None
    # ``in_memory`` 字段三态值：
    # - False（默认）：走 WorkPool 派发，每样本一个 BacktestJob + BacktestReport；
    # - True：走内存通道，末尾用一个占位 BacktestJob 批量入库；
    # - 'fast_persist'：走内存通道，末尾用 N 个真 BacktestJob + N 个真 BacktestReport
    #   一次事务批写，保留 /api/backtest-jobs 的可观测性。
    in_memory: bool | str = False
    # 内存路径使用的线程数；为 None 时取 max(1, min(8, CPU 数))。
    in_memory_workers: int | None = None
    # True 时把全量 K 线 / 信号事件缓存到本地 parquet/pickle，
    # 二次运行可以直接走磁盘缓存，跳过 DB 读取。
    cache_payload: bool = False

TaskConfig = (
    InstrumentPipelineTaskConfig
    | MarketUniverseRefreshTaskConfig
    | SymbolPoolUpdateTaskConfig
    | SymbolPoolCsvImportTaskConfig
    | MarketSignalPipelineTaskConfig
    | SignalBacktestTaskConfig
    | SymbolPoolSignalBacktestTaskConfig
)

@dataclass(frozen=True, slots=True)
class CliTaskPlan:
    version: int
    source_path: Path
    execution: CliExecutionConfig
    market_data_runtime: dict[str, object]
    tasks: tuple[TaskConfig, ...]
