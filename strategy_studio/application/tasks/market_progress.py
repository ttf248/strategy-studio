from __future__ import annotations
import math
import threading
import time
from datetime import datetime, timedelta
from typing import Any
from loguru import logger
from strategy_studio.application.tasks.progress import TaskProgress
from strategy_studio.core.resource_monitor import RuntimeResourceMonitor, format_compact_resource_snapshot, format_resource_snapshot
from strategy_studio.domains.market_data.job_summary import skipped_symbol_samples as _market_data_skipped_symbol_samples


def _format_key_timing_breakdown(timing: dict[str, Any], *, key_field: str) -> str:
    """把 indicator_seconds_by_key / signal_seconds_by_key 渲染成 ``a 3.1，b 1.2`` 形式。

    提供 per-key 耗时拆分，便于在多 signal_keys / 多 indicator_keys 任务里
    快速识别最慢的算法。返回空字符串表示没有可拆分明细，不输出冗余括号。
    """

    mapping = dict(timing.get(key_field) or {})
    return _format_key_breakdown_inline(mapping)

def _format_key_breakdown_inline(mapping: dict[str, Any]) -> str:
    """把 ``{key: seconds}`` 渲染成 ``(a 3.1，b 1.2)``，无内容时返回空串不输出括号。"""

    if not mapping:
        return ""
    parts = [f"{key} {float(value):.1f}s" for key, value in mapping.items() if float(value or 0.0) > 0]
    if not parts:
        return ""
    return f"({'，'.join(parts)})"

def _format_pool_derivative_completion_line(
    task_name: str,
    pool_name: str,
    batch_result: dict[str, Any],
) -> str:
    timing = dict(batch_result.get("timing") or {})
    bulk_load_seconds = float(timing.get("bulk_load_seconds") or 0.0)
    indicator_seconds = float(timing.get("indicator_seconds") or 0.0)
    signal_seconds = float(timing.get("signal_seconds") or 0.0)
    persist_seconds = float(timing.get("persist_seconds") or 0.0)
    persist_indicator_seconds = float(timing.get("indicator_persist_seconds") or 0.0)
    persist_signal_seconds = float(timing.get("signal_persist_seconds") or 0.0)
    read_model_rebuild_seconds = float(timing.get("read_model_rebuild_seconds") or 0.0)
    total_seconds = float(
        timing.get("derivative_seconds")
        or (bulk_load_seconds + indicator_seconds + signal_seconds + persist_seconds)
    )
    # 按 key 维度拆分明细：指标段拼接如 ``(ema 5.2)``，信号段如 ``(merla 42.1，ema_cross 18.5)``。
    indicator_breakdown = _format_key_timing_breakdown(timing, key_field="indicator_seconds_by_key")
    signal_breakdown = _format_key_timing_breakdown(timing, key_field="signal_seconds_by_key")
    indicator_seg = f"({indicator_breakdown})" if indicator_breakdown else ""
    signal_seg = f"({signal_breakdown})" if signal_breakdown else ""
    suffix_parts: list[str] = []
    rows_upserted = int(batch_result.get("rows_upserted") or 0)
    if rows_upserted > 0:
        suffix_parts.append(f"写入 {rows_upserted} 行")
    symbols_persisted = int(batch_result.get("symbols_persisted") or 0)
    if symbols_persisted > 0:
        suffix_parts.append(f"落库 {symbols_persisted} 合约")
    read_models_reused = int(batch_result.get("read_model_rebuilds_skipped") or 0)
    if read_models_reused > 0:
        suffix_parts.append(f"复用读模型 {read_models_reused} 合约")
    skipped_fresh = int(batch_result.get("symbols_derivatives_skipped_fresh") or 0)
    if skipped_fresh > 0:
        suffix_parts.append(f"新鲜度跳过 {skipped_fresh} 合约")
    read_queries = int(batch_result.get("market_data_read_queries") or 0)
    if read_queries > 0:
        suffix_parts.append(f"读查询 {read_queries}")
    commit_transactions = int(batch_result.get("derivative_commit_transactions") or 0)
    if commit_transactions > 0:
        suffix_parts.append(f"写事务 {commit_transactions}")
    if persist_indicator_seconds or persist_signal_seconds or read_model_rebuild_seconds:
        suffix_parts.append(
            "写库明细 "
            f"指标 {persist_indicator_seconds:.1f}s/信号 {persist_signal_seconds:.1f}s/"
            f"读模型 {read_model_rebuild_seconds:.1f}s"
        )
    suffix = f"，{'，'.join(suffix_parts)}" if suffix_parts else ""
    return (
        f"{task_name}: 内存派生 {pool_name} 完成 "
        f"status={batch_result['status']}，成功 {batch_result.get('symbols_derivatives_recalculated', 0)}，"
        f"失败 {batch_result.get('symbols_derivative_failed', 0)}，"
        f"预加载 {bulk_load_seconds:.1f}s，指标 {indicator_seconds:.1f}s{indicator_seg}，"
        f"信号+闭环 {signal_seconds:.1f}s{signal_seg}，写库 {persist_seconds:.1f}s，总计 {total_seconds:.1f}s"
        f"{suffix}"
    )

