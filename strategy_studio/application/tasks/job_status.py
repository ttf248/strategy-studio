"""任务状态读取、等待、进度与耗时展示。"""
from __future__ import annotations

from strategy_studio.application.tasks.market_job_lifecycle import MARKET_DATA_FAILURE_STATUSES, MARKET_DATA_SUCCESS_STATUSES
from strategy_studio.application.tasks.market_progress import _market_data_stage_message, _top_symbol_timing_summary
from strategy_studio.application.tasks.market_job_lifecycle import _normalize_item_status
import time
from typing import Any
from loguru import logger
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from strategy_studio.application.tasks.models import MarketSignalPipelineTaskConfig, TaskConfig
from strategy_studio.application.tasks.progress import TaskProgress
from strategy_studio.domains.reports.queries import fetch_report_detail
from strategy_studio.domains.market_data.job_summary import (
    aggregate_child_timing_summary as _aggregate_child_timing_summary,
    child_skipped_symbol_samples as _market_data_child_skipped_samples,
    normalize_child_job_ids as _normalize_market_data_child_ids,
    summarize_ingestion_children as _summarize_ingestion_children,
)
from strategy_studio.persistence.models import BacktestJob, DataIngestionJob, TaskRunItem
from strategy_studio.persistence.repositories.task_runs import (
    recalculate_task_run_status,
    update_task_run_item_progress,
)
from strategy_studio.persistence.session import managed_session

TERMINAL_STATUSES = {"succeeded", "failed", "cancelled"}

def _task_item_progress_description(
    item: TaskRunItem,
    *,
    task: TaskConfig,
    result_json: dict[str, Any],
) -> str:
    """批量行情进入实际合约池后，不再重复显示静态的全池任务名。"""

    stage_message = str(item.stage_message or item.status)
    summary = dict(result_json.get("summary") or {})
    if isinstance(task, MarketSignalPipelineTaskConfig) and str(summary.get("current_pool_key") or "").strip():
        return stage_message
    return f"{item.name}: {stage_message}"

def _read_job_status(session, item: TaskRunItem) -> dict[str, Any]:
    if item.job_kind == "market_data":
        return _read_market_data_job_status(session, int(item.job_id or 0))
    if item.job_kind == "backtest":
        job = session.get(BacktestJob, item.job_id)
        if job is None:
            return _failed_payload("backtest_job_not_found", f"回测任务不存在：job_id={item.job_id}")
        runtime = dict(job.runtime_details_json or {})
        message = job.error_message or str(runtime.get("stage_message") or f"回测任务 {job.status}")
        return {
            "status": _normalize_item_status(job.status),
            "progress_pct": float(job.progress_pct or 0.0),
            "stage_key": str(runtime.get("stage_key") or job.status or "queued"),
            "stage_message": message,
            "result_json": {
                "job_id": job.id,
                "runtime": runtime,
                "reports": [{"id": report.id} for report in job.reports],
            },
            "error_message": job.error_message or "",
        }
    return _failed_payload("job_not_submitted", "任务尚未提交到 WorkPool 队列。")

def _read_market_data_job_status(session, job_id: int) -> dict[str, Any]:
    job = session.get(DataIngestionJob, job_id)
    if job is None:
        return _failed_payload("market_data_job_not_found", f"行情任务不存在：job_id={job_id}")
    total = int(job.targets_total or 0)
    completed = int(job.targets_completed or 0)
    summary = dict(job.summary_json or {})
    batch_progress = _market_data_batch_child_progress(session, job, summary)
    if batch_progress is not None:
        total = int(batch_progress["total"])
        completed = int(batch_progress["completed"])
        summary = dict(batch_progress["summary"])
        progress_pct = float(batch_progress["progress_pct"])
    else:
        progress_pct = _market_data_progress_pct(
            status=str(job.status or ""),
            total=total,
            completed=completed,
            summary=summary,
        )
    stage = str(summary.get("worker_stage") or job.status or "queued")
    message = job.error_message or _market_data_stage_message(status=str(job.status or ""), summary=summary)
    return {
        "status": _normalize_item_status(job.status),
        "progress_pct": progress_pct,
        "stage_key": stage,
        "stage_message": message,
        "result_json": {
            "job_id": job.id,
            "rows_inserted": job.rows_inserted,
            "rows_updated": job.rows_updated,
            "targets_total": job.targets_total,
            "targets_completed": job.targets_completed,
            "summary": summary,
        },
        "error_message": job.error_message or "",
    }

