"""Yahoo 行情同步服务。"""

from __future__ import annotations

from strategy_studio.modules import is_module_enabled

from typing import Callable
from strategy_studio.domains.market_data.job_state import _refresh_ingestion_parent

from strategy_studio.domains.market_data.pipeline import (
    API_REQUESTED_VIA,
    _collect_child_ingestion_job_ids,
    _run_yahoo_pipeline_workflow,
    _summarize_job_id_list,
)

from strategy_studio.domains.market_data.yahoo_sync import (
    _compact_log_value,
    _single_interval_pipeline_watermark_interval,
    _sync_yahoo_market_data,
)

from strategy_studio.domains.market_data.execution_context import (
    _ACTIVE_ENQUEUED_MARKET_DATA_JOB_ID,
    _OUTER_PARENT_JOB_ID,
)


from strategy_studio.domains.market_data.targets import (
    DEFAULT_SYNC_OPTION_SYMBOL_SET,
    _group_specs_by_source_pool,
    _normalize_sync_market,
    _resolve_yahoo_targets,
    _split_specs_for_derivative_pool,
)

from strategy_studio.domains.market_data.derivative_batches import _run_pool_derivative_batch


from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd
from loguru import logger

from strategy_studio.persistence.models import DataIngestionJob
from strategy_studio.persistence.session import managed_session
from strategy_studio.persistence.repositories.job_leases import (
    LeaseLostError, TaskLease, current_task_lease, task_lease_scope,
)
from strategy_studio.core.proxy import resolve_yahoo_proxy
from strategy_studio.core.symbols import SymbolSpec
from strategy_studio.persistence.repositories.market_data import (
    claim_next_queued_ingestion_job,
    create_data_ingestion_job,
    ensure_data_provider,
    list_active_daily_coverage_symbols,
    list_symbols_with_market_data_bars,
)
from strategy_studio.persistence.repositories.market_universe import list_market_universe_counts
from strategy_studio.persistence.repositories.symbol_pools import list_symbol_pools
from strategy_studio.core.market_classification import infer_market_code
from strategy_studio.domains.market_data.derivatives import (
    DERIVATIVE_RECALCULATION_JOB_TYPE,
    execute_derivative_recalculation_job,
)
from strategy_studio.domains.market_data.runtime_config import (
    MarketDataRuntimeConfig,
    load_market_data_runtime_config,
    market_data_runtime_config_from_summary,
)
from strategy_studio.domains.market_data.universe_service import refresh_market_universe
from strategy_studio.domains.watermarks.service import (
    MARKET_DATA_PIPELINE_PROCESS_KEY,
    list_already_processed_entities,
)

SUPPORTED_SYNC_PROVIDERS = {"yahoo"}
RETIRED_SYNC_PROVIDERS = {"tdx", "tushare", "tdx_qfq", "tdx_pipeline", "yahoo_pipeline"}
# provider 选择数据渠道，mode 选择单周期同步或运行时配置驱动的 pipeline。
_VALID_SYNC_MODES = ("single", "pipeline")
_DEFAULT_SYNC_MODE = "single"
# 合约池 / 市场批量的顶层父任务 ID 透传：worker 领取的子任务可能再展开成
# yahoo_pipeline_workflow / yahoo_sync 等孙/曾孙任务，这些任务的 parent_job_id
# 需要直接指向顶层父任务（yahoo_pipeline_request_batch），否则前端「同步历史」
# 聚合展示时会因为中间层 (yahoo_pipeline_request) 不在父任务识别名单里，
# 把孙/曾孙任务识别为孤儿，挤掉父任务的展示位。
# 仅 worker 路径在 execute_next_market_data_job 中设置；enqueue 同步路径不设置。


@dataclass(frozen=True, slots=True)
class EnqueuedMarketDataJobSnapshot:
    """Worker 执行所需的队列任务快照，避免 commit 后访问脱离会话的 ORM 对象。"""

    id: int
    parent_job_id: int | None
    job_type: str
    workflow_type: str
    requested_via: str
    target_scope_json: dict[str, object]
    options_json: dict[str, object]
POOL_DERIVATIVE_RECALC_JOB_TYPE = "market_derivative_pool"

_QUEUE_PROVIDER_DEFINITIONS: dict[str, dict[str, object]] = {
    "yahoo": {
        "provider_name": "Yahoo Finance",
        "provider_type": "market_data",
        "transport": "api",
        "timezone": "UTC",
        "config_json": {"supports_intervals": ["1d", "15m", "1m"]},
    },
}

SUPPORTED_SYNC_MARKETS = ("US", "HK", "CN", "JP")
MARKET_UNIVERSE_REFRESH_JOB_TYPE = "market_universe_refresh"
MACRO_SYNC_JOB_TYPE = "macro_data_sync"
COVERAGE_REBUILD_JOB_TYPE = "coverage_rebuild"


def _provider_definition(provider: str) -> dict[str, object]:
    return _QUEUE_PROVIDER_DEFINITIONS[_normalize_provider(provider)]


def _normalize_provider(provider: str | None) -> str:
    normalized = str(provider or "yahoo").strip().lower() or "yahoo"
    if normalized in RETIRED_SYNC_PROVIDERS:
        raise ValueError(
            f"数据渠道已停止维护：{normalized}。"
            "当前仅支持 yahoo；如需多周期链路请使用 mode=pipeline，并通过运行时配置文件决定实际周期。"
        )
    if normalized not in SUPPORTED_SYNC_PROVIDERS:
        raise ValueError(f"不支持的数据渠道：{provider}")
    return normalized


def _normalize_mode(mode: str | None) -> str:
    """把请求方传入的 mode 归一为合法值，None/空/未知值统一视为 single。"""

    candidate = str(mode or _DEFAULT_SYNC_MODE).strip().lower() or _DEFAULT_SYNC_MODE
    if candidate not in _VALID_SYNC_MODES:
        raise ValueError(
            f"不支持的同步模式：{mode}。当前仅支持 {'/'.join(_VALID_SYNC_MODES)}。"
        )
    return candidate


