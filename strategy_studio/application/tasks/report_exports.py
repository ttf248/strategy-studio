"""任务报告导出、附件、路径和导出记录协调。"""
from __future__ import annotations

import math
import os
import time
from pathlib import Path
import pandas as pd
from loguru import logger
from strategy_studio.core.research_prices import adjusted_ohlcv_frame
from strategy_studio.core.runtime_config import PROJECT_ROOT
from strategy_studio.application.tasks.models import (
    SignalBacktestTaskConfig,
    SymbolPoolSignalBacktestTaskConfig,
    TaskExportConfig,
)
from strategy_studio.domains.backtests.service import fetch_job
from strategy_studio.domains.reports.queries import fetch_report_detail
from strategy_studio.domains.backtests.execution import _clip_price_frame_to_validation_window
from strategy_studio.domains.reports.export_paths import build_export_path
from strategy_studio.domains.reports.svg_exports import render_report_charts_svg, render_report_svg
from strategy_studio.domains.reports.pdf_exports import render_report_pdf
from strategy_studio.domains.reports.html_exports import render_report_html
from strategy_studio.domains.reports.csv_exports import (
    render_report_csv,
    render_report_drawdown_csv,
    render_report_equity_csv,
    render_report_events_csv,
    render_report_kline_csv,
    render_report_trades_csv,
)
from strategy_studio.domains.reports.pool_summary import (
    render_pool_backtest_charts_svg,
    render_pool_backtest_manifest_json,
    render_pool_backtest_summary_csv,
    render_pool_backtest_summary_html,
    render_pool_backtest_summary_svg,
    render_pool_symbol_summary_csv,
    render_pool_window_summary_csv,
    _render_run_kline_svg,
    _render_run_return_curve_svg,
    _render_run_sharpe_drawdown_svg,
    _safe_window_label_for_filename,
)
from strategy_studio.persistence.models import TaskRunItem
from strategy_studio.persistence.principal import resolve_principal_key
from strategy_studio.persistence.repositories.market_data import load_backtest_price_frame_from_database
from strategy_studio.core.dataframes import iter_dataframe_records
from strategy_studio.persistence.repositories.task_runs import update_task_run_item_progress
from strategy_studio.persistence.repositories.user_artifacts import create_export_record
from strategy_studio.persistence.session import managed_session

def _resolve_direct_single_export_target(task: SignalBacktestTaskConfig) -> tuple[Path, str]:
    safe_symbol = task.symbol.upper().replace(".", "_").replace("/", "_")
    safe_signal = task.signal_key.replace(".", "_")
    filename = f"{safe_symbol}_{task.interval}_{safe_signal}_{int(time.time())}.html"
    if not task.export.path:
        relative = Path("outputs") / "cli-reports" / filename
        return PROJECT_ROOT / relative, str(relative).replace(os.sep, "/")
    configured = Path(task.export.path).expanduser()
    if not configured.is_absolute():
        configured = (PROJECT_ROOT / configured).resolve()
    if configured.suffix:
        actual = configured.with_suffix(".html")
        return actual, str(actual).replace(os.sep, "/")
    actual = configured / filename
    return actual, str(actual).replace(os.sep, "/")

def _resolve_direct_pool_export_target(task: SymbolPoolSignalBacktestTaskConfig) -> tuple[Path, str]:
    folder_name = f"pool-{task.symbol_pool}-{task.signal_key}-{int(time.time())}"
    if not task.export.path:
        relative_dir = Path("outputs") / "cli-reports" / folder_name
        actual_dir = PROJECT_ROOT / relative_dir
        return actual_dir, (str(relative_dir / "index.html")).replace(os.sep, "/")
    configured = Path(task.export.path).expanduser()
    if not configured.is_absolute():
        configured = (PROJECT_ROOT / configured).resolve()
    if configured.suffix:
        actual = configured.with_suffix(".html")
        return actual.parent, str(actual).replace(os.sep, "/")
    actual_dir = configured / folder_name
    return actual_dir, str(actual_dir / "index.html").replace(os.sep, "/")

def _resolve_in_memory_single_export_target(task: SignalBacktestTaskConfig) -> tuple[Path, str]:
    """单合约内存通道的报告落盘路径（无需 report_id）。"""

    fmt = task.export.format if task.export.format in {"html", "svg", "csv", "pdf"} else "html"
    safe_symbol = task.symbol.upper().replace(".", "_").replace("/", "_")
    safe_signal = task.signal_key.replace(".", "_")
    filename = f"{safe_symbol}_{task.interval}_{safe_signal}_{int(time.time())}.{fmt}"
    if not task.export.path:
        relative = Path("outputs") / "cli-reports" / filename
        return PROJECT_ROOT / relative, str(relative).replace(os.sep, "/")
    configured = Path(task.export.path).expanduser()
    if not configured.is_absolute():
        configured = (PROJECT_ROOT / configured).resolve()
    if configured.suffix:
        return configured, str(configured)
    actual = configured / filename
    return actual, str(actual)