def _format_remaining_duration(seconds: float) -> str:
    """把 ETA 渲染成适合纯文本控制台阅读的中文时长。"""

    remaining = max(0, int(round(seconds)))
    if remaining < 60:
        return f"{remaining}秒"
    minutes, seconds_part = divmod(remaining, 60)
    if minutes < 60:
        return f"{minutes}分{seconds_part:02d}秒"
    hours, minutes_part = divmod(minutes, 60)
    return f"{hours}时{minutes_part:02d}分"

def _build_direct_pool_derivative_progress_printer(
    task_name: str,
    *,
    pool_name: str,
    progress: TaskProgress,
    progress_interval_seconds: float = 15.0,
    resource_monitor: RuntimeResourceMonitor | None = None,
):
    """汇总派生事件：TTY 走固定面板，文本回退保持低频且统计口径一致。"""

    state: dict[str, object] = {
        "phase": "",
        "phase_started_at": time.monotonic(),
        "last_printed_at": 0.0,
        "last_progress_at": time.monotonic(),
        "last_heartbeat_at": 0.0,
        "processed": 0,
        "total": 0,
        "details": {},
        "calculation_started_at": 0.0,
        "calculation_rate": None,
        "calculation_sample_at": 0.0,
        "calculation_sample_completed": 0,
        "persist_started_at": 0.0,
        "persist_rate": None,
        "persist_sample_at": 0.0,
        "persist_sample_completed": 0,
        "end_to_end_started_at": 0.0,
        "end_to_end_rate": None,
        "end_to_end_sample_at": 0.0,
        "end_to_end_sample_finalized": 0,
        "completed_chunks": 0,
    }
    state_lock = threading.Lock()

    def _phase_label(phase: str) -> str:
        return {
            "derivatives_plan": "派生 1/4 · 元数据规划",
            "derivatives_freshness": "派生 2/4 · 新鲜度检查",
            "derivatives_preload": "派生 3/4 · 分片预加载",
            "derivatives_pool": "派生 3/4 · 内存计算",
            "derivatives_persist": "派生 3/4 · 写库",
            "derivatives_fresh": "派生 3/4 · 新鲜度跳过",
        }.get(phase, "派生")

    def _estimate_eta(kind: str, *, completed: int, total: int, now: float) -> str:
        if total <= 0 or completed >= total:
            return ""
        started_key = f"{kind}_started_at"
        sample_at_key = f"{kind}_sample_at"
        sample_completed_key = f"{kind}_sample_completed"
        rate_key = f"{kind}_rate"
        if not float(state[started_key] or 0.0):
            state[started_key] = now
        sample_at = float(state[sample_at_key] or 0.0)
        sample_completed = int(state[sample_completed_key] or 0)
        if not sample_at:
            state[sample_at_key] = now
            state[sample_completed_key] = completed
        elif completed > sample_completed and now - sample_at >= 2.0:
            instant_rate = (completed - sample_completed) / max(now - sample_at, 0.001)
            old_rate = state[rate_key]
            state[rate_key] = instant_rate if old_rate is None else 0.35 * instant_rate + 0.65 * float(old_rate)
            state[sample_at_key] = now
            state[sample_completed_key] = completed
        minimum_completed = max(30, math.ceil(total * 0.01)) if kind == "calculation" else max(2, math.ceil(total * 0.25))
        minimum_elapsed = 5.0 if kind == "calculation" else 2.0
        elapsed = now - float(state[started_key] or now)
        rate = state[rate_key]
        if completed < minimum_completed or elapsed < minimum_elapsed or not rate:
            return ""
        return f"预计剩余 {_format_remaining_duration((total - completed) / float(rate))}"

    def _estimate_end_to_end_eta(
        *,
        finalized: int,
        total: int,
        details: dict[str, object],
        now: float,
    ) -> tuple[str, str]:
        """按完整分片的端到端吞吐估算总剩余时间，避免首批 Future 扭曲 ETA。"""

        if total <= 0 or finalized >= total:
            return "", "-"
        if not float(state["end_to_end_started_at"] or 0.0):
            state["end_to_end_started_at"] = now
        completed_chunks = int(details.get("completed_chunks") or 0)
        if bool(details.get("chunk_completed")) and completed_chunks > int(state["completed_chunks"] or 0):
            sample_at = float(state["end_to_end_sample_at"] or 0.0)
            sample_finalized = int(state["end_to_end_sample_finalized"] or 0)
            if not sample_at:
                state["end_to_end_sample_at"] = now
                state["end_to_end_sample_finalized"] = finalized
                started_at = float(state["end_to_end_started_at"] or now)
                if finalized > 0 and now - started_at >= 0.5:
                    state["end_to_end_rate"] = finalized / max(now - started_at, 0.001)
            elif finalized > sample_finalized and now - sample_at >= 0.5:
                instant_rate = (finalized - sample_finalized) / max(now - sample_at, 0.001)
                old_rate = state["end_to_end_rate"]
                state["end_to_end_rate"] = (
                    instant_rate if old_rate is None else 0.40 * instant_rate + 0.60 * float(old_rate)
                )
                state["end_to_end_sample_at"] = now
                state["end_to_end_sample_finalized"] = finalized
            state["completed_chunks"] = completed_chunks
        rate = state["end_to_end_rate"]
        elapsed = now - float(state["end_to_end_started_at"] or now)
        if completed_chunks < 2 or elapsed < 5.0 or not rate:
            return f"正在校准 ETA（已完成 {completed_chunks} 个分片）", "-"
        remaining_seconds = (total - finalized) / float(rate)
        finish_at = datetime.now().astimezone() + timedelta(seconds=remaining_seconds)
        return f"剩余 {_format_remaining_duration(remaining_seconds)}", finish_at.strftime("%H:%M")

    def _render_dashboard(*, phase: str, symbol: str, processed: int, total: int, details: dict[str, object], now: float, force: bool) -> bool:
        calculated = int(details.get("symbols_calculated") or 0)
        calculation_total = int(details.get("symbols_to_calculate") or 0)
        if calculated > 0:
            _estimate_eta("calculation", completed=calculated, total=calculation_total, now=now)
        persist_completed = int(details.get("symbols_persist_completed") or 0)
        persist_total = int(details.get("symbols_persist_total") or details.get("symbols_to_calculate") or 0)
        if phase == "derivatives_persist":
            _estimate_eta("persist", completed=persist_completed, total=persist_total, now=now)
        finalized = int(details.get("symbols_finalized") or 0)
        if phase in {"derivatives_plan", "derivatives_freshness"}:
            finalized = processed
        overall_eta, estimated_finish = _estimate_end_to_end_eta(
            finalized=finalized,
            total=total,
            details=details,
            now=now,
        )
        dashboard = getattr(progress, "update_derivative_dashboard", None)
        if not callable(dashboard):
            return False
        detail = str(details.get("stage_message") or "")
        if phase == "derivatives_preload" and details.get("preload_started"):
            detail = f"开始预加载 {int(details.get('chunk_symbols') or total)} 个合约的 K线"
        elif phase == "derivatives_preload" and "bulk_load_seconds" in details:
            detail = (
                f"预加载完成 {float(details.get('bulk_load_seconds') or 0.0):.1f}s · "
                f"增量 {int(details.get('symbols_incremental') or 0)} / 全量 "
                f"{int(details.get('symbols_full_rebuild') or 0)}"
            )
        chunk_index = int(details.get("chunk_index") or 0)
        chunk_symbols = int(details.get("chunk_symbols") or 0)
        pending_chunk_symbols = int(details.get("pending_chunk_symbols") or 0)
        if phase == "derivatives_preload":
            compact_status = f"分片 {chunk_index} · 正在加载 {chunk_symbols} 个合约 · 队列剩余 {pending_chunk_symbols}"
        elif phase == "derivatives_pool":
            compact_status = f"分片 {chunk_index} · 正在计算 {chunk_symbols} 个合约 · 队列剩余 {pending_chunk_symbols}"
        elif phase == "derivatives_persist":
            compact_status = f"分片 {chunk_index} · 正在写库 · 队列剩余 {pending_chunk_symbols}"
        else:
            compact_status = detail
        resource_snapshot = resource_monitor.snapshot() if resource_monitor is not None else None
        return bool(
            dashboard(
                {
                    "task_name": task_name,
                    "phase": _phase_label(phase),
                    "overall_completed": finalized,
                    "overall_total": total,
                    "remaining_work": max(0, total - finalized),
                    "overall_eta": overall_eta,
                    "estimated_finish": estimated_finish,
                    "skipped": int(details.get("symbols_skipped_fresh") or 0),
                    "failed": int(details.get("symbols_derivative_failed") or 0),
                    "calculated": calculated,
                    "calculation_total": calculation_total,
                    "calculation_eta": _estimate_eta("calculation", completed=calculated, total=calculation_total, now=now),
                    "persisted": int(details.get("symbols_persisted") or 0),
                    "persist_completed": persist_completed,
                    "persist_total": persist_total,
                    "persist_transactions_completed": int(details.get("persist_transactions_completed") or 0),
                    "persist_transactions_total": int(details.get("persist_transactions_total") or 0),
                    "persist_eta": _estimate_eta("persist", completed=persist_completed, total=persist_total, now=now)
                    if phase == "derivatives_persist"
                    else "",
                    "chunk_index": chunk_index,
                    "chunks_total": int(details.get("chunks_total") or 0),
                    "chunk_symbols": chunk_symbols,
                    "completed_chunks": int(details.get("completed_chunks") or 0),
                    "compact_status": compact_status,
                    "detail": detail,
                    "current_symbol": symbol or str(details.get("current_symbol") or ""),
                    "resources": format_resource_snapshot(resource_snapshot),
                    "compact_resources": format_compact_resource_snapshot(resource_snapshot),
                },
                force=force,
            )
        )

    def _text_message(phase: str, symbol: str, processed: int, total: int, details: dict[str, object], now: float) -> str:
        resources = format_resource_snapshot(resource_monitor.snapshot() if resource_monitor is not None else None)
        if phase == "derivatives_plan":
            return f"{task_name}: [派生 1/4] 正在读取 {total} 个合约的版本与覆盖元数据 | {resources}"
        if phase == "derivatives_freshness":
            return (
                f"{task_name}: [派生 2/4] 新鲜度检查完成，跳过 {int(details.get('symbols_skipped_fresh') or 0)}，"
                f"待计算 {int(details.get('symbols_to_calculate') or 0)}，失败 "
                f"{int(details.get('symbols_derivative_failed') or 0)}，耗时 "
                f"{float(details.get('planning_seconds') or 0.0):.1f}s | {resources}"
            )
        if phase == "derivatives_preload":
            if details.get("preload_started"):
                return (
                    f"{task_name}: [派生 3/4] {pool_name} 分片 {int(details.get('chunk_index') or 1)}/"
                    f"{int(details.get('chunks_total') or 1)} 开始加载 "
                    f"{int(details.get('chunk_symbols') or total)} 个合约 | {resources}"
                )
            return (
                f"{task_name}: [派生 3/4] {pool_name} 分片预加载完成，"
                f"耗时 {float(details.get('bulk_load_seconds') or 0.0):.1f}s，待计算 "
                f"{int(details.get('symbols_to_calculate') or 0)}，增量 "
                f"{int(details.get('symbols_incremental') or 0)}/全量 "
                f"{int(details.get('symbols_full_rebuild') or 0)}，新鲜度跳过 "
                f"{int(details.get('symbols_skipped_fresh') or 0)} | {resources}"
            )
        if phase == "derivatives_persist":
            persist_completed = int(details.get("symbols_persist_completed") or 0)
            persist_total = int(details.get("symbols_persist_total") or details.get("symbols_to_calculate") or total)
            eta = _estimate_eta("persist", completed=persist_completed, total=persist_total, now=now)
            return (
                f"{task_name}: [派生 3/4] {pool_name} 写库完成 {persist_completed}/{persist_total}，"
                f"成功 {int(details.get('symbols_persisted') or 0)}，事务 "
                f"{int(details.get('persist_transactions_completed') or 0)}/"
                f"{int(details.get('persist_transactions_total') or 0)}"
                f"{f'，{eta}' if eta else '，ETA 采样中'} | {resources}"
            )
        calculated = int(details.get("symbols_calculated") or 0)
        calculation_total = int(details.get("symbols_to_calculate") or 0)
        eta = _estimate_eta("calculation", completed=calculated, total=calculation_total, now=now)
        return (
            f"{task_name}: [派生 3/4] {pool_name} 计算 {calculated}/{calculation_total}，"
            f"结果 {int(details.get('symbols_finalized') or 0)}/{total}，当前 {symbol or '-'}，"
            f"失败 {int(details.get('symbols_derivative_failed') or 0)}"
            f"{f'，{eta}' if eta else '，ETA 采样中'} | {resources}"
        )

    def on_progress(symbol: str, processed: int, total: int, details: dict[str, object]) -> None:
        with state_lock:
            phase = str(details.get("phase") or "derivatives_pool")
            now = time.monotonic()
            phase_changed = phase != state["phase"]
            if phase_changed:
                state["phase"] = phase
                state["phase_started_at"] = now
            state["last_progress_at"] = now
            state["processed"] = processed
            state["total"] = total
            state["details"] = dict(details)
            preload_checkpoint = phase == "derivatives_preload" and (
                bool(details.get("preload_started")) or "bulk_load_seconds" in details
            )
            is_terminal = processed >= total > 0
            fresh_checkpoint = phase == "derivatives_fresh" and (processed == 1 or processed % 100 == 0 or is_terminal)
            force = phase_changed or phase in {"derivatives_plan", "derivatives_freshness"} or preload_checkpoint or is_terminal
            if _render_dashboard(
                phase=phase,
                symbol=symbol,
                processed=processed,
                total=total,
                details=details,
                now=now,
                force=force,
            ):
                return
            last_printed_at = float(state["last_printed_at"] or 0.0)
            if not (force or fresh_checkpoint or is_terminal or now - last_printed_at >= float(progress_interval_seconds)):
                return
            state["last_printed_at"] = now
            progress.print(_text_message(phase, symbol, processed, total, details, now))

    def heartbeat() -> None:
        """执行内核暂未返回事件时，更新固定面板或保留低频文本存活提示。"""

        with state_lock:
            now = time.monotonic()
            if now - float(state["last_progress_at"] or 0.0) < float(progress_interval_seconds):
                return
            if now - float(state["last_heartbeat_at"] or 0.0) < float(progress_interval_seconds):
                return
            state["last_heartbeat_at"] = now
            phase = str(state["phase"] or "derivatives_preload")
            details = dict(state["details"] or {})
            processed = int(state["processed"] or 0)
            total = int(state["total"] or 0)
            resources = format_resource_snapshot(resource_monitor.snapshot() if resource_monitor is not None else None)
            if _render_dashboard(
                phase=phase,
                symbol="",
                processed=processed,
                total=total,
                details={**details, "stage_message": f"当前阶段等待中，已耗时 {_format_remaining_duration(now - float(state['phase_started_at'] or now))}"},
                now=now,
                force=True,
            ):
                return
            if phase == "derivatives_preload":
                progress.print(
                    f"{task_name}: 内存派生 {pool_name} 正在预加载 K线，已耗时 "
                    f"{_format_remaining_duration(now - float(state['phase_started_at'] or now))}；当前分片尚未完成 | {resources}"
                )
            else:
                progress.print(_text_message(phase, "", processed, total, details, now))

    on_progress.heartbeat = heartbeat
    return on_progress