def fetch_market_data_sync_options() -> dict[str, object]:
    """返回行情页同步控件需要的市场与样本池选项。"""

    runtime_config = load_market_data_runtime_config()

    from strategy_studio.domains.indicators.catalog import get_indicator_definition
    from strategy_studio.domains.signals.calculation import get_signal_definition

    source_path = str(runtime_config.source_path or "").strip()
    if source_path:
        resolved_source = Path(source_path).resolve()
        project_root = Path(__file__).resolve().parents[3]
        try:
            source_label = resolved_source.relative_to(project_root).as_posix()
        except ValueError:
            source_label = resolved_source.as_posix()
    else:
        source_label = "内置默认配置"

    runtime_summary = {
        "source": {
            "label": source_label,
            "node": "market_data_runtime",
            "is_default": not bool(source_path),
        },
        "download_intervals": list(runtime_config.download_intervals),
        "indicators": [
            {
                "key": key,
                "display_name": get_indicator_definition(key).display_name,
            }
            for key in runtime_config.indicator_keys
        ],
        "signals": [
            {
                "key": key,
                "display_name": get_signal_definition(key).display_name,
                "parameters": runtime_config.signal_parameters_for(key),
            }
            for key in runtime_config.signal_keys
        ],
        "include_short_segments": runtime_config.include_short_segments,
    }

    with managed_session() as session:
        daily_coverage_symbols = list_active_daily_coverage_symbols(session)
        market_universe_counts = {
            str(row.get("market_code") or "").strip().upper(): int(row.get("symbol_count") or 0)
            for row in list_market_universe_counts(session)
        }
        available_symbol_sets = list_symbol_pools(
            session,
            default_pool_key=DEFAULT_SYNC_OPTION_SYMBOL_SET,
        )

    default_market_counts: dict[str, int] = {}
    for option in available_symbol_sets:
        if not option.get("is_default"):
            continue
        market_code = str(option.get("market_code") or "").strip().upper()
        if market_code:
            default_market_counts[market_code] = int(option.get("symbol_count") or 0)

    daily_kline_counts: dict[str, set[str]] = {}
    for coverage_symbol, exchange in daily_coverage_symbols:
        symbol = str(coverage_symbol or "").strip().upper()
        market_code = _normalize_sync_market(infer_market_code(exchange, symbol))
        if not symbol or not market_code:
            continue
        daily_kline_counts.setdefault(market_code, set()).add(symbol)

    market_labels = {"US": "美股", "HK": "港股", "CN": "A股", "JP": "日股"}
    available_markets = [
        {
            "code": code,
            "label": market_labels.get(code, code),
            "symbol_count": max(
                market_universe_counts.get(code, 0),
                len(daily_kline_counts.get(code, set())),
                default_market_counts.get(code, 0),
            ),
            "with_kline_symbol_count": len(daily_kline_counts.get(code, set())),
            "without_kline_symbol_count": max(
                market_universe_counts.get(code, 0) - len(daily_kline_counts.get(code, set())),
                0,
            ),
        }
        for code in SUPPORTED_SYNC_MARKETS
    ]
    return {
        "default_symbol_set": DEFAULT_SYNC_OPTION_SYMBOL_SET,
        "default_interval": "all",
        "workflow_mode": "pipeline",
        "runtime_config": runtime_summary,
        "available_markets": available_markets,
        "available_symbol_sets": available_symbol_sets,
    }


def sync_market_data(
    symbol: str | None,
    interval: str,
    proxy: str | None,
    period: str | None = None,
    *,
    provider: str = "yahoo",
    mode: str = _DEFAULT_SYNC_MODE,
    vipdoc_path: str | None = None,
    force: bool = False,
    limit: int | None = None,
    batch_rounds: int | None = None,
    symbol_set: str | None = None,
    market: str | None = None,
    requested_via: str | None = None,
    runtime_config: MarketDataRuntimeConfig | None = None,
    watermark_prechecked: bool = False,
    skip_derivative_calculation: bool = False,
    on_progress: "Callable[..., None] | None" = None,
) -> dict[str, object]:
    """按当前唯一维护的数据链路同步行情。

    `provider` 描述"数据从哪个渠道来"（当前仅 yahoo），`mode` 描述"本次请求以
    哪种执行模式跑"——`single` 表示按所选周期单次拉取，`pipeline` 表示 Yahoo
    工作流串行入队。工作流具体下载哪些周期、各周期 period 以及同步后重算哪些
    指标 / 信号，统一由 YAML `market_data_runtime` 指定的
    JSON 配置文件控制；不配置时默认只下载日 K。

    `vipdoc_path`、`force` 和 `batch_rounds` 保留在签名中，只用于兼容旧调用方。
    后端不再导入通达信文件、不再抓取 Tushare 公司行动，也不再生成前复权派生序列。
    """
    skip_derivative_calculation = skip_derivative_calculation or not is_module_enabled("indicators")


    normalized_provider = _normalize_provider(provider)
    normalized_mode = _normalize_mode(mode)
    normalized_batch_rounds = int(batch_rounds or 1)
    if normalized_batch_rounds <= 0:
        raise ValueError("batch_rounds 必须是正整数。")
    if normalized_batch_rounds != 1:
        raise ValueError("当前仅支持 Yahoo 同步，batch_rounds 不再生效。")
    if normalized_provider != "yahoo":
        # 防御：_normalize_provider 已经抛过 ValueError，正常流程不会落到这里。
        raise ValueError(f"不支持的数据渠道：{provider}")

    if normalized_mode == "pipeline":
        return _run_yahoo_pipeline_workflow(
            symbol=symbol,
            symbol_set=symbol_set,
            market=market,
            interval=interval,
            proxy=proxy,
            limit=limit,
            force=force,
            requested_via=requested_via,
            runtime_config=runtime_config or load_market_data_runtime_config(),
            watermark_prechecked=watermark_prechecked,
            skip_derivative_calculation=skip_derivative_calculation,
            on_progress=on_progress,
        )
    return _sync_yahoo_market_data(
        symbol=symbol,
        interval=interval,
        proxy=proxy,
        period=period,
        limit=limit,
        symbol_set=symbol_set,
        market=market,
        force=force,
        requested_via=requested_via,
        runtime_config=runtime_config or load_market_data_runtime_config(),
        skip_derivative_calculation=skip_derivative_calculation,
        on_progress=on_progress,
    )