def _resolve_in_memory_single_rolling_export_target(task: SignalBacktestTaskConfig) -> tuple[Path, str]:
    """单合约滚动窗口汇总报告路径。

    每次报告都放进独立目录：``<stem>/index.<fmt>``，主报告与所有附件（CSV / JSON / 聚合 SVG /
    每窗口 SVG）共存，避免在 ``cli-reports/`` 顶层堆一堆带重复前缀的扁平文件。
    """

    fmt = task.export.format if task.export.format in {"html", "svg", "csv"} else "html"
    safe_symbol = task.symbol.upper().replace(".", "_").replace("/", "_")
    safe_signal = task.signal_key.replace(".", "_")
    folder_name = f"{safe_symbol}_{task.interval}_{safe_signal}_rolling_{int(time.time())}"
    if not task.export.path:
        relative_dir = Path("outputs") / "cli-reports" / folder_name
        actual_dir = PROJECT_ROOT / relative_dir
        return actual_dir, (str(relative_dir / f"index.{fmt}")).replace(os.sep, "/")
    configured = Path(task.export.path).expanduser()
    if not configured.is_absolute():
        configured = (PROJECT_ROOT / configured).resolve()
    if configured.suffix:
        # 用户给了具体文件路径 → 退化到旧行为（写到该文件，不强制建子目录）。
        return configured.parent, str(configured).replace(os.sep, "/")
    actual_dir = configured / folder_name
    return actual_dir, (str(actual_dir / f"index.{fmt}")).replace(os.sep, "/")

def _resolve_pool_export_target(task: SymbolPoolSignalBacktestTaskConfig) -> tuple[Path, str]:
    """合约池报告目录解析。

    默认把所有附件放进 ``<stem>/`` 目录：主报告 ``<stem>/index.<fmt>``，附件短文件名
    （runs.csv / windows.csv / symbols.csv / manifest.json / charts.svg），
    每窗口 SVG 进一步组织到 ``<stem>/windows/<window_safe>/{return,sharpe,kline}.svg``。
    父目录已经隔离，文件本身不再带重复前缀。
    """

    export = task.export
    suffix = export.format if export.format in {"html", "svg", "csv"} else "html"
    folder_name = f"pool-{task.symbol_pool}-{task.signal_key}-{int(time.time())}"
    if not export.path:
        relative_dir = Path("outputs") / "cli-reports" / folder_name
        actual_dir = PROJECT_ROOT / relative_dir
        return actual_dir, (str(relative_dir / f"index.{suffix}")).replace(os.sep, "/")
    configured = Path(export.path).expanduser()
    if not configured.is_absolute():
        configured = (PROJECT_ROOT / configured).resolve()
    if configured.suffix:
        # 用户显式指定了带后缀的输出文件 → 退化到旧行为，单文件导出。
        return configured.parent, str(configured).replace(os.sep, "/")
    actual_dir = configured / folder_name
    return actual_dir, (str(actual_dir / f"index.{suffix}")).replace(os.sep, "/")

def _render_pool_backtest_summary_export(payload: dict[str, object], *, fmt: str) -> bytes:
    if fmt == "html":
        return render_pool_backtest_summary_html(payload)
    if fmt == "svg":
        return render_pool_backtest_summary_svg(payload)
    if fmt == "csv":
        return render_pool_backtest_summary_csv(payload)
    raise RuntimeError(f"池级汇总报告暂不支持导出格式：{fmt}")