def _market_data_batch_child_progress(
    session,
    parent: DataIngestionJob,
    summary: dict[str, Any],
) -> dict[str, Any] | None:
    parent_status = str(parent.status or "")
    child_ids = _normalize_market_data_child_ids(summary.get("child_ingestion_job_ids"))
    if not child_ids:
        return None
    children_by_id = {
        int(child.id): child
        for child in session.scalars(
            select(DataIngestionJob)
            .where(DataIngestionJob.id.in_(child_ids))
            .order_by(DataIngestionJob.id)
        )
    }
    children = [children_by_id[child_id] for child_id in child_ids if child_id in children_by_id]
    if not children:
        return None
    aggregated_child_timing = _aggregate_child_timing_summary(children)
    if parent_status in MARKET_DATA_SUCCESS_STATUSES | MARKET_DATA_FAILURE_STATUSES | {"cancelled"}:
        if aggregated_child_timing:
            return {
                "total": max(int(summary.get("symbols_total") or 0), 1),
                "completed": max(int(summary.get("symbols_total") or 0), 1),
                "progress_pct": 100.0,
                "summary": {**summary, **aggregated_child_timing},
            }
        return None

    terminal_statuses = MARKET_DATA_SUCCESS_STATUSES | MARKET_DATA_FAILURE_STATUSES | {"cancelled"}
    success_statuses = MARKET_DATA_SUCCESS_STATUSES
    child_totals = {
        int(child.id): max(
            int(dict(child.summary_json or {}).get("symbols_total") or child.targets_total or 0),
            1,
        )
        for child in children
    }
    total = sum(child_totals.values())
    completed = 0
    for child in children:
        child_status = str(child.status or "")
        child_total = child_totals[int(child.id)]
        if child_status in terminal_statuses:
            completed += child_total
        else:
            completed += min(
                int(dict(child.summary_json or {}).get("symbols_processed") or child.targets_completed or 0),
                child_total,
            )
    child_failure = _summarize_ingestion_children(
        children,
        terminal_statuses=terminal_statuses,
        success_statuses=success_statuses,
        include_non_terminal_summary_counts=True,
        count_skipped_status=False,
    )
    failed = int(child_failure["symbols_failed"])
    derivative_failed = int(child_failure["symbols_derivative_failed"])
    skipped = int(child_failure["symbols_skipped"])
    download_skipped = sum(
        int(dict(child.summary_json or {}).get("symbols_download_skipped_by_watermark") or 0)
        for child in children
    )
    skipped_samples = _market_data_child_skipped_samples(children)
    succeeded = max(completed - failed - derivative_failed - skipped, 0)
    running = sum(1 for child in children if str(child.status or "") in {"running", "cancel_requested"})
    queued = sum(1 for child in children if str(child.status or "") in {"queued", "waiting"})
    active_stage = ""
    active_pool_key = ""
    active_pool_name = ""
    for child in children:
        child_status = str(child.status or "")
        if child_status not in {"running", "cancel_requested"}:
            continue
        child_summary = dict(child.summary_json or {})
        if not active_stage:
            active_stage = _market_data_stage_message(status=child_status, summary=child_summary)
            child_scope = dict(child.target_scope_json or {})
            active_pool_key = str(child_scope.get("source_pool_key") or child_summary.get("source_pool_key") or "").strip()
            active_pool_name = str(child_scope.get("source_pool_name") or child_summary.get("source_pool_name") or "").strip()

    progress_pct = 100.0 if completed >= total else round(min(max(completed / total * 100.0, 1.0), 99.0), 1)
    status_text = (
        f"批量行情 pipeline：完成 {completed}/{total}，成功 {succeeded}，下载失败 {failed}，"
        f"派生失败 {derivative_failed}，K线下载跳过 {download_skipped}，其他跳过 {skipped}，"
        f"运行任务 {running}，排队任务 {queued}"
    )
    if active_stage:
        pool_label = active_pool_name or active_pool_key
        if active_pool_key and active_pool_name and active_pool_key != active_pool_name:
            pool_label = f"{active_pool_name} ({active_pool_key})"
        status_text = f"合约池 {pool_label}：{status_text}；{active_stage}" if pool_label else f"{status_text}；{active_stage}"
    aggregated_child_timing = _aggregate_child_timing_summary(children)
    batch_summary = {
        **summary,
        "worker_stage": "running" if completed < total else str(parent.status or "running"),
        "symbols_total": total,
        "symbols_processed": completed,
        "symbols_failed": failed,
        "symbols_derivative_failed": derivative_failed,
        "derivative_failed": derivative_failed,
        "symbols_skipped": skipped,
        "symbols_download_skipped_by_watermark": download_skipped,
        "skipped_symbol_samples": skipped_samples,
        "skipped_symbols_by_process_date": skipped_samples,
        "children_succeeded": succeeded,
        "children_running": running,
        "children_queued": queued,
        "progress_pct": progress_pct,
        "stage_message": status_text,
        "current_pool_key": active_pool_key,
        "current_pool_name": active_pool_name,
        **aggregated_child_timing,
    }
    return {
        "total": total,
        "completed": completed,
        "progress_pct": progress_pct,
        "summary": batch_summary,
    }