def enqueue_market_data_sync(
    *,
    symbol: str | None,
    symbol_set: str | None,
    market: str | None,
    interval: str,
    proxy: str | None,
    period: str | None,
    provider: str = "yahoo",
    mode: str = _DEFAULT_SYNC_MODE,
    vipdoc_path: str | None = None,
    force: bool = False,
    limit: int | None = None,
    batch_rounds: int | None = None,
    requested_via: str = API_REQUESTED_VIA,
    requested_by: str = "system",
    schedule_id: str | None = None,
    manual_trigger: bool = False,
    runtime_config: MarketDataRuntimeConfig | None = None,
    derivative_pool_shards: int = 1,
    skip_derivative_calculation: bool = False,
    include_historical_pool_members: bool = False,
    task_run_key: str | None = None,
    task_run_item_id: int = 0,
    resolved_targets: tuple[SymbolSpec, ...] | None = None,
) -> dict[str, object]:
    skip_derivative_calculation = skip_derivative_calculation or not is_module_enabled("indicators")

    normalized_provider = _normalize_provider(provider)
    normalized_mode = _normalize_mode(mode)
    normalized_batch_rounds = int(batch_rounds or 1)
    if normalized_batch_rounds <= 0:
        raise ValueError("batch_rounds 必须是正整数。")
    if normalized_batch_rounds != 1:
        raise ValueError("当前仅支持 Yahoo 同步，batch_rounds 不再生效。")

    provider_definition = _QUEUE_PROVIDER_DEFINITIONS[normalized_provider]
    requested_symbol = (symbol or "").strip()
    normalized_interval = (interval or "1d").strip().lower() or "1d"
    proxy_resolution = resolve_yahoo_proxy(proxy)
    target_scope_json = {
        "provider": normalized_provider,
        "mode": normalized_mode,
        "symbol": requested_symbol,
        "symbol_set": (symbol_set or "").strip(),
        "market": _normalize_sync_market(market),
        "interval": normalized_interval,
        "proxy": proxy_resolution.proxy,
        "proxy_source": proxy_resolution.source,
        "period": (period or "").strip(),
        "include_historical_pool_members": bool(include_historical_pool_members),
    }
    if schedule_id:
        target_scope_json["schedule_id"] = schedule_id
    options_json = {
        "force": force,
        "limit": int(limit or 0),
        "batch_rounds": normalized_batch_rounds,
        "manual_trigger": manual_trigger,
        "mode": normalized_mode,
        "skip_derivative_calculation": bool(skip_derivative_calculation),
    }
    task_context = {"task_run_key": task_run_key, "task_run_item_id": task_run_item_id or 0} if task_run_key else {}
    options_json.update(task_context)
    if runtime_config is not None:
        options_json["runtime_config"] = runtime_config.to_summary()
    normalized_derivative_pool_shards = max(1, int(derivative_pool_shards or 1))
    if normalized_derivative_pool_shards > 1:
        options_json["derivative_pool_shards"] = normalized_derivative_pool_shards
    direct_cli_status = "waiting" if requested_via == "cli-direct" else "queued"
    watermark_requested_interval = ""
    if normalized_mode == "pipeline":
        watermark_requested_interval = _single_interval_pipeline_watermark_interval(runtime_config)
    elif skip_derivative_calculation and normalized_interval != "all":
        watermark_requested_interval = normalized_interval

    with managed_session() as session:
        provider_row = ensure_data_provider(
            session,
            provider_key=normalized_provider,
            provider_name=str(provider_definition["provider_name"]),
            provider_type=str(provider_definition["provider_type"]),
            transport=str(provider_definition["transport"]),
            timezone=str(provider_definition["timezone"]),
            config_json=dict(provider_definition.get("config_json") or {}),
            status="active",
        )
        # `job_type` 仍按历史命名习惯带 yahoo_pipeline 前缀，方便 alembic 迁移和审计回溯；
        # 真正的渠道归属由 `provider_id` 表达，模式由 `workflow_type` 表达。
        job_type = (
            "yahoo_pipeline_request" if normalized_mode == "pipeline" else f"{normalized_provider}_request"
        )
        # 市场和合约池请求在入队阶段展开为单合约子任务。父任务只负责
        # 总进度，WorkPool 永远只领取子任务，因此最多八个合约并行。
        if not requested_symbol and (target_scope_json["symbol_set"] or target_scope_json["market"]):
            target_specs = list(resolved_targets) if resolved_targets is not None else _resolve_yahoo_targets(
                session,
                symbol=None,
                symbol_set=str(target_scope_json["symbol_set"] or "") or None,
                market=str(target_scope_json["market"] or "") or None,
                limit=int(limit or 0) or None,
                include_historical_pool_members=bool(target_scope_json.get("include_historical_pool_members")),
            )
            parent_job = create_data_ingestion_job(
                session,
                provider=provider_row,
                job_type=f"{job_type}_batch",
                requested_via=requested_via,
                requested_by=requested_by,
                target_scope_json=target_scope_json,
                options_json=options_json,
                initial_status="waiting",
            )
            parent_job.workflow_type = normalized_mode
            parent_job.targets_total = len(target_specs)
            processed_symbols: set[str] = set()
            if watermark_requested_interval and not force:
                processed_symbols = list_already_processed_entities(
                    session,
                    domain="market_data",
                    process_key=MARKET_DATA_PIPELINE_PROCESS_KEY,
                    entity_keys=[spec.symbol for spec in target_specs],
                    summary_matches=(
                        {"requested_interval": watermark_requested_interval}
                        if watermark_requested_interval
                        else None
                    ),
                )
                if processed_symbols:
                    symbols_with_bars = list_symbols_with_market_data_bars(
                        session,
                        symbols=processed_symbols,
                        provider_key=normalized_provider,
                        interval=watermark_requested_interval,
                        adjustment_kind="raw",
                    )
                    processed_symbols &= symbols_with_bars
            download_specs = [spec for spec in target_specs if spec.symbol not in processed_symbols]
            derivative_specs = [] if skip_derivative_calculation else [spec for spec in target_specs if spec.symbol in processed_symbols]
            fallback_pool_key = str(target_scope_json["symbol_set"] or target_scope_json["market"] or "batch")
            derivative_groups = _group_specs_by_source_pool(derivative_specs, fallback_key=fallback_pool_key)
            child_ids: list[int] = []
            for spec in download_specs:
                source_pool_key = str(getattr(spec, "pool_key", "") or "").strip()
                source_pool_name = str(getattr(spec, "pool_name", "") or getattr(spec, "category", "") or "").strip()
                child_scope = {
                    **target_scope_json,
                    "symbol": spec.symbol,
                    "symbol_set": "",
                    "market": "",
                    "origin_symbol_set": target_scope_json["symbol_set"],
                    "origin_market": target_scope_json["market"],
                    "source_pool_key": source_pool_key,
                    "source_pool_name": source_pool_name,
                }
                child = create_data_ingestion_job(
                    session,
                    provider=provider_row,
                    job_type=job_type,
                    requested_via=requested_via,
                    requested_by=requested_by,
                    target_scope_json=child_scope,
                    options_json={**options_json, "watermark_prechecked": True},
                    initial_status=direct_cli_status,
                )
                child.parent_job_id = parent_job.id
                child.workflow_type = normalized_mode
                child.targets_total = 1
                child.summary_json = {
                    **task_context,
                    "batch_parent_id": parent_job.id,
                    "target_symbol": spec.symbol,
                    "source_pool_key": source_pool_key,
                    "source_pool_name": source_pool_name,
                }
                child_ids.append(child.id)
            for pool_key, pool_name, pool_specs in derivative_groups:
                pool_shards = _split_specs_for_derivative_pool(
                    pool_specs,
                    max_shards=normalized_derivative_pool_shards,
                )
                for shard_index, shard_specs in enumerate(pool_shards, start=1):
                    pool_symbols = [spec.symbol for spec in shard_specs]
                    shard_key = pool_key if len(pool_shards) == 1 else f"{pool_key}#{shard_index}"
                    child_scope = {
                        **target_scope_json,
                        "symbol": "",
                        "symbol_set": "",
                        "market": "",
                        "origin_symbol_set": target_scope_json["symbol_set"],
                        "origin_market": target_scope_json["market"],
                        "source_pool_key": pool_key,
                        "source_pool_name": pool_name,
                        "symbols": pool_symbols,
                        "pool_shard_index": shard_index,
                        "pool_shard_total": len(pool_shards),
                    }
                    child = create_data_ingestion_job(
                        session,
                        provider=provider_row,
                        job_type=POOL_DERIVATIVE_RECALC_JOB_TYPE,
                        requested_via=requested_via,
                        requested_by=requested_by,
                        target_scope_json=child_scope,
                        options_json=options_json,
                        initial_status=direct_cli_status,
                    )
                    child.parent_job_id = parent_job.id
                    child.workflow_type = "derivative_pool"
                    child.targets_total = len(pool_symbols)
                    child.summary_json = {
                        **task_context,
                        "batch_parent_id": parent_job.id,
                        "source_pool_key": pool_key,
                        "source_pool_name": pool_name,
                        "source_pool_shard_key": shard_key,
                        "pool_shard_index": shard_index,
                        "pool_shard_total": len(pool_shards),
                        "symbols_total": len(pool_symbols),
                        "symbols_processed": 0,
                        "symbols_download_skipped_by_watermark": len(pool_symbols),
                        "download_skipped_symbols_by_watermark": pool_symbols[:100],
                        "worker_stage": "queued",
                    }
                    child_ids.append(child.id)
            parent_job.summary_json = {
                **task_context,
                "queued_request": True,
                "batch": True,
                "child_ingestion_job_ids": child_ids,
                "symbols_total": len(target_specs),
                "symbols_processed": 0,
                "watermark_prechecked": bool(watermark_requested_interval and not force),
                "symbols_download_required": len(download_specs),
                "symbols_download_skipped_by_watermark": len(target_specs) - len(download_specs),
                "derivative_pool_jobs": len(derivative_groups),
            }
            if skip_derivative_calculation:
                parent_job.summary_json = {
                    **dict(parent_job.summary_json or {}),
                    "skip_derivative_calculation": True,
                    "worker_stage": "raw_download_batch",
                }
                if not child_ids:
                    parent_job.status = "skipped"
                    parent_job.targets_completed = len(target_specs)
                    parent_job.completed_at = datetime.now(UTC)
                    parent_job.summary_json = {
                        **dict(parent_job.summary_json or {}),
                        "symbols_processed": len(target_specs),
                        "stage_message": f"原始K线已存在，跳过下载：{len(target_specs)}/{len(target_specs)}",
                    }
            session.commit()
            # 子任务 3：投递新任务后立即失效首屏 / 概览缓存，让前端下次轮询
            # 看到最新父任务 / 子任务状态。
            from strategy_studio.domains.market_data.service import (
                invalidate_market_data_page_summary_cache,
            )
            invalidate_market_data_page_summary_cache()
            return {
                "provider": normalized_provider,
                "mode": normalized_mode,
                "ingestion_job_id": parent_job.id,
                "child_ingestion_job_ids": child_ids,
                "status": str(getattr(parent_job, "status", "") or "waiting"),
                "symbols_total": len(target_specs),
                "symbols_download_required": len(download_specs),
                "symbols_download_skipped_by_watermark": len(target_specs) - len(download_specs),
                "target_symbol": "",
                "interval": normalized_interval,
                "requested_via": requested_via,
                "market": target_scope_json["market"],
                "symbol_set": target_scope_json["symbol_set"],
                "schedule_id": schedule_id or "",
                "skip_derivative_calculation": bool(skip_derivative_calculation),
            }
        ingestion_job = create_data_ingestion_job(
            session,
            provider=provider_row,
            job_type=job_type,
            requested_via=requested_via,
            requested_by=requested_by,
            target_scope_json=target_scope_json,
            options_json=options_json,
            initial_status=direct_cli_status,
        )
        ingestion_job.workflow_type = normalized_mode
        ingestion_job.targets_total = 1
        ingestion_job.summary_json = {
            **task_context,
            "queued_request": True,
            "requested_provider": normalized_provider,
            "requested_mode": normalized_mode,
            "requested_symbol": requested_symbol,
            "requested_interval": normalized_interval,
            "requested_symbol_set": target_scope_json["symbol_set"],
            "requested_market": target_scope_json["market"],
            "schedule_id": schedule_id or "",
            "manual_trigger": manual_trigger,
        }
        session.commit()
        # 子任务 3：新任务入队后立即失效首屏 / 概览缓存，让前端下次轮询看到最新状态。
        from strategy_studio.domains.market_data.service import (
            invalidate_market_data_page_summary_cache,
        )
        invalidate_market_data_page_summary_cache()
        return {
            "provider": normalized_provider,
            "mode": normalized_mode,
            "ingestion_job_id": ingestion_job.id,
            "status": direct_cli_status,
            "target_symbol": requested_symbol,
            "interval": normalized_interval,
            "requested_via": requested_via,
            "market": target_scope_json["market"],
            "schedule_id": schedule_id or "",
        }