def _write_pool_report_bundle(
    payload: dict[str, object],
    *,
    export_path: Path,
    payload_path: str,
    fmt: str,
    include_sidecars: bool = True,
) -> tuple[dict[str, str], bytes]:
    """写出池级 / 单合约滚动 报告包到独立目录。

    新版结构（``export_path`` = 报告目录，例如 ``outputs/cli-reports/<stem>/``）：

    - ``index.html``（或 ``index.svg`` / ``index.csv``）：主报告；
    - ``runs.csv`` / ``windows.csv`` / ``symbols.csv`` / ``manifest.json`` / ``charts.svg``：
      短文件名的附件，与主报告平级；
    - ``windows/<window_label_safe>/{return,sharpe,kline}.svg``：每窗口 3 张独立 SVG。

    父目录（``<stem>``）已经用时间戳 + 标的 + 信号隔离，因此文件本身不再带
    重复前缀。所有相对路径（HTML 里的 ``<img>``、附件清单）都基于报告根目录计算。
    """

    artifact_paths: dict[str, str] = {"summary": payload_path}
    payload_for_render = dict(payload)
    if fmt in {"html", "svg"}:
        # export_path 现在是目录而不是文件。``payload_path`` 是 ``<dir>/index.<fmt>``。
        report_dir = export_path
        report_dir.mkdir(parents=True, exist_ok=True)
        # ``relative_to`` 报告根目录，用于 HTML 内 <img> 引用和附件清单。
        # 简化路径：删掉 ``index.<fmt>`` 后缀就是目录相对路径。
        if "/" in payload_path:
            report_root_rel = payload_path.rsplit("/", 1)[0]
        else:
            report_root_rel = ""
        is_single_rolling = str(payload.get("report_kind") or "") == "single_symbol_rolling"

        def _sidecar(filename: str) -> str:
            """生成相对报告根目录的附件路径（用于 artifact_paths 字典与 HTML 引用）。"""
            if report_root_rel:
                return f"{report_root_rel}/{filename}"
            return filename

        if include_sidecars:
            sidecars: list[tuple[str, str, Path, Callable]] = [
                ("runs_csv", "样本明细 CSV", report_dir / "runs.csv", render_pool_backtest_summary_csv),
                ("windows_csv", "窗口稳定性 CSV", report_dir / "windows.csv", render_pool_window_summary_csv),
                ("charts_svg", "图表附件 SVG", report_dir / "charts.svg", render_pool_backtest_charts_svg),
            ]
            if is_single_rolling:
                sidecars.append(("manifest_json", "复现清单 JSON", report_dir / "manifest.json", render_pool_backtest_manifest_json))
            else:
                sidecars.append(("symbols_csv", "标的排行 CSV", report_dir / "symbols.csv", render_pool_symbol_summary_csv))
            for key, _, path, renderer in sidecars:
                rel = _sidecar(path.name)
                artifact_paths[key] = rel
                _write_export_file(path, renderer(payload))

            # 每窗口 SVG 写到 windows/<window_safe>/{kind}.svg。
            succeeded_runs = [
                item for item in (payload.get("runs") or [])
                if isinstance(item, dict) and item.get("status") == "succeeded"
            ]
            return_paths: list[str] = []
            sharpe_paths: list[str] = []
            kline_paths: list[str] = []
            windows_subdir = report_dir / "windows"
            windows_subdir.mkdir(parents=True, exist_ok=True)
            for run in succeeded_runs:
                window_safe = _safe_window_label_for_filename(str(run.get("window_label") or "window"))
                symbol_safe = str(run.get("symbol") or "unknown").replace(".", "_").replace("/", "_")
                run_subdir = windows_subdir / f"{symbol_safe}.{window_safe}"
                run_subdir.mkdir(parents=True, exist_ok=True)
                for kind, renderer in (
                    ("return", _render_run_return_curve_svg),
                    ("sharpe", _render_run_sharpe_drawdown_svg),
                    ("kline", _render_run_kline_svg),
                ):
                    svg_path = run_subdir / f"{kind}.svg"
                    rel = _sidecar(f"windows/{symbol_safe}.{window_safe}/{kind}.svg")
                    _write_export_file(svg_path, renderer(run))
                    if kind == "return":
                        return_paths.append(rel)
                    elif kind == "sharpe":
                        sharpe_paths.append(rel)
                    else:
                        kline_paths.append(rel)
            if return_paths:
                artifact_paths["run_return_paths"] = return_paths
                artifact_paths["run_return_dir"] = _sidecar("windows")
            if sharpe_paths:
                artifact_paths["run_sharpe_paths"] = sharpe_paths
                artifact_paths["run_sharpe_dir"] = _sidecar("windows")
            if kline_paths:
                artifact_paths["run_kline_paths"] = kline_paths
                artifact_paths["run_kline_dir"] = _sidecar("windows")
            payload_for_render["artifact_paths"] = artifact_paths

    export_bytes = _render_pool_backtest_summary_export(payload_for_render, fmt=fmt)
    # export_path 现在是报告目录（不是文件），主报告写到 <dir>/index.<fmt>。
    main_report_path = report_dir / f"index.{fmt}"
    _write_export_file(main_report_path, export_bytes)
    return artifact_paths, export_bytes