def _format_pool_top_symbol_timing_line(
    task_name: str,
    pool_name: str,
    batch_result: dict[str, Any],
) -> str:
    summary = _top_symbol_timing_summary(list(batch_result.get("symbol_timings") or []), limit=3)
    if not summary:
        return ""
    return f"{task_name}: 内存派生 {pool_name} {summary}"

def _compact_direct_market_child_error(message: object, *, max_length: int = 500) -> str:
    compacted = " ".join(str(message or "").strip().split())
    if not compacted:
        return ""
    if len(compacted) <= max_length:
        return compacted
    return f"{compacted[:max_length]}..."

def _format_direct_market_active_progress(
    overall_state: dict[str, object],
    *,
    child_id: int,
    child_index: int,
    symbol_done: int,
    symbol_total: int,
    phase: str,
) -> str:
    current_fraction = 0.0
    if symbol_total > 1:
        current_fraction = max(0.0, min(float(symbol_done) / float(symbol_total), 1.0))
    elif symbol_total == 1:
        current_fraction = _direct_market_single_symbol_phase_fraction(phase)
    lock = _direct_market_progress_lock(overall_state)
    if lock is not None:
        with lock:
            return _format_direct_market_active_progress_unlocked(
                overall_state,
                child_id=child_id,
                child_index=child_index,
                current_fraction=current_fraction,
            )
    return _format_direct_market_active_progress_unlocked(
        overall_state,
        child_id=child_id,
        child_index=child_index,
        current_fraction=current_fraction,
    )