def enqueue_market_universe_refresh(
    *,
    market: str,
    force: bool = True,
    max_symbols: int | None = None,
    requested_via: str = API_REQUESTED_VIA,
    requested_by: str = "system",
    task_run_key: str | None = None,
    task_run_item_id: int = 0,
) -> dict[str, object]:
    """把市场合约代码拉取包装成统一导入任务。"""

    normalized_market = _normalize_sync_market(market)
    if normalized_market not in SUPPORTED_SYNC_MARKETS:
        raise ValueError(f"暂不支持的市场代码：{market}")

    discovery_provider = "eastmoney" if normalized_market == "CN" else "yahoo"
    provider_definition = _QUEUE_PROVIDER_DEFINITIONS["yahoo"]
    target_scope_json = {
        "provider": discovery_provider,
        "market": normalized_market,
        "mode": "refresh",
    }
    options_json = {
        "force": bool(force),
        "max_symbols": int(max_symbols or 0),
        "refresh_kind": "market_universe",
    }
    task_context = {"task_run_key": task_run_key, "task_run_item_id": task_run_item_id or 0} if task_run_key else {}
    options_json.update(task_context)
    initial_status = "waiting" if requested_via == "cli-direct" else "queued"

    with managed_session() as session:
        provider_row = ensure_data_provider(
            session,
            provider_key=discovery_provider,
            provider_name=(
                "东方财富"
                if discovery_provider == "eastmoney"
                else str(provider_definition["provider_name"])
            ),
            provider_type=str(provider_definition["provider_type"]),
            transport=str(provider_definition["transport"]),
            timezone=str(provider_definition["timezone"]),
            config_json=dict(provider_definition.get("config_json") or {}),
            status="active",
        )
        ingestion_job = create_data_ingestion_job(
            session,
            provider=provider_row,
            job_type=MARKET_UNIVERSE_REFRESH_JOB_TYPE,
            requested_via=requested_via,
            requested_by=requested_by,
            target_scope_json=target_scope_json,
            options_json=options_json,
            initial_status=initial_status,
        )
        ingestion_job.workflow_type = "single"
        ingestion_job.targets_total = 1
        ingestion_job.summary_json = {
            **task_context,
            "queued_request": True,
            "requested_provider": discovery_provider,
            "requested_mode": "refresh",
            "requested_market": normalized_market,
            "manual_trigger": requested_via == API_REQUESTED_VIA,
            "refresh_kind": "market_universe",
        }
        session.commit()
        # 子任务 3：市场合约代码刷新入队后失效首屏 / 概览缓存。
        from strategy_studio.domains.market_data.service import (
            invalidate_market_data_page_summary_cache,
        )
        invalidate_market_data_page_summary_cache()
        return {
            "provider": discovery_provider,
            "job_type": MARKET_UNIVERSE_REFRESH_JOB_TYPE,
            "ingestion_job_id": ingestion_job.id,
            "status": initial_status,
            "requested_via": requested_via,
            "market": normalized_market,
            "force": bool(force),
        }


