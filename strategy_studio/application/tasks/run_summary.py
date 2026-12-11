"""任务汇总、失败归因和终端摘要。"""
from __future__ import annotations

from strategy_studio.application.tasks.market_job_lifecycle import MARKET_DATA_SUCCESS_STATUSES
from strategy_studio.application.tasks.market_progress import _compact_direct_market_child_error
from strategy_studio.domains.market_data.job_summary import (
    skipped_symbol_samples as _market_data_skipped_symbol_samples,
)
from strategy_studio.persistence.models import TaskRunItem

def _is_direct_success_status(status: object) -> bool:
    return str(status or "") in (MARKET_DATA_SUCCESS_STATUSES | {"succeeded"})

def _format_direct_task_failure_message(run_key: str, results: list[dict[str, object]]) -> str:
    failed_items = [item for item in results if not _is_direct_success_status(item.get("status"))]
    lines = [
        f"CLI 直跑任务失败：execution_id={run_key}，失败 {len(failed_items)}/{len(results)} 项。",
    ]
    for index, item in enumerate(failed_items[:5], start=1):
        name = str(item.get("name") or "-")
        kind = str(item.get("kind") or "-")
        status = str(item.get("status") or "unknown")
        reason = _format_direct_task_failure_reason(item)
        suffix = f"，原因：{reason}" if reason else ""
        lines.append(f"{index}. {name}（{kind}）status={status}{suffix}")
    if len(failed_items) > 5:
        lines.append(f"... 另有 {len(failed_items) - 5} 项失败，请查看上方任务日志。")
    return "\n".join(lines)

def _format_direct_task_failure_reason(item: dict[str, object]) -> str:
    reasons: list[str] = []
    error_message = _compact_direct_market_child_error(item.get("error_message"), max_length=300)
    if error_message:
        reasons.append(error_message)
    metric_labels = (
        ("symbols_failed", "下载失败 {} 个合约"),
        ("symbols_derivative_failed", "派生失败 {} 个合约"),
        ("failed_runs", "回测失败 {} 个样本"),
        ("in_memory_missing_symbols", "缺少 K 线 {} 个合约"),
    )
    for key, template in metric_labels:
        count = _safe_direct_failure_count(item.get(key))
        if count > 0:
            reasons.append(template.format(count))
    samples = _collect_direct_failure_samples(item, limit=3)
    if samples:
        reasons.append("失败样本：" + "；".join(samples))
    return "；".join(_dedupe_text_items(reasons)) or "未返回详细错误"

def _safe_direct_failure_count(value: object) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0

def _collect_direct_failure_samples(value: object, *, limit: int) -> list[str]:
    samples: list[str] = []

    def append_sample(raw: object) -> None:
        if len(samples) >= limit:
            return
        if isinstance(raw, (list, tuple)) and len(raw) >= 2:
            text = f"{raw[0]}: {raw[1]}"
        else:
            text = str(raw or "")
        text = _compact_direct_market_child_error(text, max_length=180)
        if text and text not in samples:
            samples.append(text)

    def walk(obj: object) -> None:
        if len(samples) >= limit:
            return
        if isinstance(obj, dict):
            for key in ("failed_symbols", "failure_messages", "error_samples"):
                raw_items = obj.get(key)
                if isinstance(raw_items, (list, tuple)):
                    for raw_item in raw_items:
                        append_sample(raw_item)
                        if len(samples) >= limit:
                            return
            if (
                not _is_direct_success_status(obj.get("status"))
                and obj.get("error_message")
                and obj is not value
            ):
                append_sample(obj.get("error_message"))
            for key in ("stage1_results", "stage2_results", "result", "children", "items"):
                child = obj.get(key)
                if child is not None:
                    walk(child)
                    if len(samples) >= limit:
                        return
        elif isinstance(obj, (list, tuple)):
            for child in obj:
                walk(child)
                if len(samples) >= limit:
                    return

    walk(value)
    return samples

def _dedupe_text_items(items: list[str]) -> list[str]:
    result: list[str] = []
    for item in items:
        text = str(item or "").strip()
        if text and text not in result:
            result.append(text)
    return result