def _market_data_progress_pct(*, status: str, total: int, completed: int, summary: dict[str, Any]) -> float:
    normalized_status = str(status or "")
    if normalized_status in MARKET_DATA_SUCCESS_STATUSES | MARKET_DATA_FAILURE_STATUSES | {"cancelled"}:
        return 100.0
    steps_total = int(summary.get("pipeline_steps_total") or 0)
    if steps_total > 0:
        completed_steps = int(summary.get("pipeline_steps_completed") or completed or 0)
        symbols_total = int(summary.get("symbols_total") or 0)
        symbols_processed = int(summary.get("symbols_processed") or 0)
        current_step_fraction = 0.0
        if symbols_total > 0 and completed_steps < steps_total:
            current_step_fraction = min(max(symbols_processed / symbols_total, 0.0), 1.0)
        percent = (min(completed_steps, steps_total) + current_step_fraction) / steps_total * 100.0
        return round(min(max(percent, 1.0), 99.0), 1)
    if total > 0:
        return round(min(max(completed / total * 100.0, 1.0), 99.0), 1)
    return 5.0

def _market_data_timing_lines(result_json: dict[str, Any]) -> list[str]:
    summary = dict(result_json.get("summary") or {})
    workflow_results = summary.get("workflow_results")
    if not isinstance(workflow_results, list) or not workflow_results:
        if str(summary.get("skip_reason") or "") == "process_success_date" or str(summary.get("status") or "") == "skipped":
            return ["耗时拆分：行情 pipeline 今日已处理，本次跳过下载和计算。"]
        return _market_data_timing_lines_from_symbol_timings(summary)
    lines = ["耗时拆分："]
    pipeline_timing = dict(summary.get("pipeline_timing") or {})
    if pipeline_timing:
        lines.append(
            "  合计：下载 {download:.1f}s，入库 {raw:.1f}s，计算 {derivative:.1f}s，总计 {total:.1f}s".format(
                download=float(pipeline_timing.get("download_seconds") or 0.0),
                raw=float(pipeline_timing.get("raw_sync_seconds") or 0.0),
                derivative=float(pipeline_timing.get("derivative_seconds") or 0.0),
                total=float(pipeline_timing.get("total_seconds") or 0.0),
            )
        )
    total_frame = 0.0
    total_indicator = 0.0
    total_signal = 0.0
    for step in workflow_results:
        if not isinstance(step, dict):
            continue
        timing = dict(step.get("timing") or {})
        if not timing:
            continue
        label = str(step.get("step_label") or step.get("step") or "pipeline 步骤")
        interval = str(step.get("interval") or "")
        frame_s = float(timing.get("frame_seconds") or 0.0)
        indicator_s = float(timing.get("indicator_seconds") or 0.0)
        signal_s = float(timing.get("signal_seconds") or 0.0)
        total_frame += frame_s
        total_indicator += indicator_s
        total_signal += signal_s
        lines.append(
            "  {label}{interval}：下载 {download:.1f}s，入库 {raw:.1f}s，计算 {derivative:.1f}s，总计 {total:.1f}s；"
            "K线新增 {inserted} / 更新 {updated}".format(
                label=label,
                interval=f"({interval})" if interval else "",
                download=float(timing.get("download_seconds") or 0.0),
                raw=float(timing.get("raw_sync_seconds") or 0.0),
                derivative=float(timing.get("derivative_seconds") or 0.0),
                total=float(timing.get("total_seconds") or 0.0),
                inserted=int(step.get("bars_inserted") or 0),
                updated=int(step.get("bars_updated") or 0),
            )
        )
        if frame_s > 0 or indicator_s > 0 or signal_s > 0:
            lines.append(
                "    其中：数据加载 {frame:.1f}s，指标 {indicator:.1f}s，信号+闭环 {signal:.1f}s".format(
                    frame=frame_s,
                    indicator=indicator_s,
                    signal=signal_s,
                )
            )
    all_symbol_timings: list[dict[str, Any]] = []
    for step in workflow_results:
        if not isinstance(step, dict):
            continue
        step_sym_timings = step.get("symbol_timings")
        if isinstance(step_sym_timings, list):
            all_symbol_timings.extend(step_sym_timings)
    _append_top_symbols(lines, all_symbol_timings)
    if total_frame > 0 or total_indicator > 0 or total_signal > 0:
        lines.append(
            "  派生子阶段合计：数据加载 {frame:.1f}s，指标 {indicator:.1f}s，信号+闭环 {signal:.1f}s".format(
                frame=total_frame,
                indicator=total_indicator,
                signal=total_signal,
            )
        )
    return lines if len(lines) > 1 else []