def enqueue_macro_sync(
    *,
    category: str,
    requested_via: str = API_REQUESTED_VIA,
    requested_by: str = "system",
) -> dict[str, object]:
    """将宏观全量同步包装成统一导入任务，异步执行并支持进度追踪。

    与价格同步共用 DataIngestionJob 体系，前端可在"同步历史"列表中观察
    逐序列执行进度（targets_completed / targets_total）。
    """

    from strategy_studio.domains.macro_data.service import MACRO_SYNC_CATEGORY_SERIES_KEYS

    normalized_category = str(category or "").strip().lower()
    if normalized_category not in MACRO_SYNC_CATEGORY_SERIES_KEYS:
        raise ValueError(f"不支持的宏观同步分类：{category}")
    series_keys = list(MACRO_SYNC_CATEGORY_SERIES_KEYS[normalized_category])
    category_label = "汇率" if normalized_category == "fx" else "国债收益率"

    target_scope_json = {
        "category": normalized_category,
        "series_keys": series_keys,
    }
    options_json = {
        "category": normalized_category,
    }

    with managed_session() as session:
        ingestion_job = create_data_ingestion_job(
            session,
            provider=None,  # 宏观数据不走 Yahoo provider
            job_type=MACRO_SYNC_JOB_TYPE,
            requested_via=requested_via,
            requested_by=requested_by,
            target_scope_json=target_scope_json,
            options_json=options_json,
            initial_status="queued",
        )
        ingestion_job.workflow_type = "single"
        ingestion_job.targets_total = len(series_keys)
        ingestion_job.summary_json = {
            "queued_request": True,
            "category": normalized_category,
            "category_label": category_label,
            "series_keys": series_keys,
            "manual_trigger": True,
        }
        session.commit()
        # 子任务 3：宏观同步入队后失效 chart summary / 序列目录缓存。
        from strategy_studio.domains.macro_data.service import (
            invalidate_macro_chart_summary_cache,
        )
        invalidate_macro_chart_summary_cache()
        from strategy_studio.domains.market_data.service import (
            invalidate_market_data_page_summary_cache,
        )
        invalidate_market_data_page_summary_cache()
        return {
            "ingestion_job_id": ingestion_job.id,
            "category": normalized_category,
            "series_keys": series_keys,
            "status": "queued",
        }


