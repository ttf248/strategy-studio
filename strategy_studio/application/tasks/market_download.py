from __future__ import annotations
import threading
import time
from sqlalchemy import select
from strategy_studio.application.tasks.progress import TaskProgress
from strategy_studio.application.tasks.market_progress import _build_direct_market_data_progress_printer, _compact_direct_market_child_error, _market_data_stage_message
from strategy_studio.application.tasks.market_job_lifecycle import MARKET_DATA_SUCCESS_STATUSES, MARKET_DATA_FAILURE_STATUSES, _snapshot_market_data_job, _delete_market_data_job_tree
from strategy_studio.core.runtime_config import get_runtime_config
from strategy_studio.domains.market_data.sync import execute_next_market_data_job
from strategy_studio.persistence.models import DataIngestionJob
from strategy_studio.persistence.session import managed_session
from strategy_studio.runtime.market_download import DownloadProcessError, run_market_downloads


class _MarketDataChildrenFailed(RuntimeError):
    """子任务均已终结，但存在下载业务失败。"""

def _execute_direct_market_data_task(
    task_name: str,
    payload: dict[str, object],
    *,
    progress: TaskProgress,
    max_workers: int,
    run_key: str | None = None,
    cancel_event: threading.Event | None = None,
) -> dict[str, object]:
    job_id = int(payload.get("ingestion_job_id") or 0)
    child_ids = [int(item) for item in payload.get("child_ingestion_job_ids") or [] if int(item or 0) > 0]
    symbol_total = int(payload.get("symbols_total") or 0)
    download_required = int(payload.get("symbols_download_required") or 0)
    download_skipped = int(payload.get("symbols_download_skipped_by_watermark") or 0)
    raw_only = bool(payload.get("skip_derivative_calculation"))
    overall_state: dict[str, object] = {
        "children_total": len(child_ids),
        "children_completed": 0,
        "children_succeeded": 0,
        "children_failed": 0,
        "active_fractions": {},
        "lock": threading.Lock(),
    }
    print_single_job_progress = _build_direct_market_data_progress_printer(
        task_name,
        progress=progress,
        verbose_small_batch=not child_ids or len(child_ids) <= 20,
        overall_state=overall_state,
        child_index=1,
        child_id=job_id,
    )

    def single_job_progress_callback(*args, **kwargs):
        if cancel_event is not None and cancel_event.is_set():
            raise InterruptedError("行情下载已取消")
        return print_single_job_progress(*args, **kwargs)

    try:
        if cancel_event is not None and cancel_event.is_set():
            raise InterruptedError("行情下载已取消")
        if child_ids:
            worker_count = max(1, min(int(max_workers or 1), len(child_ids)))
            if symbol_total > 0:
                summary_suffix = ""
                if download_required or download_skipped:
                    if raw_only:
                        summary_suffix = f"，需下载 {download_required}，已跳过 {download_skipped}"
                    else:
                        summary_suffix = f"，需下载 {download_required}，仅重算 {download_skipped}"
                progress.print(f"{task_name}: 执行 {symbol_total} 个去重合约，并发 {worker_count}{summary_suffix}")
            else:
                progress.print(f"{task_name}: 执行 {len(child_ids)} 个行情子任务，并发 {worker_count}")
            try:
                _execute_direct_market_data_children_in_process_pool(
                    task_name,
                    child_ids=child_ids,
                    max_workers=worker_count,
                    progress=progress,
                    poll_interval_seconds=1.0,
                    cancel_event=cancel_event,
                )
            except _MarketDataChildrenFailed:
                # 两阶段流水线保留下载失败摘要，继续处理已有行情。进程异常或
                # 未完成任务仍抛出，避免把未知执行状态当成可恢复的业务失败。
                if not raw_only:
                    raise
                snapshot = _snapshot_market_data_job(job_id)
                if str(snapshot.get("status") or "") not in MARKET_DATA_FAILURE_STATUSES:
                    raise
        elif str(payload.get("status") or "") not in MARKET_DATA_SUCCESS_STATUSES:
            execute_next_market_data_job(
                preferred_job_id=job_id,
                worker_name="cli-direct",
                on_progress=single_job_progress_callback,
            )
        result = _snapshot_market_data_job(job_id)
        result_status = str(result.get("status") or "")
        result_error = str(result.get("error_message") or "").strip()
        if result_status in MARKET_DATA_FAILURE_STATUSES and result_error:
            progress.print(f"{task_name}: 数据更新完成 status={result_status}，失败原因：{result_error}")
        else:
            progress.print(f"{task_name}: 数据更新完成 status={result_status}")
        return result
    finally:
        if job_id:
            _delete_market_data_job_tree(job_id, run_key=run_key)

