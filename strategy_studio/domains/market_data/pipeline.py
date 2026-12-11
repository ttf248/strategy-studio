"""行情多周期工作流和派生协调。"""
from __future__ import annotations

from typing import Callable

from strategy_studio.domains.market_data.yahoo_sync import (
    _compact_log_value,
    _mark_pipeline_symbol_processed,
    _single_interval_pipeline_watermark_interval,
    _sync_yahoo_market_data,
)
from strategy_studio.domains.market_data.execution_context import (
    _ACTIVE_ENQUEUED_MARKET_DATA_JOB_ID,
    _OUTER_PARENT_JOB_ID,
    _current_enqueued_market_data_job_cancel_message,
    _is_current_enqueued_market_data_job_cancel_requested,
    _update_active_pipeline_parent_progress,
)
from strategy_studio.domains.market_data.targets import (
    DEFAULT_SYNC_OPTION_SYMBOL_SET,
    _normalize_sync_market,
    _resolve_yahoo_targets,
)
from datetime import UTC, datetime
from time import perf_counter
from loguru import logger
from strategy_studio.persistence.session import managed_session
from strategy_studio.persistence.repositories.job_leases import LeaseLostError
from strategy_studio.core.proxy import resolve_yahoo_proxy
from strategy_studio.persistence.repositories.market_data import (
    create_data_ingestion_job,
    create_data_ingestion_job_item,
    ensure_data_provider,
)
from strategy_studio.domains.market_data.derivatives import recalculate_all_derivatives_for_symbol
from strategy_studio.domains.market_data.runtime_config import (
    MarketDataRuntimeConfig,
    load_market_data_runtime_config,
)
from strategy_studio.domains.market_data.job_summary import summary_failure_counts as _summary_failure_counts
from strategy_studio.domains.watermarks.service import (
    MARKET_DATA_PIPELINE_PROCESS_KEY,
    list_already_processed_entities,
    processing_success_dates,
)
from strategy_studio.core.symbols import SymbolSpec

YAHOO_PIPELINE_INTERVALS = ("all",)

API_REQUESTED_VIA = "api"

def _summarize_job_id_list(values: list[int] | tuple[int, ...], *, limit: int = 6) -> str:
    normalized = [int(value) for value in values if int(value) > 0]
    if not normalized:
        return "-"
    if len(normalized) <= limit:
        return "[" + ",".join(str(value) for value in normalized) + "]"
    head = ",".join(str(value) for value in normalized[:limit])
    return f"[{head},... total={len(normalized)}]"

def _collect_child_ingestion_job_ids(result: dict[str, object]) -> list[int]:
    collected: list[int] = []
    direct_job_id = result.get("ingestion_job_id")
    if direct_job_id:
        collected.append(int(direct_job_id))
    for raw_value in result.get("ingestion_job_ids") or []:
        current_id = int(raw_value)
        if current_id not in collected:
            collected.append(current_id)
    return collected

def _summarize_pipeline_timing(workflow_results: list[dict[str, object]]) -> dict[str, object]:
    totals: dict[str, float] = {
        "download_seconds": 0.0,
        "raw_sync_seconds": 0.0,
        "derivative_seconds": 0.0,
        "total_seconds": 0.0,
        "frame_seconds": 0.0,
        "indicator_seconds": 0.0,
        "signal_seconds": 0.0,
    }
    for step_result in workflow_results:
        timing = dict(step_result.get("timing") or {})
        for key in totals:
            totals[key] += float(timing.get(key) or 0.0)
    return {key: round(value, 3) for key, value in totals.items()}