def enqueue_coverage_rebuild(
    *,
    requested_via: str = API_REQUESTED_VIA,
    requested_by: str = "system",
) -> dict[str, object]:
    """将覆盖摘要全量重建包装成统一导入任务，异步执行并支持进度追踪。

    重建过程从 K 线事实表重新聚合覆盖摘要，修复增量更新可能丢失的数据。
    """

    with managed_session() as session:
        ingestion_job = create_data_ingestion_job(
            session,
            provider=None,
            job_type=COVERAGE_REBUILD_JOB_TYPE,
            requested_via=requested_via,
            requested_by=requested_by,
            target_scope_json={},
            options_json={},
            initial_status="queued",
        )
        ingestion_job.workflow_type = "single"
        ingestion_job.targets_total = 1
        ingestion_job.summary_json = {
            "queued_request": True,
            "manual_trigger": True,
        }
        session.commit()
        return {
            "ingestion_job_id": ingestion_job.id,
            "status": "queued",
        }


def _execute_coverage_rebuild_job(job_id: int) -> dict[str, object]:
    """Worker 执行覆盖摘要全量重建任务。

    从 K 线事实表重新聚合 MarketDataCoverageSummary，
    修复增量更新因 ORM 关系未加载等原因静默失败导致的摘要漂移。
    """

    from strategy_studio.persistence.repositories.market_data import rebuild_market_data_coverage_summaries

    with managed_session() as session:
        result = rebuild_market_data_coverage_summaries(session)
        # 更新 job 进度
        job = session.get(DataIngestionJob, job_id)
        if job is not None:
            job.targets_completed = 1
            job.rows_inserted = int(result.get("total") or 0)
            job.summary_json = {
                **dict(job.summary_json or {}),
                "rebuild_result": result,
            }
        session.commit()
        # 子任务 3：覆盖摘要重建完成后失效首屏 / 概览 / 覆盖缓存。
        from strategy_studio.domains.market_data.service import (
            invalidate_market_data_page_summary_cache,
        )
        invalidate_market_data_page_summary_cache()

    return {
        "rebuild_result": result,
    }


def execute_next_market_data_job(
    worker_name: str | None = None,
    preferred_job_id: int | None = None,
    on_progress: "Callable[..., None] | None" = None,
    *,
    lease_token: str | None = None,
) -> int | None:
    if lease_token and preferred_job_id is None:
        raise ValueError("租约执行必须指定任务 ID。")
    lease = TaskLease("market_data", preferred_job_id, lease_token) if lease_token else current_task_lease()
    with task_lease_scope(lease):
        return _execute_market_data_job(worker_name, preferred_job_id, on_progress, lease_token=lease_token)


def _execute_market_data_job(
    worker_name: str | None,
    preferred_job_id: int | None,
    on_progress: "Callable[..., None] | None",
    *,
    lease_token: str | None,
) -> int | None:
    with managed_session() as session:
        if preferred_job_id is not None:
            job = session.get(DataIngestionJob, preferred_job_id)
            if job is None:
                return None
            lease_matches = job.status == "running" and bool(lease_token) and job.lease_owner == lease_token
            if lease_token and not lease_matches:
                raise LeaseLostError(f"行情任务租约已失效: {preferred_job_id}")
            if not lease_matches and job.status not in {"queued", "waiting"}:
                return None
            if job.status in {"queued", "waiting"}:
                job.status = "running"
                job.started_at = job.started_at or datetime.now(UTC)
                job.lease_owner = worker_name or ""
                job.lease_expires_at = None
        else:
            job = claim_next_queued_ingestion_job(session, requested_via=API_REQUESTED_VIA)
        if job is None:
            return None
        job_snapshot = EnqueuedMarketDataJobSnapshot(
            id=int(job.id),
            parent_job_id=int(job.parent_job_id) if job.parent_job_id is not None else None,
            job_type=str(job.job_type or ""),
            workflow_type=str(job.workflow_type or ""),
            requested_via=str(job.requested_via or ""),
            target_scope_json=dict(job.target_scope_json or {}),
            options_json=dict(job.options_json or {}),
        )
        logger.info(
            "Worker 领取行情任务: queue_job={} parent_job={} job_type={} workflow={} worker={} requested_via={} {}",
            job_snapshot.id,
            job_snapshot.parent_job_id or 0,
            job_snapshot.job_type,
            _compact_log_value(job_snapshot.workflow_type),
            worker_name or "",
            _compact_log_value(job_snapshot.requested_via),
            _format_market_data_target_summary(job_snapshot.target_scope_json, options_json=job_snapshot.options_json),
        )
        job.summary_json = {
            **dict(job.summary_json or {}),
            "worker_name": worker_name or "",
            "worker_stage": "running",
        }
        session.commit()

    # 透传合约池 / 市场批量的顶层父任务 ID：worker 内部展开的孙/曾孙任务
    # （yahoo_pipeline_workflow / yahoo_sync）需要挂到顶层父任务下，避免
    # 前端「同步历史」聚合时把孙/曾孙任务识别为孤儿、挤掉父任务卡片。
    token = _ACTIVE_ENQUEUED_MARKET_DATA_JOB_ID.set(job_snapshot.id)
    outer_parent_token = _OUTER_PARENT_JOB_ID.set(job_snapshot.parent_job_id)
    try:
        try:
            if job_snapshot.job_type == DERIVATIVE_RECALCULATION_JOB_TYPE:
                result = execute_derivative_recalculation_job(job_snapshot.id, worker_name=worker_name)
            elif job_snapshot.job_type == POOL_DERIVATIVE_RECALC_JOB_TYPE:
                result = _execute_pool_derivative_recalculation_job(
                    job_snapshot.id,
                    target_scope_json=job_snapshot.target_scope_json,
                    options_json=job_snapshot.options_json,
                    on_progress=on_progress,
                )
            elif job_snapshot.job_type == MARKET_UNIVERSE_REFRESH_JOB_TYPE:
                result = _execute_market_universe_refresh_job(
                    target_scope_json=job_snapshot.target_scope_json,
                    options_json=job_snapshot.options_json,
                )
            elif job_snapshot.job_type == MACRO_SYNC_JOB_TYPE:
                result = _execute_macro_sync_job(
                    job_snapshot.id,
                    target_scope_json=job_snapshot.target_scope_json,
                )
            elif job_snapshot.job_type == COVERAGE_REBUILD_JOB_TYPE:
                result = _execute_coverage_rebuild_job(job_snapshot.id)
            else:
                resolved_mode = str(
                    job_snapshot.target_scope_json.get("mode")
                    or job_snapshot.options_json.get("mode")
                    or ("pipeline" if job_snapshot.workflow_type == "pipeline" else "single")
                )
                result = sync_market_data(
                    symbol=str(job_snapshot.target_scope_json.get("symbol") or "") or None,
                    symbol_set=str(job_snapshot.target_scope_json.get("symbol_set") or "") or None,
                    market=str(job_snapshot.target_scope_json.get("market") or "") or None,
                    interval=str(job_snapshot.target_scope_json.get("interval") or "1d"),
                    proxy=str(job_snapshot.target_scope_json.get("proxy") or "") or None,
                    period=str(job_snapshot.target_scope_json.get("period") or "") or None,
                    provider=str(job_snapshot.target_scope_json.get("provider") or "yahoo"),
                    mode=resolved_mode,
                    force=bool(job_snapshot.options_json.get("force")),
                    limit=int(job_snapshot.options_json.get("limit") or 0) or None,
                    batch_rounds=int(job_snapshot.options_json.get("batch_rounds") or 1),
                    runtime_config=market_data_runtime_config_from_summary(
                        job_snapshot.options_json.get("runtime_config")
                    ),
                    watermark_prechecked=bool(job_snapshot.options_json.get("watermark_prechecked")),
                    skip_derivative_calculation=bool(job_snapshot.options_json.get("skip_derivative_calculation")),
                    on_progress=on_progress,
                )
        except LeaseLostError:
            raise
        except InterruptedError as exc:
            _finalize_enqueued_market_data_job_success(
                job_snapshot.id, {"status": "cancelled", "error_message": str(exc)}, worker_name=worker_name,
            )
            raise
        except Exception as exc:
            _finalize_enqueued_market_data_job_failure(job_snapshot.id, str(exc), worker_name=worker_name)
            return job_snapshot.id

        _finalize_enqueued_market_data_job_success(job_snapshot.id, result, worker_name=worker_name)
        return job_snapshot.id
    finally:
        _ACTIVE_ENQUEUED_MARKET_DATA_JOB_ID.reset(token)
        _OUTER_PARENT_JOB_ID.reset(outer_parent_token)