def _sidecar_payload_path(payload_path: str, suffix: str) -> str:
    path = Path(payload_path)
    if path.suffix:
        return str(path.with_suffix(f".{suffix}")).replace(os.sep, "/")
    return f"{payload_path}.{suffix}"

def _augment_report_payload_for_cli_export(session, report_payload: dict[str, object]) -> dict[str, object]:
    """CLI 导出阶段补充 K 线快照，避免改动报告详情 API 契约。"""

    symbol = str(report_payload.get("symbol") or "").strip()
    interval = str(report_payload.get("interval") or "").strip()
    if not symbol or not interval:
        return dict(report_payload)
    try:
        snapshot = load_backtest_price_frame_from_database(session, symbol, interval)
        if snapshot is None or snapshot.frame.empty:
            return dict(report_payload)
        clipped, _ = _clip_price_frame_to_validation_window(
            snapshot.frame,
            validation_start=str(report_payload.get("validation_start") or report_payload.get("dataset_start") or ""),
            validation_end=str(report_payload.get("validation_end") or report_payload.get("dataset_end") or ""),
            lookback_days=None,
            interval=interval,
            backtest_mode="signal",
        )
        return {**dict(report_payload), "price_bars": _price_frame_to_bars(clipped)}
    except Exception as exc:
        logger.warning("CLI 报告导出补充 K 线失败: symbol={} interval={} error={}", symbol, interval, exc)
        return dict(report_payload)

def _strip_transient_report_ids(report_payload: dict[str, object]) -> dict[str, object]:
    """CLI 静态报告不暴露即将清理的临时 DB 记录编号。"""

    payload = dict(report_payload)
    payload["id"] = None
    payload["job_id"] = None
    artifacts = dict(payload.get("artifacts") or {})
    artifacts["storage_mode"] = "cli_static_html"
    artifacts.pop("export_record_id", None)
    payload["artifacts"] = artifacts
    return payload

def _price_frame_to_bars(frame: pd.DataFrame | None) -> list[dict[str, object]]:
    """把标准 OHLCV DataFrame 转成报告使用的 JSON 行。"""

    if frame is None or frame.empty:
        return []
    working = adjusted_ohlcv_frame(frame)
    if "Date" not in working.columns:
        working = working.reset_index().rename(columns={working.index.name or "index": "Date"})
    working["Date"] = pd.to_datetime(working["Date"], errors="coerce")
    rows: list[dict[str, object]] = []
    for row in iter_dataframe_records(working.dropna(subset=["Date"])):
        rows.append(
            {
                "bar_time": row.get("Date").isoformat(sep=" ") if hasattr(row.get("Date"), "isoformat") else str(row.get("Date") or ""),
                "open": _to_optional_float(row.get("Open")),
                "high": _to_optional_float(row.get("High")),
                "low": _to_optional_float(row.get("Low")),
                "close": _to_optional_float(row.get("Close")),
                "volume": _to_optional_float(row.get("Volume")),
            }
        )
    return rows

def _to_optional_float(value: object) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None

def _write_single_report_bundle(
    report_payload: dict[str, object],
    *,
    export_path: Path,
    payload_path: str,
    fmt: str,
    include_sidecars: bool = True,
) -> tuple[dict[str, str], bytes]:
    """写出单合约主报告；HTML 模式额外生成研究报告包附件。"""

    artifact_paths: dict[str, str] = {"summary": payload_path}
    payload_for_render = dict(report_payload)
    if fmt == "html" and include_sidecars:
        stem = export_path.with_suffix("")
        sidecars = {
            "kline_csv": (stem.with_name(f"{stem.name}.kline.csv"), _sidecar_payload_path(payload_path, "kline.csv"), render_report_kline_csv),
            "equity_csv": (stem.with_name(f"{stem.name}.equity.csv"), _sidecar_payload_path(payload_path, "equity.csv"), render_report_equity_csv),
            "drawdown_csv": (stem.with_name(f"{stem.name}.drawdown.csv"), _sidecar_payload_path(payload_path, "drawdown.csv"), render_report_drawdown_csv),
            "trades_csv": (stem.with_name(f"{stem.name}.trades.csv"), _sidecar_payload_path(payload_path, "trades.csv"), render_report_trades_csv),
            "events_csv": (stem.with_name(f"{stem.name}.events.csv"), _sidecar_payload_path(payload_path, "events.csv"), render_report_events_csv),
            "charts_svg": (stem.with_name(f"{stem.name}.charts.svg"), _sidecar_payload_path(payload_path, "charts.svg"), render_report_charts_svg),
        }
        artifact_paths.update({key: sidecar_payload for key, (_, sidecar_payload, _) in sidecars.items()})
        payload_for_render["artifact_paths"] = artifact_paths
        for _, (sidecar_path, _, renderer) in sidecars.items():
            _write_export_file(sidecar_path, renderer(payload_for_render))

    export_bytes = _render_report_export(payload_for_render, fmt=fmt)
    _write_export_file(export_path, export_bytes)
    return artifact_paths, export_bytes