def _aggregate_run_summary(items: list[TaskRunItem]) -> dict[str, object]:
    """聚合本次 run 所有 item 的 result_json，形成"运行结束汇总报告"。

    维度：
    - 行情（instrument_pipeline / 合约池 download）：下载/跳过/失败 symbol 数、K线行数
    - 回测（signal_backtest / symbol_pool_signal_backtest）：样本数、成功率、信号事件数、K线覆盖
    - 阶段耗时：按 item 列出 started_at → completed_at 的间隔
    - 导出路径：所有 item.export_path / result_json.export_path
    """

    started = min((item.started_at for item in items if item.started_at), default=None)
    completed = max((item.completed_at for item in items if item.completed_at), default=None)
    if started and completed and completed >= started:
        total_elapsed = round((completed - started).total_seconds(), 3)
    else:
        total_elapsed = None

    market_data = {
        "instrument_pipelines": 0,
        "symbols_total": 0,
        "symbols_processed": 0,
        "symbols_skipped": 0,
        "skipped_symbol_samples": [],
        "symbols_failed": 0,
        "symbols_derivative_failed": 0,
        "names_updated": 0,
        "names_already_named": 0,
        "names_not_found": 0,
        "bars_inserted": 0,
        "bars_updated": 0,
    }
    backtests = {
        "items": 0,
        "samples_total": 0,
        "samples_succeeded": 0,
        "samples_failed": 0,
        "signal_event_count": 0,
        "kline_coverage_symbols": 0,
        "kline_missing_symbols": 0,
    }
    export_paths: list[str] = []
    phases: list[dict[str, object]] = []

    for item in items:
        result = dict(item.result_json or {})
        phases.append(
            {
                "item_id": int(item.id),
                "item_order": int(item.item_order),
                "kind": str(item.kind or ""),
                "name": str(item.name or ""),
                "status": str(item.status or ""),
                "elapsed_seconds": _item_elapsed_seconds(item),
                "stage_message": str(item.stage_message or ""),
            }
        )
        kind = str(item.kind or "")
        if kind in {"instrument_pipeline", "market_signal_pipeline"}:
            # 行情类任务：合约池 download 写在 result_json.download；单合约行情写在 result_json.summary
            download_payload = dict(result.get("download") or {})
            inner = dict(download_payload.get("summary") or result.get("summary") or {})
            market_data["instrument_pipelines"] += 1
            market_data["symbols_total"] += int(
                inner.get("symbols_total") or download_payload.get("targets_total") or 0
            )
            market_data["symbols_processed"] += int(
                inner.get("symbols_processed") or download_payload.get("targets_completed") or 0
            )
            market_data["symbols_skipped"] += int(inner.get("symbols_skipped") or 0)
            for symbol in _market_data_skipped_symbol_samples(inner):
                samples = market_data["skipped_symbol_samples"]
                if isinstance(samples, list) and symbol not in samples and len(samples) < 5:
                    samples.append(symbol)
            market_data["symbols_failed"] += int(inner.get("symbols_failed") or 0)
            market_data["symbols_derivative_failed"] += int(
                inner.get("symbols_derivative_failed") or inner.get("derivative_failed") or 0
            )
            market_data["names_updated"] += int(inner.get("symbols_updated") or 0)
            market_data["names_already_named"] += int(inner.get("symbols_already_named") or 0)
            market_data["names_not_found"] += int(inner.get("symbols_not_found") or 0)
            market_data["bars_inserted"] += int(
                download_payload.get("rows_inserted") or result.get("rows_inserted") or 0
            )
            market_data["bars_updated"] += int(
                download_payload.get("rows_updated") or result.get("rows_updated") or 0
            )
        elif kind in {"signal_backtest", "symbol_pool_signal_backtest"}:
            backtests["items"] += 1
            backtests["samples_total"] += int(result.get("total_runs") or 0)
            backtests["samples_succeeded"] += int(result.get("success_runs") or 0)
            backtests["samples_failed"] += int(result.get("failed_runs") or 0)
            backtests["signal_event_count"] += int(result.get("signal_events") or 0)
            backtests["kline_coverage_symbols"] += int(result.get("in_memory_kline_coverage") or 0)
            backtests["kline_missing_symbols"] += int(result.get("in_memory_missing_symbols") or 0)
        for key in ("export_path", "export_paths"):
            value = result.get(key)
            if isinstance(value, str) and value:
                if value not in export_paths:
                    export_paths.append(value)
            elif isinstance(value, list):
                for path in value:
                    text = str(path) if path else ""
                    if text and text not in export_paths:
                        export_paths.append(text)
        item_export = getattr(item, "export_path", None)
        if isinstance(item_export, str) and item_export and item_export not in export_paths:
            export_paths.append(item_export)

    return {
        "total_items": len(items),
        "completed_items": sum(1 for item in items if item.status == "succeeded"),
        "failed_items": sum(1 for item in items if item.status in {"failed", "cancelled"}),
        "total_elapsed_seconds": total_elapsed,
        "started_at": started.isoformat() if started else None,
        "completed_at": completed.isoformat() if completed else None,
        "market_data": market_data,
        "backtests": backtests,
        "export_paths": export_paths,
        "phases": phases,
    }