def _recalculate_watermark_skipped_derivatives(
    *,
    specs: list[SymbolSpec],
    interval: str,
    on_progress=None,
) -> dict[str, object]:
    """对今日已下载的标的从数据库全量重算指标、信号和信号闭环。"""

    recalculated = 0
    skipped_fresh = 0
    failed = 0
    first_error = ""
    started_at = perf_counter()
    total_frame_seconds = 0.0
    total_indicator_seconds = 0.0
    total_signal_seconds = 0.0
    symbol_timings: list[dict[str, object]] = []
    for index, spec in enumerate(specs, start=1):
        symbol = spec.symbol
        if on_progress is not None:
            on_progress(
                symbol,
                index - 1,
                len(specs),
                {
                    "phase": "derivatives_database",
                    "stage_message": f"{symbol} {interval} 今日K线已下载，跳过下载并从数据库重算指标/信号/闭环",
                },
            )
        current_error = ""
        symbol_started_at = perf_counter()
        try:
            result = recalculate_all_derivatives_for_symbol(symbol=symbol, interval=interval)
            if str(result.get("status") or "") == "skipped":
                skipped_fresh += 1
            else:
                recalculated += 1
            sym_timing = dict(result.get("timing") or {})
            symbol_timings.append({
                "symbol": symbol,
                "interval": interval,
                "download_seconds": 0.0,
                "raw_sync_seconds": 0.0,
                "derivative_seconds": round(perf_counter() - symbol_started_at, 3),
                "derivative_frame_seconds": sym_timing.get("frame_seconds", 0.0),
                "indicator_seconds": sym_timing.get("indicator_seconds", 0.0),
                "signal_seconds": sym_timing.get("signal_seconds", 0.0),
                "frame_source": str(result.get("frame_source") or "database"),
                "frame_rows": int(result.get("frame_rows") or 0),
                "total_seconds": round(perf_counter() - symbol_started_at, 3),
                "bars_inserted": 0,
                "bars_updated": 0,
                "bars_deleted": 0,
                "derivative_rows_upserted": int(result.get("rows_upserted") or 0),
            })
            total_frame_seconds += float(sym_timing.get("frame_seconds") or 0.0)
            total_indicator_seconds += float(sym_timing.get("indicator_seconds") or 0.0)
            total_signal_seconds += float(sym_timing.get("signal_seconds") or 0.0)
        except (LeaseLostError, InterruptedError):
            raise
        except Exception as exc:
            current_error = str(exc)
            failed += 1
            if not first_error:
                first_error = current_error
        if on_progress is not None:
            on_progress(
                symbol,
                index,
                len(specs),
                {
                    "phase": "derivatives_database_completed" if not current_error else "derivatives_database_failed",
                    "stage_message": (
                        f"{symbol} {interval} 数据库派生重算完成"
                        if not current_error
                        else f"{symbol} {interval} 数据库派生重算失败：{current_error}"
                    ),
                },
            )
    return {
        "symbols_total": len(specs),
        "symbols_recalculated": recalculated,
        "symbols_derivatives_skipped_fresh": skipped_fresh,
        "symbols_derivative_failed": failed,
        "error_message": first_error,
        "timing": {
            "derivative_seconds": round(perf_counter() - started_at, 3),
            "frame_seconds": round(total_frame_seconds, 3),
            "indicator_seconds": round(total_indicator_seconds, 3),
            "signal_seconds": round(total_signal_seconds, 3),
        },
        "symbol_timings": symbol_timings,
    }