def _format_direct_market_active_progress_unlocked(
    overall_state: dict[str, object],
    *,
    child_id: int,
    child_index: int,
    current_fraction: float,
) -> str:
    total = int(overall_state.get("children_total") or 0)
    completed = int(overall_state.get("children_completed") or 0)
    if total <= 0:
        return ""
    active_fractions = overall_state.get("active_fractions")
    if isinstance(active_fractions, dict):
        active_fractions[child_id] = current_fraction
        active_total = sum(float(item or 0.0) for item in active_fractions.values())
    else:
        active_total = current_fraction
    active_completed = min(float(completed) + active_total, float(total))
    pct = active_completed * 100 / total
    return f"整体 {active_completed:.1f}/{total} ({pct:.1f}%，当前 {child_index}/{total})"

def _direct_market_single_symbol_phase_fraction(phase: str) -> float:
    phase_weights = {
        "download": 0.10,
        "raw_sync": 0.30,
        "raw_synced": 0.45,
        "derivatives": 0.55,
        "derivative_indicator": 0.70,
        "derivative_signal": 0.85,
        "derivatives_database": 0.65,
        "derivatives_database_completed": 1.0,
        "derivatives_database_failed": 1.0,
        "completed": 1.0,
        "failed": 1.0,
        "skipped": 1.0,
    }
    return phase_weights.get(phase, 0.0)