def _item_elapsed_seconds(item: TaskRunItem) -> float | None:
    if not item.started_at or not item.completed_at:
        return None
    return round((item.completed_at - item.started_at).total_seconds(), 3)

def _print_run_summary(summary: dict[str, object]) -> None:
    """把 run_summary 渲染为可读报告，写到 stdout。"""

    border = "=" * 64
    print(border)
    print("CLI 运行汇总报告")
    print(border)
    total = int(summary.get("total_items") or 0)
    completed = int(summary.get("completed_items") or 0)
    failed = int(summary.get("failed_items") or 0)
    elapsed = summary.get("total_elapsed_seconds")
    elapsed_text = f"{elapsed:.1f}s" if isinstance(elapsed, (int, float)) else "-"
    print(
        f"任务：共 {total} 项，成功 {completed}，失败 {failed}；总耗时 {elapsed_text}"
    )
    if summary.get("started_at") and summary.get("completed_at"):
        print(f"时段：{summary['started_at']} → {summary['completed_at']}")

    market = dict(summary.get("market_data") or {})
    pipelines = int(market.get("instrument_pipelines") or 0)
    if pipelines:
        total_sym = int(market.get("symbols_total") or 0)
        processed_sym = int(market.get("symbols_processed") or 0)
        skipped_sym = int(market.get("symbols_skipped") or 0)
        skipped_samples = [str(item) for item in market.get("skipped_symbol_samples") or [] if str(item)]
        failed_sym = int(market.get("symbols_failed") or 0)
        derivative_failed_sym = int(market.get("symbols_derivative_failed") or 0)
        names_updated = int(market.get("names_updated") or 0)
        names_already_named = int(market.get("names_already_named") or 0)
        names_not_found = int(market.get("names_not_found") or 0)
        new_downloaded = max(processed_sym - skipped_sym, 0)
        bars_inserted = int(market.get("bars_inserted") or 0)
        bars_updated = int(market.get("bars_updated") or 0)
        print(
            "行情："
            f"{pipelines} 次 pipeline；"
            f"K 线完整 {processed_sym}/{total_sym} 个合约，"
            f"本次新下载 {new_downloaded}，本次跳过 {skipped_sym}，下载失败 {failed_sym}，"
            f"派生失败 {derivative_failed_sym}；"
            f"K线新增 {bars_inserted}，更新 {bars_updated}"
        )
        if names_updated or names_already_named or names_not_found:
            print(
                "名称："
                f"更新 {names_updated}，已存在中文名 {names_already_named}，未命中中文名 {names_not_found}"
            )
        if skipped_samples:
            print(f"行情跳过样例：{', '.join(skipped_samples)}（今日水位已完成）")

    backtests = dict(summary.get("backtests") or {})
    bt_items = int(backtests.get("items") or 0)
    if bt_items:
        samples = int(backtests.get("samples_total") or 0)
        succeeded = int(backtests.get("samples_succeeded") or 0)
        failed_bt = int(backtests.get("samples_failed") or 0)
        event_count = int(backtests.get("signal_event_count") or 0)
        coverage = int(backtests.get("kline_coverage_symbols") or 0)
        missing = int(backtests.get("kline_missing_symbols") or 0)
        if samples:
            line = (
                "回测："
                f"{bt_items} 个任务，共 {samples} 个样本；"
                f"成功 {succeeded}，失败 {failed_bt}；"
                f"信号事件累计 {event_count} 条"
            )
            if coverage or missing:
                line += f"；K线覆盖 {coverage} 个合约，缺失 {missing} 个"
            print(line)
        else:
            print(
                "回测："
                f"{bt_items} 个任务（单合约 / 非汇总模式）；"
                f"信号事件 {event_count} 条"
            )

    paths = [str(p) for p in (summary.get("export_paths") or []) if p]
    if paths:
        print("报告导出：")
        for path in paths:
            print(f"  - {path}")

    phases = list(summary.get("phases") or [])
    if phases:
        print("阶段耗时：")
        for phase in phases:
            elapsed_phase = phase.get("elapsed_seconds")
            elapsed_text_phase = (
                f"{elapsed_phase:.1f}s"
                if isinstance(elapsed_phase, (int, float))
                else "-"
            )
            print(
                f"  [{phase.get('item_order')}/{total}] "
                f"{phase.get('kind')}: {phase.get('name')} "
                f"({elapsed_text_phase}) {phase.get('status')}"
            )
    print(border)