def _export_backtest_report(session, item: TaskRunItem) -> None:
    job_payload = fetch_job(int(item.job_id or 0))
    if job_payload is None:
        update_task_run_item_progress(
            session,
            item,
            status="failed",
            progress_pct=100.0,
            stage_key="export_failed",
            stage_message=f"回测任务不存在：job_id={item.job_id}",
            error_message=f"回测任务不存在：job_id={item.job_id}",
        )
        return
    report_id = _resolve_report_id(job_payload)
    report_payload = fetch_report_detail(report_id)
    if report_payload is None:
        update_task_run_item_progress(
            session,
            item,
            status="failed",
            progress_pct=100.0,
            stage_key="export_failed",
            stage_message=f"报告不存在：report_id={report_id}",
            error_message=f"报告不存在：report_id={report_id}",
        )
        return
    report_payload = _augment_report_payload_for_cli_export(session, report_payload)
    export_config = _export_config_from_item(item)
    actual_path, payload_path = _resolve_export_target(report_id, export_config)
    artifact_paths, _ = _write_single_report_bundle(
        report_payload,
        export_path=actual_path,
        payload_path=payload_path,
        fmt=export_config.format,
    )
    _create_export_record(report_id=report_id, payload_path=payload_path, fmt=export_config.format)
    update_task_run_item_progress(
        session,
        item,
        status="succeeded",
        progress_pct=100.0,
        stage_key="succeeded",
        stage_message=f"报告已导出：{payload_path}",
        result_json={
            **dict(item.result_json or {}),
            "report_id": report_id,
            "export_path": payload_path,
            "export_paths": list(artifact_paths.values()),
            "artifact_paths": artifact_paths,
        },
        report_id=report_id,
        export_path=payload_path,
    )

def _resolve_report_id(job_payload: dict[str, object]) -> int:
    reports = job_payload.get("reports")
    if isinstance(reports, list) and reports:
        first = reports[0]
        if isinstance(first, dict) and first.get("id") is not None:
            return int(first["id"])
    report_id = job_payload.get("report_id")
    if report_id is not None:
        return int(report_id)
    raise RuntimeError(f"回测任务未产出报告：job_id={job_payload.get('id')}")

def _export_config_from_item(item: TaskRunItem) -> TaskExportConfig:
    raw = dict(item.config_json or {}).get("export")
    if not isinstance(raw, dict):
        return TaskExportConfig()
    return TaskExportConfig(format=str(raw.get("format") or "svg"), path=str(raw.get("path") or ""))

def _render_report_export(report_payload: dict[str, object], *, fmt: str) -> bytes:
    if fmt == "html":
        return render_report_html(report_payload)
    if fmt == "svg":
        return render_report_svg(report_payload)
    if fmt == "pdf":
        return render_report_pdf(report_payload)
    if fmt == "csv":
        return render_report_csv(report_payload)
    raise RuntimeError(f"不支持的导出格式：{fmt}")

def _write_export_file(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)

def _resolve_export_target(report_id: int, export: TaskExportConfig) -> tuple[Path, str]:
    default_payload_path = build_export_path(report_id, export.format)
    if not export.path:
        relative_path = Path(default_payload_path.replace("/", os.sep))
        return PROJECT_ROOT / relative_path, default_payload_path

    configured = Path(export.path).expanduser()
    if not configured.is_absolute():
        configured = (PROJECT_ROOT / configured).resolve()
    if configured.suffix:
        payload_path = str(configured)
        return configured, payload_path
    filename = Path(default_payload_path).name
    actual_path = configured / filename
    return actual_path, str(actual_path)

def _create_export_record(*, report_id: int, payload_path: str, fmt: str) -> None:
    principal_key = resolve_principal_key()
    with managed_session() as session:
        create_export_record(
            session,
            report_id=report_id,
            principal_key=principal_key,
            format=fmt,
            payload_path=payload_path,
            status="completed",
            requested_by="cli-task",
        )
        session.commit()