def _direct_market_progress_lock(overall_state: dict[str, object]):
    lock = overall_state.get("lock")
    if hasattr(lock, "__enter__") and hasattr(lock, "__exit__"):
        return lock
    return None

def _build_direct_market_data_progress_printer(
    task_name: str,
    *,
    progress: TaskProgress,
    verbose_small_batch: bool,
    overall_state: dict[str, object],
    child_index: int,
    child_id: int,
):
    """把行情执行内核的进度回调转成 CLI 文本输出。

    CLI 直跑路径与 worker 轮询路径不同：同一线程正在执行下载和派生计算，
    无法再通过查询 DB 观察 summary_json。这里直接消费执行内核回调，并对
    大批量样本做时间节流，避免全市场任务每个阶段都刷屏。
    """

    state: dict[str, object] = {
        "last_print_at": 0.0,
        "last_message": "",
        "last_done": -1,
        "last_phase": "",
    }

    def _on_progress(
        symbol: object = "",
        done: object = 0,
        total: object = 0,
        details: object | None = None,
    ) -> None:
        detail_map = details if isinstance(details, dict) else {}
        try:
            done_count = int(done or 0)
        except (TypeError, ValueError):
            done_count = 0
        try:
            total_count = int(total or 0)
        except (TypeError, ValueError):
            total_count = 0
        phase = str(detail_map.get("phase") or "").strip()
        stage_message = str(detail_map.get("stage_message") or "").strip()
        current_symbol = str(detail_map.get("current_symbol") or symbol or "").strip()
        if not stage_message:
            phase_label = _market_data_progress_phase_label(phase)
            target_label = f"{current_symbol} " if current_symbol else ""
            if total_count > 0:
                stage_message = f"{target_label}{phase_label} {done_count}/{total_count}"
            else:
                stage_message = f"{target_label}{phase_label}"
        active_progress = _format_direct_market_active_progress(
            overall_state,
            child_id=child_id,
            child_index=child_index,
            symbol_done=done_count,
            symbol_total=total_count,
            phase=phase,
        )
        output_message = f"{active_progress}，{stage_message}" if active_progress else stage_message

        now = time.monotonic()
        elapsed = now - float(state["last_print_at"] or 0.0)
        message_changed = output_message != state["last_message"]
        progress_changed = done_count != int(state["last_done"] or -1)
        phase_changed = phase != state["last_phase"]
        is_terminal_progress = total_count > 0 and done_count >= total_count
        small_batch = verbose_small_batch and 0 < total_count <= 20
        terminal_progress_ready = is_terminal_progress and (
            verbose_small_batch
            or elapsed >= 5.0
            or "失败" in stage_message
            or "failed" in phase
        )
        should_print = (
            terminal_progress_ready
            or (small_batch and message_changed)
            or (message_changed and phase_changed and elapsed >= 1.0)
            or (progress_changed and elapsed >= 3.0)
            or elapsed >= 5.0
        )
        if not should_print:
            return

        progress.print(f"{task_name}: {output_message}")
        logger.info(
            "CLI 行情直跑进度: task={} phase={} symbol={} done={} total={} message={}",
            task_name,
            phase,
            current_symbol,
            done_count,
            total_count,
            output_message,
        )
        state["last_print_at"] = now
        state["last_message"] = output_message
        state["last_done"] = done_count
        state["last_phase"] = phase

    return _on_progress