def _execute_pool_derivative_recalculation_job(
    job_id: int,
    *,
    target_scope_json: dict[str, object],
    options_json: dict[str, object],
    on_progress: "Callable[..., None] | None" = None,
) -> dict[str, object]:
    """按合约池批量加载 K 线、内存计算派生数据，并在单事务中落库。"""

    symbols = [
        str(item).strip().upper()
        for item in target_scope_json.get("symbols") or []
        if str(item).strip()
    ]
    pool_key = str(target_scope_json.get("source_pool_key") or "batch").strip()
    pool_name = str(target_scope_json.get("source_pool_name") or pool_key).strip()
    runtime_config = (
        market_data_runtime_config_from_summary(options_json.get("runtime_config"))
        or load_market_data_runtime_config()
    )
    return _run_pool_derivative_batch(
        symbols=symbols,
        pool_key=pool_key,
        pool_name=pool_name,
        runtime_config=runtime_config,
        compute_workers=int(options_json.get("compute_workers") or 1),
        on_progress=on_progress,
        job_id=job_id,
        download_skipped_by_watermark=True,
    )


def _execute_market_universe_refresh_job(
    *,
    target_scope_json: dict[str, object],
    options_json: dict[str, object],
) -> dict[str, object]:
    """执行单市场 Yahoo 合约代码拉取，并返回统一任务摘要。"""

    normalized_market = _normalize_sync_market(target_scope_json.get("market"))
    if normalized_market not in SUPPORTED_SYNC_MARKETS:
        raise ValueError(f"暂不支持的市场代码：{target_scope_json.get('market')}")

    max_symbols = int(options_json.get("max_symbols") or 0) or None
    result = refresh_market_universe(
        market=normalized_market,
        force=bool(options_json.get("force")),
        max_symbols=max_symbols,
        create_job_record=False,
    )
    return {
        **result,
        "provider": "yahoo",
        "market": normalized_market,
        "status": "succeeded",
        "error_message": "",
    }


def _execute_macro_sync_job(
    job_id: int,
    *,
    target_scope_json: dict[str, object],
) -> dict[str, object]:
    """Worker 执行宏观全量同步任务。

    逐序列调用 sync_macro_series()，每完成一个序列更新 job 的
    targets_completed 进度计数器，使前端轮询能观察到执行进展。
    单序列失败不中断后续序列，最终汇总状态为 succeeded 或 partially_failed。
    """

    from strategy_studio.domains.macro_data.service import sync_macro_series

    category = str(target_scope_json.get("category") or "").strip()
    series_keys_raw = target_scope_json.get("series_keys") or []
    series_keys: list[str] = [str(k) for k in series_keys_raw if k]
    if not series_keys:
        raise ValueError("宏观同步任务缺少 series_keys。")

    results: list[dict[str, object]] = []
    failed_count = 0
    skipped_count = 0
    total_rows_inserted = 0
    total_rows_updated = 0

    for index, series_key in enumerate(series_keys):
        try:
            item_result = sync_macro_series(series_key)
            results.append(item_result)
            if str(item_result.get("status") or "") == "skipped":
                skipped_count += 1
            total_rows_inserted += int(item_result.get("rows_inserted") or 0)
            total_rows_updated += int(item_result.get("rows_updated") or 0)
        except Exception as exc:
            failed_count += 1
            results.append({
                "series_key": series_key,
                "status": "failed",
                "error_message": str(exc),
                "rows_inserted": 0,
                "rows_updated": 0,
            })
        # 每完成一个序列，更新 job 进度，让前端轮询能观察到进展
        with managed_session() as session:
            job = session.get(DataIngestionJob, job_id)
            if job is not None:
                job.targets_completed = index + 1
                job.rows_inserted = total_rows_inserted
                job.rows_updated = total_rows_updated
                job.error_count = failed_count
                job.summary_json = {
                    **dict(job.summary_json or {}),
                    "series_total": len(series_keys),
                    "series_processed": index + 1,
                    "series_skipped_by_process_date": skipped_count,
                    "current_series_key": series_key,
                }
                session.commit()

    overall_status = "succeeded" if failed_count == 0 else "partially_failed"
    if failed_count == 0 and skipped_count == len(series_keys):
        overall_status = "skipped"
    error_message = ""
    if failed_count > 0:
        failed_keys = [r.get("series_key") for r in results if r.get("status") == "failed"]
        error_message = f"{failed_count}/{len(series_keys)} 条序列同步失败：{', '.join(str(k) for k in failed_keys)}"

    return {
        "status": overall_status,
        "category": category,
        "series_count": len(series_keys),
        "failed_count": failed_count,
        "skipped_count": skipped_count,
        "series_skipped_by_process_date": skipped_count,
        "series_eligible": max(0, len(series_keys) - skipped_count),
        "rows_inserted": total_rows_inserted,
        "rows_updated": total_rows_updated,
        "results": results,
        "error_message": error_message,
    }