def _market_data_timing_lines_from_symbol_timings(summary: dict[str, Any]) -> list[str]:
    """当 workflow_results 为空时，从 children 聚合的 symbol_timings 构建耗时输出。"""
    symbol_timings = summary.get("symbol_timings")
    if not isinstance(symbol_timings, list) or not symbol_timings:
        return []
    sub_stage = dict(summary.get("sub_stage_timing") or {})
    derivative_total = float(sub_stage.get("frame_seconds") or 0.0) + \
        float(sub_stage.get("indicator_seconds") or 0.0) + \
        float(sub_stage.get("signal_seconds") or 0.0)
    lines = ["耗时拆分："]
    lines.append(
        "  合计（内存批算 {n} 个标的）：计算 {derivative:.1f}s".format(
            n=len(symbol_timings),
            derivative=round(derivative_total, 1),
        )
    )
    bulk_load = float(sub_stage.get("bulk_load_seconds") or 0.0)
    if bulk_load > 0:
        lines.append("    批量加载K线: {:.1f}s".format(bulk_load))
    if sub_stage:
        lines.append(
            "    其中：数据加载 {frame:.1f}s，指标 {indicator:.1f}s，信号+闭环 {signal:.1f}s".format(
                frame=float(sub_stage.get("frame_seconds") or 0.0),
                indicator=float(sub_stage.get("indicator_seconds") or 0.0),
                signal=float(sub_stage.get("signal_seconds") or 0.0),
            )
        )
    _append_top_symbols(lines, list(symbol_timings))
    return lines if len(lines) > 1 else []

def _append_top_symbols(lines: list[str], symbol_timings: list[dict[str, Any]]) -> None:
    summary = _top_symbol_timing_summary(symbol_timings)
    if summary:
        lines.append(f"  {summary}")

def _wait_pool_download_job(
    item_id: int,
    *,
    download_job_id: int,
    task_name: str,
    task_handle,
    progress: TaskProgress,
    monitor_interval_seconds: float,
) -> None:
    last_message = ""
    last_progress_print_at = 0.0
    while True:
        with managed_session() as session:
            status_payload = _read_market_data_job_status(session, download_job_id)
        status = str(status_payload["status"])
        download_pct = float(status_payload["progress_pct"])
        message = str(status_payload["stage_message"])
        item_pct = round(2.0 + download_pct * 0.23, 1)
        _update_pool_item(
            item_id,
            status="failed" if status in {"failed", "cancelled"} else "running",
            progress_pct=item_pct if status not in TERMINAL_STATUSES else 25.0,
            stage_key=f"download_{status_payload['stage_key']}",
            stage_message=f"合约池行情下载：{message}",
            result_json={"download_job_id": download_job_id, "download": status_payload["result_json"]},
            error_message=str(status_payload.get("error_message") or "") if status != "succeeded" else "",
        )
        description = f"{task_name}: 合约池行情下载 {download_pct:.1f}%"
        progress.update(task_handle, completed=item_pct, description=description)
        now = time.monotonic()
        if message != last_message or now - last_progress_print_at >= 15.0:
            logger.info("CLI 合约池行情进度: item_id={} {}", item_id, message)
            progress.print(_format_pool_download_progress_line(status_payload))
            last_message = message
            last_progress_print_at = now
        if status in TERMINAL_STATUSES:
            for line in _market_data_timing_lines(dict(status_payload.get("result_json") or {})):
                progress.print(line)
            if status != "succeeded":
                raise RuntimeError(str(status_payload.get("error_message") or message))
            return
        time.sleep(max(0.2, monitor_interval_seconds))