def _market_data_progress_phase_label(phase: str) -> str:
    labels = {
        "download": "下载中",
        "raw_sync": "入库中",
        "raw_synced": "入库完成",
        "derivatives": "计算指标/信号中",
        "derivative_indicator": "计算指标中",
        "derivative_signal": "计算信号中",
        "derivatives_database": "从数据库重算指标/信号中",
        "derivatives_database_completed": "数据库派生重算完成",
        "derivatives_database_failed": "数据库派生重算失败",
        "derivatives_pool": "内存批量计算指标/信号/闭环中",
        "completed": "完成",
        "failed": "失败",
        "skipped": "跳过",
    }
    return labels.get(phase, phase or "处理中")

def _market_data_stage_message(*, status: str, summary: dict[str, Any]) -> str:
    explicit_message = str(summary.get("stage_message") or "").strip()
    if explicit_message:
        return explicit_message
    if str(status or "") == "skipped":
        samples = _market_data_skipped_symbol_samples(summary)
        stage_kind = str(summary.get("stage_kind") or "").strip()
        if samples:
            return f"目标今日已处理，跳过：{', '.join(samples)}。"
        return "目标今日已处理，跳过。"
    current_step = str(summary.get("current_step") or "").strip()
    if current_step:
        step_index = int(summary.get("current_step_index") or 0)
        steps_total = int(summary.get("pipeline_steps_total") or 0)
        interval = str(summary.get("current_interval") or "").strip()
        current_symbol = str(summary.get("current_symbol") or "").strip()
        symbols_total = int(summary.get("symbols_total") or 0)
        symbols_processed = int(summary.get("symbols_processed") or 0)
        stage_kind = str(summary.get("stage_kind") or "").strip()
        prefix = (
            f"行情 pipeline {step_index}/{steps_total}: {current_step}"
            if step_index and steps_total
            else f"行情 pipeline: {current_step}"
        )
        suffix_parts = []
        if interval:
            suffix_parts.append(interval)
        if current_symbol:
            suffix_parts.append(current_symbol)
        if symbols_total > 0:
            suffix_parts.append(f"{symbols_processed}/{symbols_total}")
        return f"{prefix} ({' '.join(suffix_parts)})" if suffix_parts else prefix
    return f"行情任务 {status or 'queued'}"

def _top_symbol_timing_summary(symbol_timings: list[dict[str, Any]], *, limit: int = 5) -> str:
    if not symbol_timings:
        return ""
    sorted_timings = sorted(symbol_timings, key=lambda t: float(t.get("total_seconds") or 0.0), reverse=True)
    top_items = [item for item in sorted_timings[: max(0, limit)] if str(item.get("symbol") or "").strip()]
    if not top_items:
        return ""
    parts: list[str] = []
    for timing in top_items:
        symbol = str(timing.get("symbol") or "").strip()
        total_seconds = float(timing.get("total_seconds") or 0.0)
        indicator_seconds = float(timing.get("indicator_seconds") or 0.0)
        signal_seconds = float(timing.get("signal_seconds") or 0.0)
        frame_rows = int(timing.get("frame_rows") or 0)
        row_suffix = f"/K线{frame_rows}" if frame_rows > 0 else ""
        parts.append(
            f"{symbol}({total_seconds:.1f}s/指标{indicator_seconds:.1f}/信号{signal_seconds:.1f}{row_suffix})"
        )
    return "最慢 {} 个标的：{}".format(len(parts), "，".join(parts))