def _run_yahoo_pipeline_workflow(
    *,
    symbol: str | None,
    symbol_set: str | None,
    market: str | None,
    interval: str,
    proxy: str | None,
    limit: int | None,
    force: bool = False,
    requested_via: str | None = None,
    runtime_config: MarketDataRuntimeConfig | None = None,
    watermark_prechecked: bool = False,
    skip_derivative_calculation: bool = False,
    on_progress: "Callable[..., None] | None" = None,
) -> dict[str, object]:
    normalized_interval = interval.strip().lower()
    if normalized_interval not in YAHOO_PIPELINE_INTERVALS:
        raise ValueError("当前 Yahoo pipeline 工作流只支持 interval=all。")
    normalized_symbol = (symbol or "").strip().upper()
    normalized_symbol_set = (symbol_set or "").strip()
    normalized_market = _normalize_sync_market(market)
    effective_runtime_config = runtime_config or load_market_data_runtime_config()
    runtime_config_hash = effective_runtime_config.fingerprint()
    watermark_requested_interval = _single_interval_pipeline_watermark_interval(
        effective_runtime_config
    )
    effective_symbol_set = normalized_symbol_set or (DEFAULT_SYNC_OPTION_SYMBOL_SET if not normalized_symbol and not normalized_market else "")
    requested_target = normalized_symbol or normalized_market or effective_symbol_set or DEFAULT_SYNC_OPTION_SYMBOL_SET
    proxy_resolution = resolve_yahoo_proxy(proxy)
    effective_proxy = proxy_resolution.proxy
    with managed_session() as target_session:
        all_target_specs = _resolve_yahoo_targets(
            target_session,
            symbol=normalized_symbol or None,
            symbol_set=effective_symbol_set or None,
            market=normalized_market or None,
            limit=limit,
        )
        all_symbols = [spec.symbol for spec in all_target_specs]
        skipped_symbol_set = set()
        if not force and not watermark_prechecked:
            skipped_symbol_set = list_already_processed_entities(
                target_session,
                domain="market_data",
                process_key=MARKET_DATA_PIPELINE_PROCESS_KEY,
                entity_keys=all_symbols,
                summary_matches=(
                    {"requested_interval": watermark_requested_interval}
                    if watermark_requested_interval
                    else None
                ),
            )
        skipped_specs = [spec for spec in all_target_specs if spec.symbol in skipped_symbol_set]
        target_specs = [spec for spec in all_target_specs if spec.symbol not in skipped_symbol_set]
    business_date, process_success_date = processing_success_dates()
    steps = list(effective_runtime_config.build_pipeline_steps())
    configured_intervals = list(effective_runtime_config.download_intervals)
    skipped_intervals = [item for item in ("1d", "15m", "1m") if item not in configured_intervals]

    with managed_session() as session:
        # pipeline workflow 自身不是数据源——所有 series 仍归 Yahoo。这里复用同一个
        # yahoo provider 行作为外层 ingestion_job 的归属，工作流模式则由 job_type
        # 和 workflow_type 字段表达。
        yahoo_provider = ensure_data_provider(
            session,
            provider_key="yahoo",
            provider_name="Yahoo Finance",
            provider_type="market_data",
            transport="api",
            timezone="UTC",
            config_json={"supports_intervals": ["1d", "15m", "1m"]},
            status="active",
        )
        # 合约池 / 市场批量的子任务在 worker 中再展开时，孙/曾孙任务必须挂在
        # 顶层 batch 父任务下，否则前端「同步历史」聚合展示时会被识别为孤儿任务，
        # 挤掉父任务卡片。Worker 路径在 execute_next_market_data_job 中通过
        # _OUTER_PARENT_JOB_ID 透传 worker job 自身的 parent_job_id。
        outer_parent_job_id = _OUTER_PARENT_JOB_ID.get()
        ingestion_job = create_data_ingestion_job(
            session,
            provider=yahoo_provider,
            job_type="yahoo_pipeline_workflow",
            requested_via=requested_via or API_REQUESTED_VIA,
            target_scope_json={
                "provider": "yahoo",
                "mode": "pipeline",
                "symbol": normalized_symbol,
                "symbol_set": effective_symbol_set,
                "market": normalized_market,
                "interval": "all",
                "limit": limit or 0,
                "symbols": [spec.symbol for spec in all_target_specs],
                "download_symbols": [spec.symbol for spec in target_specs],
            },
            options_json={
                "proxy": effective_proxy,
                "proxy_source": proxy_resolution.source,
                "mode": "pipeline",
                "download_intervals": configured_intervals,
                "runtime_config_path": effective_runtime_config.source_path,
            },
        )
        if outer_parent_job_id is not None:
            ingestion_job.parent_job_id = outer_parent_job_id
        ingestion_job.workflow_type = "pipeline"
        ingestion_job.targets_total = len(steps)
        ingestion_job.summary_json = {
            "provider_key": yahoo_provider.provider_key,
            "workflow_type": "pipeline",
            "requested_symbol": normalized_symbol,
            "requested_symbol_set": effective_symbol_set,
            "requested_market": normalized_market,
            "requested_interval": "all",
            "configured_intervals": configured_intervals,
            "skipped_intervals": skipped_intervals,
            "runtime_config_path": effective_runtime_config.source_path,
            "runtime_config_hash": runtime_config_hash,
            "symbols_total": len(all_target_specs),
            "symbols_eligible": len(target_specs),
            "symbols_derivatives_eligible": len(all_target_specs),
            "symbols_download_skipped_by_watermark": len(skipped_specs),
            "download_skipped_symbols_by_watermark": [spec.symbol for spec in skipped_specs[:100]],
            "processing_business_date": business_date.isoformat(),
            "process_success_date": process_success_date.isoformat(),
            "force": bool(force),
        }

        if not all_target_specs:
            ingestion_job.targets_total = len(all_target_specs)
            ingestion_job.targets_completed = len(all_target_specs)
            ingestion_job.completed_at = datetime.now(UTC)
            ingestion_job.status = "skipped"
            ingestion_job.summary_json = {
                **dict(ingestion_job.summary_json or {}),
                "symbols_processed": 0,
                "symbols_remaining": 0,
                "bars_inserted": 0,
                "bars_updated": 0,
                "workflow_results": [],
                "skip_reason": "process_success_date",
                "runtime_config_hash": runtime_config_hash,
            }
            session.commit()
            return {
                "provider": yahoo_provider.provider_key,
                "mode": "pipeline",
                "ingestion_job_id": ingestion_job.id,
                "ingestion_job_ids": [],
                "child_ingestion_job_ids": [],
                "interval": "all",
                "symbols_count": 0,
                "symbols_total": len(all_target_specs),
                "symbols_eligible": 0,
                "symbols_download_skipped_by_watermark": len(skipped_specs),
                "download_skipped_symbols_by_watermark": [spec.symbol for spec in skipped_specs[:100]],
                "processing_business_date": business_date.isoformat(),
                "process_success_date": process_success_date.isoformat(),
                "runtime_config_hash": runtime_config_hash,
                "bars_inserted": 0,
                "bars_updated": 0,
                "series_bars_inserted": 0,
                "series_bars_updated": 0,
                "symbol_set": effective_symbol_set,
                "market": normalized_market,
                "workflow_results": [],
                "error_message": "目标合约今日已完成处理，本次跳过。",
                "status": "skipped",
            }

        step_items: dict[str, object] = {}
        pipeline_started_at = perf_counter()
        for step in steps:
            item = create_data_ingestion_job_item(
                session,
                ingestion_job,
                item_key=f"{step['key']}:{requested_target}",
                source_symbol=requested_target,
                interval=step["interval"],
                provider=yahoo_provider,
            )
            item.details_json = {
                "provider_key": yahoo_provider.provider_key,
                "step": step["key"],
                "step_label": step["label"],
                "child_provider": step["provider"],
                "symbol_set": effective_symbol_set,
                "market": normalized_market,
                "workflow_type": "pipeline",
            }
            step_items[step["key"]] = item
        session.commit()

        bars_inserted_total = 0
        bars_updated_total = 0
        child_ingestion_job_ids: list[int] = []
        workflow_results: list[dict[str, object]] = []
        step_statuses: list[str] = []
        first_error_message = ""

        for step_index, step in enumerate(steps, start=1):
            item = step_items[step["key"]]
            step_started_at = perf_counter()
            _update_active_pipeline_parent_progress(
                step_label=str(step["label"]),
                step_key=str(step["key"]),
                step_index=step_index,
                steps_total=len(steps),
                interval=str(step["interval"]),
                completed_steps=step_index - 1,
                symbols_total=len(target_specs),
                symbols_processed=0,
            )
            logger.info(
                "Pipeline 步骤开始: run_job={} parent_job={} step={}/{} label={} interval={} symbol={} "
                "market={} symbol_set={} eligible={} skipped_today={}",
                ingestion_job.id,
                getattr(ingestion_job, "parent_job_id", None) or 0,
                step_index,
                len(steps),
                step["label"],
                step["interval"],
                normalized_symbol or "-",
                normalized_market or "-",
                effective_symbol_set or "-",
                len(target_specs),
                len(skipped_specs),
            )
            if _is_current_enqueued_market_data_job_cancel_requested():
                item.status = "cancelled"
                item.stage = "completed"
                item.error_message = _current_enqueued_market_data_job_cancel_message()
                ingestion_job.targets_completed += 1
                logger.info(
                    "Pipeline 步骤取消: run_job={} parent_job={} step={}/{} label={} interval={} reason={}",
                    ingestion_job.id,
                    getattr(ingestion_job, "parent_job_id", None) or 0,
                    step_index,
                    len(steps),
                    step["label"],
                    step["interval"],
                    item.error_message,
                )
                workflow_results.append(
                    {
                        "step": step["key"],
                        "step_label": step["label"],
                        "provider": step["provider"],
                        "interval": step["interval"],
                        "status": "cancelled",
                        "error_message": item.error_message,
                        "blocked_by": "cancel_requested",
                    }
                )
                step_statuses.append("cancelled")
                session.commit()
                continue
            try:
                # 进度回调：每处理一个 symbol，更新父任务的 summary_json，
                # 让前端能实时看到当前正在同步哪个合约。
                # 注意：必须用 _ACTIVE_ENQUEUED_MARKET_DATA_JOB_ID 获取父任务 ID，
                # 而非 ingestion_job.id（后者是 Pipeline 内部创建的子任务）。
                parent_job_id = _ACTIVE_ENQUEUED_MARKET_DATA_JOB_ID.get(None)
                current_step_label = str(step["label"])
                # 已发出的 25/50/75/100% 摘要标记，避免重复刷同一档位
                _milestone_logged: set[int] = set()
                _milestone_targets = (25, 50, 75, 100)

                def _on_symbol_progress(sym: str, done: int, total: int, details: dict[str, object] | None = None) -> None:
                    try:
                        progress_details = dict(details or {})
                        phase = str(progress_details.get("phase") or "")
                        stage_message = str(progress_details.get("stage_message") or "").strip() or None
                        timing_json = dict(progress_details.get("timing") or {})
                        _update_active_pipeline_parent_progress(
                            step_label=current_step_label,
                            step_key=str(step["key"]),
                            step_index=step_index,
                            steps_total=len(steps),
                            interval=str(step["interval"]),
                            completed_steps=step_index - 1,
                            symbols_total=total,
                            symbols_processed=done,
                            current_symbol=sym,
                            current_phase=phase,
                            stage_message=stage_message,
                            timing_json=timing_json,
                        )
                        if done == 1 or done % 10 == 0 or done == total:
                            logger.info(
                                "进度回调已写入: parent_job={} run_job={} step={} interval={} {}/{} symbol={}",
                                parent_job_id or 0,
                                ingestion_job.id,
                                current_step_label,
                                step["interval"],
                                done,
                                total,
                                sym,
                            )
                        # 批次级 25/50/75/100% 摘要：让运维无需依赖前端即可判断
                        # 当前 pipeline 进度、已耗时与剩余时间估算。
                        if total > 0:
                            pct = int(done * 100 / total)
                            for milestone in _milestone_targets:
                                if pct >= milestone and milestone not in _milestone_logged:
                                    _milestone_logged.add(milestone)
                                    elapsed_s = perf_counter() - step_started_at
                                    remaining = max(total - done, 0)
                                    eta_s = (
                                        int(elapsed_s / done * remaining)
                                        if done > 0
                                        else 0
                                    )
                                    logger.info(
                                        "行情 pipeline 进度: run_job={} parent_job={} step={} interval={} {}/{} ({}%) "
                                        "elapsed={:.1f}s eta={}s last_symbol={}",
                                        ingestion_job.id,
                                        getattr(ingestion_job, "parent_job_id", None) or 0,
                                        current_step_label,
                                        step["interval"],
                                        done,
                                        total,
                                        milestone,
                                        elapsed_s,
                                        eta_s,
                                        sym,
                                    )
                                    break
                        if on_progress is not None:
                            try:
                                on_progress(sym, done, total, progress_details)
                            except (LeaseLostError, InterruptedError):
                                raise
                            except Exception as exc:
                                logger.warning("CLI 行情进度回调异常：{}", exc)
                    except (LeaseLostError, InterruptedError):
                        raise
                    except Exception as exc:
                        logger.warning("进度回调异常：{}", exc)

                if target_specs:
                    result = _sync_yahoo_market_data(
                        symbol=normalized_symbol or None,
                        interval=str(step["interval"]),
                        proxy=effective_proxy,
                        period=step["period"],
                        limit=limit,
                        symbol_set=effective_symbol_set or None,
                        market=normalized_market or None,
                        force=force,
                        requested_via=requested_via,
                        on_progress=_on_symbol_progress,
                        target_specs_override=target_specs,
                        runtime_config=effective_runtime_config,
                        skip_derivative_calculation=skip_derivative_calculation,
                    )
                else:
                    result = {
                        "status": "completed",
                        "symbols_count": 0,
                        "bars_inserted": 0,
                        "bars_updated": 0,
                        "timing": {},
                    }
                def _on_skipped_derivative_progress(sym, done, total, details=None):
                    _on_symbol_progress(sym, len(target_specs) + done, len(all_target_specs), details)

                derivative_only_result = (
                    {
                        "symbols_total": 0,
                        "symbols_recalculated": 0,
                        "symbols_derivatives_skipped_fresh": 0,
                        "symbols_derivative_failed": 0,
                        "error_message": "",
                        "timing": {},
                        "symbol_timings": [],
                    }
                    if skip_derivative_calculation
                    else _recalculate_watermark_skipped_derivatives(
                        specs=skipped_specs,
                        interval=str(step["interval"]),
                        on_progress=_on_skipped_derivative_progress,
                    )
                )
                derivative_only_failed = int(derivative_only_result["symbols_derivative_failed"])
                download_failed = int(result.get("symbols_failed") or result.get("failed_symbols") or 0)
                downloaded_derivative_failed = int(
                    result.get("symbols_derivative_failed")
                    or result.get("derivative_failed_symbols")
                    or result.get("derivative_failed")
                    or 0
                )
                result_timing = dict(result.get("timing") or {})
                derivative_only_timing = dict(derivative_only_result.get("timing") or {})
                result["timing"] = {
                    **result_timing,
                    "derivative_seconds": round(
                        float(result_timing.get("derivative_seconds") or 0.0)
                        + float(derivative_only_timing.get("derivative_seconds") or 0.0),
                        3,
                    ),
                    "frame_seconds": round(
                        float(result_timing.get("frame_seconds") or 0.0)
                        + float(derivative_only_timing.get("frame_seconds") or 0.0),
                        3,
                    ),
                    "indicator_seconds": round(
                        float(result_timing.get("indicator_seconds") or 0.0)
                        + float(derivative_only_timing.get("indicator_seconds") or 0.0),
                        3,
                    ),
                    "signal_seconds": round(
                        float(result_timing.get("signal_seconds") or 0.0)
                        + float(derivative_only_timing.get("signal_seconds") or 0.0),
                        3,
                    ),
                }
                download_symbol_timings: list[dict[str, object]] = list(result.get("symbol_timings") or [])
                skipped_symbol_timings: list[dict[str, object]] = list(derivative_only_result.get("symbol_timings") or [])
                result["symbol_timings"] = (download_symbol_timings + skipped_symbol_timings)[:200]
                if derivative_only_failed:
                    result = {
                        **result,
                        "status": "partially_failed",
                        "symbols_derivative_failed": int(result.get("symbols_derivative_failed") or 0)
                        + derivative_only_failed,
                        "derivative_failed": int(result.get("derivative_failed") or 0) + derivative_only_failed,
                        "error_message": str(result.get("error_message") or derivative_only_result["error_message"]),
                    }
                child_ids = _collect_child_ingestion_job_ids(result)
                for child_id in child_ids:
                    if child_id not in child_ingestion_job_ids:
                        child_ingestion_job_ids.append(child_id)

                status = str(result.get("status") or "completed")
                error_message = str(result.get("error_message") or "")
                bars_inserted = int(result.get("series_bars_inserted") or result.get("bars_inserted") or 0)
                bars_updated = int(result.get("series_bars_updated") or result.get("bars_updated") or 0)
                timing_summary = dict(result.get("timing") or {})
                bars_inserted_total += bars_inserted
                bars_updated_total += bars_updated
                item.status = status
                item.stage = "failed" if status == "failed" else "completed"
                item.rows_inserted = bars_inserted
                item.rows_updated = bars_updated
                item.error_message = error_message if status in {"failed", "partially_failed"} else ""
                item.details_json = {
                    **dict(item.details_json or {}),
                    "status": status,
                    "period": step["period"] or "",
                    "symbols_count": int(result.get("symbols_count") or 0),
                    "child_ingestion_job_ids": child_ids,
                }
                ingestion_job.targets_completed += 1
                workflow_results.append(
                    {
                        "step": step["key"],
                        "step_label": step["label"],
                        "provider": step["provider"],
                        "interval": step["interval"],
                        "period": step["period"] or "",
                        "symbols_count": int(result.get("symbols_count") or 0)
                        + int(derivative_only_result["symbols_recalculated"]),
                        "symbols_download_skipped": int(derivative_only_result["symbols_total"]),
                        "symbols_derivatives_recalculated": int(derivative_only_result["symbols_recalculated"]),
                        "symbols_failed": download_failed,
                        "symbols_derivative_failed": downloaded_derivative_failed + derivative_only_failed,
                        "symbols_skipped": int(result.get("symbols_skipped") or result.get("skipped_symbols") or 0),
                        "bars_inserted": bars_inserted,
                        "bars_updated": bars_updated,
                        "status": status,
                        "error_message": error_message,
                        "child_ingestion_job_ids": child_ids,
                        "timing": timing_summary,
                        "symbol_timings": result.get("symbol_timings", []),
                    }
                )
                step_statuses.append(status)
                if status in {"failed", "partially_failed"} and error_message and not first_error_message:
                    first_error_message = error_message
                session.commit()
                _update_active_pipeline_parent_progress(
                    step_label=str(step["label"]),
                    step_key=str(step["key"]),
                    step_index=step_index,
                    steps_total=len(steps),
                    interval=str(step["interval"]),
                    completed_steps=step_index,
                    symbols_total=len(target_specs),
                    symbols_processed=len(target_specs),
                    stage_message=f"行情 pipeline {step_index}/{len(steps)} 已完成: {step['label']} ({step['interval']})",
                    timing_json={
                        **timing_summary,
                        "step_elapsed_seconds": round(perf_counter() - step_started_at, 3),
                    },
                )
                logger.info(
                    "Pipeline 步骤完成: run_job={} parent_job={} step={}/{} label={} interval={} status={} "
                    "bars_inserted={} bars_updated={} child_runs={} elapsed={:.1f}s",
                    ingestion_job.id,
                    getattr(ingestion_job, "parent_job_id", None) or 0,
                    step_index,
                    len(steps),
                    step["label"],
                    step["interval"],
                    status,
                    bars_inserted,
                    bars_updated,
                    _summarize_job_id_list(child_ids),
                    perf_counter() - step_started_at,
                )
            except (LeaseLostError, InterruptedError):
                raise
            except Exception as exc:
                session.rollback()
                error_message = str(exc)
                item = session.get(type(item), item.id)
                ingestion_job = session.get(type(ingestion_job), ingestion_job.id)
                if item is not None:
                    item.status = "failed"
                    item.stage = "failed"
                    item.error_message = error_message
                if ingestion_job is not None:
                    ingestion_job.targets_completed += 1
                workflow_results.append(
                    {
                        "step": step["key"],
                        "step_label": step["label"],
                        "provider": step["provider"],
                        "interval": step["interval"],
                        "period": step["period"] or "",
                        "status": "failed",
                        "error_message": error_message,
                        "child_ingestion_job_ids": [],
                    }
                )
                step_statuses.append("failed")
                if not first_error_message:
                    first_error_message = error_message
                session.commit()
                logger.info(
                    "Pipeline 步骤失败: run_job={} parent_job={} step={}/{} label={} interval={} elapsed={:.1f}s error={}",
                    ingestion_job.id if ingestion_job is not None else 0,
                    getattr(ingestion_job, "parent_job_id", None) if ingestion_job is not None else 0,
                    step_index,
                    len(steps),
                    step["label"],
                    step["interval"],
                    perf_counter() - step_started_at,
                    _compact_log_value(error_message),
                )

        ingestion_job = session.get(type(ingestion_job), ingestion_job.id)
        if ingestion_job is None:
            raise RuntimeError("Yahoo pipeline workflow 任务记录丢失。")
        ingestion_job.rows_inserted = bars_inserted_total
        ingestion_job.rows_updated = bars_updated_total
        ingestion_job.completed_at = datetime.now(UTC)
        ingestion_job.error_count = sum(1 for status in step_statuses if status in {"failed", "partially_failed"})
        pipeline_timing = _summarize_pipeline_timing(workflow_results)
        pipeline_counts = _summary_failure_counts({"workflow_results": workflow_results})
        ingestion_job.summary_json = {
            "provider_key": yahoo_provider.provider_key,
            "workflow_type": "pipeline",
            "requested_symbol": normalized_symbol,
            "requested_symbol_set": effective_symbol_set,
            "requested_market": normalized_market,
            "requested_interval": "all",
            "configured_intervals": configured_intervals,
            "skipped_intervals": skipped_intervals,
            "runtime_config_path": effective_runtime_config.source_path,
            "runtime_config_hash": runtime_config_hash,
            "child_ingestion_job_ids": child_ingestion_job_ids,
            "workflow_results": workflow_results,
            "symbols_total": len(all_target_specs),
            "symbols_eligible": len(target_specs),
            "symbols_derivatives_eligible": len(all_target_specs),
            "symbols_derivatives_recalculated": sum(
                int(item.get("symbols_derivatives_recalculated") or 0) for item in workflow_results
            ),
            "symbols_failed": pipeline_counts["symbols_failed"],
            "symbols_derivative_failed": pipeline_counts["symbols_derivative_failed"],
            "derivative_failed": pipeline_counts["symbols_derivative_failed"],
            "symbols_skipped": pipeline_counts["symbols_skipped"],
            "symbols_download_skipped_by_watermark": len(skipped_specs),
            "download_skipped_symbols_by_watermark": [spec.symbol for spec in skipped_specs[:100]],
            "processing_business_date": business_date.isoformat(),
            "process_success_date": process_success_date.isoformat(),
            "runtime_config_hash": runtime_config_hash,
            "bars_inserted": bars_inserted_total,
            "bars_updated": bars_updated_total,
            "pipeline_timing": pipeline_timing,
        }
        if any(status == "cancelled" for status in step_statuses):
            ingestion_job.status = "cancelled"
            ingestion_job.error_message = _current_enqueued_market_data_job_cancel_message()
        elif any(status == "failed" for status in step_statuses):
            ingestion_job.status = "failed"
            ingestion_job.error_message = (
                f"Yahoo pipeline 工作流执行失败。首个错误：{first_error_message}"
                if first_error_message
                else "Yahoo pipeline 工作流执行失败。"
            )
        elif any(status == "partially_failed" for status in step_statuses):
            ingestion_job.status = "partially_failed"
            ingestion_job.error_message = (
                f"Yahoo pipeline 工作流部分失败。首个错误：{first_error_message}"
                if first_error_message
                else "Yahoo pipeline 工作流部分失败。"
            )
        else:
            ingestion_job.status = "succeeded"
        if (
            target_specs
            and not any(status == "cancelled" for status in step_statuses)
            and pipeline_counts["symbols_failed"] == 0
        ):
            watermark_requested_interval = (
                _single_interval_pipeline_watermark_interval(effective_runtime_config) or "all"
            )
            for spec in target_specs:
                _mark_pipeline_symbol_processed(
                    session,
                    provider_key=yahoo_provider.provider_key,
                    symbol=spec.symbol,
                    symbol_name=spec.name,
                    requested_interval=watermark_requested_interval,
                    ingestion_job_id=int(ingestion_job.id),
                    workflow_type="pipeline",
                    runtime_config_hash=runtime_config_hash,
                )
        session.commit()

        # Pipeline 收尾摘要：让运维一眼看清本批次跑了多少标的、写入多少 bar、
        # 整体耗时与失败步骤。日志写入 business.log。
        _pipeline_elapsed_s = perf_counter() - pipeline_started_at
        logger.info(
            "行情 pipeline 收尾: run_job={} parent_job={} status={} symbols_total={} eligible={} skipped={} "
            "bars_inserted={} bars_updated={} elapsed={:.1f}s steps={}",
            ingestion_job.id,
            getattr(ingestion_job, "parent_job_id", None) or 0,
            ingestion_job.status,
            len(all_target_specs),
            len(target_specs),
            len(skipped_specs),
            bars_inserted_total,
            bars_updated_total,
            _pipeline_elapsed_s,
            [s["label"] for s in steps],
        )

        return {
            "provider": yahoo_provider.provider_key,
            "mode": "pipeline",
            "ingestion_job_id": ingestion_job.id,
            "ingestion_job_ids": child_ingestion_job_ids,
            "child_ingestion_job_ids": child_ingestion_job_ids,
            "interval": "all",
            "symbols_count": _select_yahoo_pipeline_symbols_count(workflow_results),
            "symbols_total": len(all_target_specs),
            "symbols_eligible": len(target_specs),
            "symbols_derivatives_eligible": len(all_target_specs),
            "symbols_derivatives_recalculated": sum(
                int(item.get("symbols_derivatives_recalculated") or 0) for item in workflow_results
            ),
            "symbols_failed": pipeline_counts["symbols_failed"],
            "symbols_derivative_failed": pipeline_counts["symbols_derivative_failed"],
            "derivative_failed": pipeline_counts["symbols_derivative_failed"],
            "symbols_skipped": pipeline_counts["symbols_skipped"],
            "symbols_download_skipped_by_watermark": len(skipped_specs),
            "download_skipped_symbols_by_watermark": [spec.symbol for spec in skipped_specs[:100]],
            "processing_business_date": business_date.isoformat(),
            "process_success_date": process_success_date.isoformat(),
            "bars_inserted": bars_inserted_total,
            "bars_updated": bars_updated_total,
            "series_bars_inserted": bars_inserted_total,
            "series_bars_updated": bars_updated_total,
            "pipeline_timing": pipeline_timing,
            "symbol_set": effective_symbol_set,
            "market": normalized_market,
            "workflow_results": workflow_results,
            "error_message": ingestion_job.error_message,
            "status": ingestion_job.status,
        }

def _select_yahoo_pipeline_symbols_count(workflow_results: list[dict[str, object]]) -> int:
    for interval in ("1m", "15m", "1d"):
        for item in workflow_results:
            if str(item.get("provider") or "") != "yahoo":
                continue
            if str(item.get("interval") or "") != interval:
                continue
            if int(item.get("symbols_count") or 0) > 0:
                return int(item.get("symbols_count") or 0)
    return 0