def _format_pool_download_progress_line(status_payload: dict[str, Any]) -> str:
    result_json = dict(status_payload.get("result_json") or {})
    summary = dict(result_json.get("summary") or {})
    completed = int(result_json.get("targets_completed") or 0)
    total = int(result_json.get("targets_total") or 0)
    symbols_processed = int(summary.get("symbols_processed") or completed)
    symbols_total = int(summary.get("symbols_total") or total)
    failed = int(summary.get("symbols_failed") or 0)
    derivative_failed = int(summary.get("symbols_derivative_failed") or summary.get("derivative_failed") or 0)
    skipped = int(summary.get("symbols_skipped") or 0)
    download_skipped = int(summary.get("symbols_download_skipped_by_watermark") or 0)
    succeeded = int(summary.get("children_succeeded") or max(symbols_processed - failed - derivative_failed - skipped, 0))
    job_id = result_json.get("job_id")
    pool_key = str(summary.get("current_pool_key") or "").strip()
    pool_name = str(summary.get("current_pool_name") or "").strip()
    pool_label = pool_name or pool_key
    if pool_key and pool_name and pool_key != pool_name:
        pool_label = f"{pool_name} ({pool_key})"
    pool_text = f" 当前合约池={pool_label}" if pool_label else ""
    if symbols_total > 0:
        return (
            "合约池行情下载进度: "
            f"job_id={job_id}{pool_text} 完成 {symbols_processed}/{symbols_total}，成功 {succeeded}，"
            f"下载失败 {failed}，派生失败 {derivative_failed}，K线下载跳过 {download_skipped}，"
            f"其他跳过 {skipped}，"
            f"状态 {status_payload.get('status')}，阶段 {status_payload.get('stage_message')}"
        )
    return (
        "合约池行情下载进度: "
        f"job_id={job_id} 完成 {completed}/{total}，状态 {status_payload.get('status')}，"
        f"阶段 {status_payload.get('stage_message')}"
    )

def _wait_pool_backtest_jobs(
    item_id: int,
    *,
    job_plan: dict[int, dict[str, object]],
    task_name: str,
    task_handle,
    progress: TaskProgress,
    monitor_interval_seconds: float,
) -> list[dict[str, object]]:
    total = len(job_plan)
    last_completed = -1
    while True:
        snapshots = _load_pool_backtest_job_snapshots(tuple(job_plan))
        completed = sum(1 for item in snapshots if item["status"] in TERMINAL_STATUSES)
        succeeded = sum(1 for item in snapshots if item["status"] == "succeeded")
        failed = sum(1 for item in snapshots if item["status"] in {"failed", "cancelled"})
        progress_pct = round(25.0 + (completed / total * 70.0 if total else 70.0), 1)
        active = next((item for item in snapshots if item["status"] not in TERMINAL_STATUSES), None)
        stage_message = (
            f"回测执行中：完成 {completed}/{total}，成功 {succeeded}，失败 {failed}"
            + (f"，当前 job={active['job_id']} {active['stage_message']}" if active else "")
        )
        _update_pool_item(
            item_id,
            status="running",
            progress_pct=progress_pct,
            stage_key="running_backtests",
            stage_message=stage_message,
            result_json={
                "backtest_jobs_total": total,
                "backtest_jobs_completed": completed,
                "backtest_jobs_succeeded": succeeded,
                "backtest_jobs_failed": failed,
            },
        )
        progress.update(task_handle, completed=progress_pct, description=f"{task_name}: {stage_message}")
        if completed != last_completed:
            progress.print(f"合约池回测进度: 完成 {completed}/{total}，成功 {succeeded}，失败 {failed}")
            last_completed = completed
        if completed == total:
            return [_build_pool_run_row(item, job_plan[int(item["job_id"])]) for item in snapshots]
        time.sleep(max(0.2, monitor_interval_seconds))

