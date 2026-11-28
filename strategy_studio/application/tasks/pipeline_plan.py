"""单次行情流水线的不可变输入；下载与派生共享同一范围及配置。"""
from __future__ import annotations

from dataclasses import dataclass

from strategy_studio.application.tasks.models import CliExecutionConfig, MarketSignalPipelineTaskConfig
from strategy_studio.core.symbols import SymbolSpec
from strategy_studio.domains.market_data.runtime_config import MarketDataRuntimeConfig


def resolve_pipeline_runtime(
    task: MarketSignalPipelineTaskConfig,
    runtime_config: MarketDataRuntimeConfig,
) -> MarketDataRuntimeConfig:
    runtime = runtime_config.with_signal_keys(task.signal_keys)
    return runtime if task.interval == "all" else runtime.with_download_intervals((task.interval,))


@dataclass(frozen=True, slots=True)
class ResolvedPipelinePlan:
    task: MarketSignalPipelineTaskConfig
    runtime_config: MarketDataRuntimeConfig
    target_specs: tuple[SymbolSpec, ...]
    execution: CliExecutionConfig