def _normalize_summary_value(value: object) -> object:
    if isinstance(value, dict):
        return {str(key): _normalize_summary_value(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_normalize_summary_value(item) for item in value]
    if isinstance(value, tuple):
        return [_normalize_summary_value(item) for item in value]
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, pd.Timestamp):
        return value.isoformat(sep=" ")
    if isinstance(value, datetime):
        return value.isoformat(sep=" ")
    if hasattr(value, "item"):
        return value.item()
    return value


def _format_market_data_target_summary(
    target_scope_json: dict[str, object],
    *,
    options_json: dict[str, object] | None = None,
) -> str:
    options = dict(options_json or {})
    return (
        f"mode={_compact_log_value(target_scope_json.get('mode'))} "
        f"symbol={_compact_log_value(target_scope_json.get('symbol'))} "
        f"market={_compact_log_value(target_scope_json.get('market'))} "
        f"symbol_set={_compact_log_value(target_scope_json.get('symbol_set'))} "
        f"interval={_compact_log_value(target_scope_json.get('interval'))} "
        f"period={_compact_log_value(target_scope_json.get('period'))} "
        f"limit={_compact_log_value(options.get('limit') or target_scope_json.get('limit'))} "
        f"force={bool(options.get('force'))}"
    )


def _finalize_enqueued_market_data_job_success(
    job_id: int,
    result: dict[str, object],
    *,
    worker_name: str | None = None,
) -> None:
    child_ingestion_job_ids = _collect_child_ingestion_job_ids(result)
    normalized_summary = _normalize_summary_value(result)
    with managed_session() as session:
        job = session.get(DataIngestionJob, job_id)
        if job is None:
            return
        normalized_status = str(result.get("status") or "completed")
        job.status = normalized_status
        workflow_results = list(result.get("workflow_results") or []) if isinstance(result.get("workflow_results"), list) else []
        # Pipeline 队列任务的外层目标数代表内部步骤数，避免 CLI 长时间只看到 0/1。
        if workflow_results:
            job.targets_total = max(len(workflow_results), int(job.targets_total or 0), 1)
            job.targets_completed = job.targets_total
        # 多目标任务（如宏观同步）在执行过程中已逐步更新 targets_completed；
        # 其他单目标任务此处设置默认完成值。
        elif int(job.targets_total or 0) <= 1:
            job.targets_total = 1
            job.targets_completed = 1
        job.rows_inserted = int(
            result.get("series_bars_inserted")
            or result.get("bars_inserted")
            or result.get("inserted")
            or result.get("rows_inserted")
            or 0
        )
        job.rows_updated = int(
            result.get("series_bars_updated")
            or result.get("bars_updated")
            or result.get("updated")
            or result.get("rows_updated")
            or 0
        )
        job.error_count = 0 if normalized_status in {"succeeded", "completed", "skipped", "cancelled"} else max(1, int(job.error_count or 0))
        job.error_message = str(result.get("error_message") or "")
        job.completed_at = datetime.now(UTC)
        job.summary_json = {
            **dict(job.summary_json or {}),
            **dict(normalized_summary if isinstance(normalized_summary, dict) else {}),
            "child_ingestion_job_ids": child_ingestion_job_ids,
            "ingestion_job_ids": child_ingestion_job_ids,
            "worker_name": worker_name or "",
            "worker_stage": "completed",
        }
        _refresh_ingestion_parent(session, job.parent_job_id)
        session.commit()
        logger.info(
            "行情队列任务收尾: queue_job={} parent_job={} worker={} requested_via={} workflow={} status={} "
            "bars_inserted={} bars_updated={} child_runs={} target={}",
            job.id,
            getattr(job, "parent_job_id", None) or 0,
            worker_name or "",
            _compact_log_value(getattr(job, "requested_via", "")),
            _compact_log_value(getattr(job, "workflow_type", "")),
            normalized_status,
            int(job.rows_inserted or 0),
            int(job.rows_updated or 0),
            _summarize_job_id_list(child_ingestion_job_ids),
            _format_market_data_target_summary(dict(job.target_scope_json or {}), options_json=dict(job.options_json or {})),
        )


def _finalize_enqueued_market_data_job_failure(job_id: int, error_message: str, *, worker_name: str | None = None) -> None:
    with managed_session() as session:
        job = session.get(DataIngestionJob, job_id)
        if job is None:
            return
        job.status = "failed"
        job.targets_total = max(int(job.targets_total or 0), 1)
        if job.targets_total <= 1:
            job.targets_completed = 1
        else:
            job.targets_completed = max(int(job.targets_completed or 0), 0)
        job.error_count = max(1, int(job.error_count or 0))
        job.error_message = error_message
        job.completed_at = datetime.now(UTC)
        job.summary_json = {**dict(job.summary_json or {}), "worker_name": worker_name or "", "worker_stage": "failed"}
        _refresh_ingestion_parent(session, job.parent_job_id)
        session.commit()
        logger.info(
            "行情队列任务收尾: queue_job={} parent_job={} worker={} requested_via={} workflow={} status=failed "
            "bars_inserted={} bars_updated={} child_runs=- error={} target={}",
            job.id,
            getattr(job, "parent_job_id", None) or 0,
            worker_name or "",
            _compact_log_value(getattr(job, "requested_via", "")),
            _compact_log_value(getattr(job, "workflow_type", "")),
            int(job.rows_inserted or 0),
            int(job.rows_updated or 0),
            _compact_log_value(error_message),
            _format_market_data_target_summary(dict(job.target_scope_json or {}), options_json=dict(job.options_json or {})),
        )