def _load_pool_backtest_job_snapshots(job_ids: tuple[int, ...]) -> list[dict[str, object]]:
    with managed_session() as session:
        jobs = list(
            session.scalars(
                select(BacktestJob)
                .options(selectinload(BacktestJob.reports))
                .where(BacktestJob.id.in_(job_ids))
                .order_by(BacktestJob.id)
            )
        )
        snapshots = [
            {
                "job_id": int(job.id),
                "status": _normalize_item_status(str(job.status or "")),
                "progress_pct": float(job.progress_pct or 0.0),
                "stage_message": str((job.runtime_details_json or {}).get("stage_message") or job.status or ""),
                "error_message": str(job.error_message or ""),
                "report_id": int(job.reports[0].id) if job.reports else None,
            }
            for job in jobs
        ]
    found_ids = {int(item["job_id"]) for item in snapshots}
    for missing_id in sorted(set(job_ids) - found_ids):
        snapshots.append(
            {
                "job_id": missing_id,
                "status": "failed",
                "progress_pct": 100.0,
                "stage_message": "回测任务记录不存在。",
                "error_message": f"回测任务不存在：job_id={missing_id}",
                "report_id": None,
            }
        )
    snapshots.sort(key=lambda item: int(item["job_id"]))
    return snapshots

def _build_pool_run_row(snapshot: dict[str, object], plan: dict[str, object]) -> dict[str, object]:
    row = {**plan, **snapshot}
    if snapshot.get("status") != "succeeded" or not snapshot.get("report_id"):
        return row
    report_payload = fetch_report_detail(int(snapshot["report_id"]))
    if report_payload is None:
        return {**row, "status": "failed", "error_message": f"报告不存在：report_id={snapshot['report_id']}"}
    metrics = dict(report_payload.get("summary_metrics") or {})
    performance = dict(metrics.get("performance") or {})
    risk = dict(metrics.get("risk") or {})
    risk_adjusted = dict(metrics.get("risk_adjusted") or {})
    trade_quality = dict(metrics.get("trade_quality") or {})
    capital = dict(metrics.get("capital") or {})
    return {
        **row,
        "net_return_pct": performance.get("cumulative_return_pct"),
        "annual_return_pct": performance.get("annual_return_pct"),
        "max_drawdown_pct": risk.get("max_drawdown_pct"),
        "sharpe_ratio": risk_adjusted.get("sharpe_ratio"),
        "win_rate_pct": trade_quality.get("win_rate_pct"),
        "trade_count": trade_quality.get("trade_count"),
        "total_capital": capital.get("total_capital") or performance.get("total_capital"),
        "final_equity": capital.get("final_equity") or performance.get("final_equity"),
        "net_pnl": capital.get("net_pnl") or performance.get("net_pnl"),
        "gross_profit": trade_quality.get("gross_profit"),
        "gross_loss": trade_quality.get("gross_loss"),
        "transaction_cost": trade_quality.get("transaction_cost"),
        "profit_factor": trade_quality.get("profit_factor"),
        "equity_curve": _pool_equity_curve_payload(report_payload.get("equity_curve") or []),
    }

def _pool_equity_curve_payload(rows: object) -> list[dict[str, object]]:
    """池级汇总只保留日期、权益和归一净值，避免携带单报告完整明细。"""

    result: list[dict[str, object]] = []
    if not isinstance(rows, list):
        return result
    first_equity: float | None = None
    for row in rows:
        if not isinstance(row, dict):
            continue
        from strategy_studio.application.tasks.report_exports import _to_optional_float

        equity = _to_optional_float(row.get("equity"))
        if equity is None or equity <= 0:
            continue
        if first_equity is None:
            first_equity = equity
        result.append(
            {
                "curve_time": str(row.get("curve_time") or "")[:10],
                "equity": equity,
                "normalized_equity": equity / first_equity if first_equity else None,
            }
        )
    return result

def _update_pool_item(
    item_id: int,
    *,
    status: str,
    progress_pct: float,
    stage_key: str,
    stage_message: str,
    result_json: dict[str, object] | None = None,
    error_message: str = "",
    export_path: str | None = None,
) -> None:
    with managed_session() as session:
        item = session.get(TaskRunItem, item_id)
        if item is None:
            raise RuntimeError(f"任务项不存在：item_id={item_id}")
        update_task_run_item_progress(
            session,
            item,
            status=status,
            progress_pct=progress_pct,
            stage_key=stage_key,
            stage_message=stage_message,
            result_json=result_json,
            error_message=error_message,
            export_path=export_path,
        )
        recalculate_task_run_status(session, item.run)
        session.commit()

def _failed_payload(stage_key: str, message: str) -> dict[str, Any]:
    return {
        "status": "failed",
        "progress_pct": 100.0,
        "stage_key": stage_key,
        "stage_message": message,
        "result_json": {},
        "error_message": message,
    }