def _execute_direct_market_data_children_in_process_pool(
    task_name: str,
    *,
    child_ids: list[int],
    max_workers: int,
    progress: TaskProgress,
    poll_interval_seconds: float,
    cancel_event: threading.Event | None = None,
) -> None:
    child_index_map = {child_id: index for index, child_id in enumerate(child_ids, start=1)}
    last_printed_signature = ""
    last_printed_at = 0.0

    def on_poll() -> None:
        nonlocal last_printed_signature, last_printed_at
        snapshot = _snapshot_direct_market_children_progress(child_ids, child_index_map=child_index_map)
        signature = str(snapshot.get("signature") or "")
        now = time.monotonic()
        if signature != last_printed_signature or now - last_printed_at >= 5.0:
            progress.print(f"{task_name}: {snapshot['message']}")
            last_printed_signature, last_printed_at = signature, now

    try:
        run_market_downloads(
            child_ids=child_ids, runtime_config=get_runtime_config(), max_workers=max_workers,
            on_poll=on_poll, poll_interval_seconds=poll_interval_seconds, cancel_event=cancel_event,
        )
    except DownloadProcessError as exc:
        raise RuntimeError(f"{task_name}: {exc}") from exc
    final_snapshot = _snapshot_direct_market_children_progress(child_ids, child_index_map=child_index_map)
    if str(final_snapshot.get("signature") or "") != last_printed_signature:
        progress.print(f"{task_name}: {final_snapshot['message']}")
    _assert_direct_market_children_finished(task_name, final_snapshot)

def _assert_direct_market_children_finished(task_name: str, snapshot: dict[str, object]) -> None:
    total = int(snapshot.get("total") or 0)
    completed = int(snapshot.get("completed") or 0)
    failed = int(snapshot.get("failed") or 0)
    cancelled = int(snapshot.get("cancelled") or 0)
    if completed < total:
        raise RuntimeError(f"{task_name}: 行情子任务未全部结束，{snapshot['message']}")
    if failed or cancelled:
        failure_message = str(snapshot.get("failure_message") or "").strip()
        suffix = f"，失败原因：{failure_message}" if failure_message else ""
        raise _MarketDataChildrenFailed(f"{task_name}: 行情子任务失败，{snapshot['message']}{suffix}")

def _snapshot_direct_market_children_progress(
    child_ids: list[int],
    *,
    child_index_map: dict[int, int],
) -> dict[str, object]:
    terminal_statuses = MARKET_DATA_SUCCESS_STATUSES | MARKET_DATA_FAILURE_STATUSES | {"cancelled"}
    with managed_session() as session:
        children = list(
            session.scalars(
                select(DataIngestionJob)
                .where(DataIngestionJob.id.in_(child_ids))
                .order_by(DataIngestionJob.id)
            )
        )
        missing_ids = sorted(set(child_ids) - {int(child.id) for child in children})
        total = len(missing_ids)
        completed = len(missing_ids)
        succeeded = 0
        failed = len(missing_ids)
        cancelled = 0
        running = 0
        queued = 0
        active_messages: list[str] = []
        failure_messages: list[str] = [f"行情子任务记录缺失：{missing_ids}"] if missing_ids else []
        for child in children:
            status = str(child.status or "")
            summary = dict(child.summary_json or {})
            child_total = max(int(summary.get("symbols_total") or child.targets_total or 0), 1)
            child_processed = min(int(summary.get("symbols_processed") or child.targets_completed or 0), child_total)
            total += child_total
            if status in MARKET_DATA_SUCCESS_STATUSES:
                completed += child_total
                succeeded += child_total
            elif status in MARKET_DATA_FAILURE_STATUSES:
                completed += child_total
                child_failed = int(summary.get("symbols_failed") or 0) + int(
                    summary.get("symbols_derivative_failed") or summary.get("derivative_failed") or 0
                )
                failed += min(child_total, child_failed) if child_failed > 0 else child_total
            elif status == "cancelled":
                completed += child_total
                cancelled += child_total
            elif status == "running":
                completed += child_processed
                running += max(child_total - child_processed, 1)
            else:
                queued += child_total
            if status not in terminal_statuses and len(active_messages) < 4:
                child_id = int(child.id)
                child_index = child_index_map.get(child_id, 0)
                active_messages.append(
                    f"job#{child_index} job_id={child_id} {_market_data_stage_message(status=status, summary=summary)}"
                )
            if status in MARKET_DATA_FAILURE_STATUSES and child.error_message and len(failure_messages) < 3:
                child_index = child_index_map.get(int(child.id), 0)
                failure_messages.append(
                    f"job#{child_index} job_id={int(child.id)} "
                    f"{_compact_direct_market_child_error(child.error_message)}"
                )
        pct = completed * 100 / total if total else 100.0
        active_suffix = f"，当前：{'；'.join(active_messages)}" if active_messages else ""
        message = (
            f"整体进度 {completed}/{total} ({pct:.1f}%)，成功 {succeeded}，失败 {failed}，"
            f"取消 {cancelled}，运行 {running}，排队 {queued}{active_suffix}"
        )
        signature = "|".join(
            [
                str(completed),
                str(succeeded),
                str(failed),
                str(cancelled),
                str(running),
                str(queued),
                ";".join(active_messages),
            ]
        )
        return {
            "message": message,
            "signature": signature,
            "total": total,
            "completed": completed,
            "succeeded": succeeded,
            "failed": failed,
            "cancelled": cancelled,
            "running": running,
            "queued": queued,
            "failure_message": "；".join(failure_messages),
        }
