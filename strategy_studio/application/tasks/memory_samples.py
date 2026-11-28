"""预加载与进程、线程样本计算；线程会话的唯一所有者。"""
from __future__ import annotations

from strategy_studio.application.tasks.backtest_results import (
    _extract_benchmark_summary_columns,
    _extract_signal_metrics,
)
from strategy_studio.application.tasks.report_exports import _price_frame_to_bars, _to_optional_float
import threading
import pandas as pd
from loguru import logger
from sqlalchemy import select
from strategy_studio.application.tasks.models import SymbolPoolSignalBacktestTaskConfig
from strategy_studio.application.tasks.progress import TaskProgress
from strategy_studio.domains.backtests.execution import _clip_price_frame_to_validation_window
from strategy_studio.domains.backtests.report_payload import _build_trade_rows, _to_jsonable
from strategy_studio.domains.signals.calculation import normalize_signal_parameters
from strategy_studio.domains.indicators.catalog import parameter_hash
from strategy_studio.core.dataframes import iter_dataframe_records
from strategy_studio.domains.signals.backtest import run_signal_event_backtest
from strategy_studio.persistence.models import (
    DataProvider,
    Instrument,
    MarketDataBar,
    MarketDataSeries,
    MarketDataSignalEvent,
)
from strategy_studio.persistence.session import managed_session

def _run_in_memory_sample(
    spec_dict: dict[str, object],
    window: dict[str, str],
    price_frames: dict[str, dict[str, object]],
    signal_events_by_symbol: dict[str, list[object]],
    *,
    interval: str,
    signal_key: str,
    parameters: dict[str, object],
    entry_event_types: list[str] | None,
    exit_event_types: list[str] | None,
    execution_config,
    lookback_days: int | None = None,
) -> dict[str, object]:
    """模块级 helper：进程池子进程真正执行的样本回测。"""

    symbol = str(spec_dict.get("symbol") or "").upper()
    name = str(spec_dict.get("name") or symbol)
    window_label = str(window["label"])
    try:
        price_snapshot = price_frames.get(symbol)
        if price_snapshot is None:
            return {
                "symbol": symbol,
                "name": name,
                "window_label": window_label,
                "validation_start": window["start"],
                "validation_end": window["end"],
                "status": "failed",
                "error_message": "数据库缺少该标的的 K 线",
                "report_id": None,
            }
        from strategy_studio.persistence.session import open_session

        session = open_session()
        try:
            preloaded_events = signal_events_by_symbol.get(symbol) or []
            clipped_frame, _ = _clip_price_frame_to_validation_window(
                price_snapshot["frame"],
                validation_start=window["start"],
                validation_end=window["end"],
                lookback_days=lookback_days,
                interval=interval,
                backtest_mode="signal",
            )
            signal_run = run_signal_event_backtest(
                session=session,
                price_frame=clipped_frame,
                series_id=price_snapshot["series_id"],
                symbol=symbol,
                interval=interval,
                signal_key=signal_key,
                signal_parameters=parameters,
                entry_event_types=entry_event_types or [],
                exit_event_types=exit_event_types or [],
                execution_config=execution_config,
                preloaded_events=preloaded_events,
            )
        finally:
            try:
                session.close()
            except Exception:
                pass
        from strategy_studio.domains.signals.benchmarks import run_all_benchmarks

        benchmarks = run_all_benchmarks(
            clipped_frame,
            execution_config=execution_config,
            benchmark_keys=execution_config.benchmarks,
        )
        metrics = _extract_signal_metrics(signal_run)
        # 把策略引擎原始 trades DataFrame 翻译成报告层可直接消费的 list-of-dict。
        # 渲染层根据 trades 画「每笔交易后回撤 vs 滚动夏普」双轴图 + K 线买卖点。
        trades_df = signal_run.get("trades")
        trades: list[dict[str, object]] = []
        if isinstance(trades_df, pd.DataFrame) and not trades_df.empty:
            synthetic_run_result = {
                "trades": trades_df,
                "equity_curve": signal_run.get("equity_curve"),
                "summary": dict(signal_run.get("summary") or {}),
            }
            for row in _build_trade_rows(synthetic_run_result):
                trades.append(_to_jsonable(row))
        return {
            "symbol": symbol,
            "name": name,
            "window_label": window_label,
            "validation_start": window["start"],
            "validation_end": window["end"],
            "status": "succeeded",
            "report_id": None,
            "equity_curve": _pool_equity_curve_payload_from_signal_run(signal_run),
            "price_bars": _price_frame_to_bars(clipped_frame),
            "trades": trades,
            "events": signal_run.get("events"),
            "benchmarks": benchmarks,
            **metrics,
            **_extract_benchmark_summary_columns(
                benchmarks,
                benchmark_keys=execution_config.benchmarks,
            ),
        }
    except Exception as exc:
        logger.warning(
            "内存通道样本执行失败: symbol={} window={} error={}",
            symbol,
            window_label,
            exc,
        )
        return {
            "symbol": symbol,
            "name": name,
            "window_label": window_label,
            "validation_start": window["start"],
            "validation_end": window["end"],
            "status": "failed",
            "error_message": str(exc)[:500],
            "report_id": None,
        }

_thread_local = threading.local()

def _get_thread_session():
    """按线程复用 Session；首次调用时建立，之后沿用。"""

    session = getattr(_thread_local, "session", None)
    if session is not None and session.is_active:
        return session
    from strategy_studio.persistence.session import open_session

    session = open_session()
    _thread_local.session = session
    return session

def _run_in_memory_sample_thread(
    spec_dict: dict[str, object],
    window: dict[str, str],
    price_frames: dict[str, dict[str, object]],
    signal_events_by_symbol: dict[str, list[object]],
    *,
    interval: str,
    signal_key: str,
    parameters: dict[str, object],
    entry_event_types: list[str] | None,
    exit_event_types: list[str] | None,
    execution_config,
    lookback_days: int | None = None,
    cancel_event: threading.Event | None = None,
) -> dict[str, object]:
    """线程版样本执行：复用同线程的 Session，省掉每样本 connect/close。"""

    symbol = str(spec_dict.get("symbol") or "").upper()
    name = str(spec_dict.get("name") or symbol)
    window_label = str(window["label"])
    if cancel_event is not None and cancel_event.is_set():
        # 取消已下达：直接返回 cancelled 占位，不再发起回测计算。
        return {
            "symbol": symbol,
            "name": name,
            "window_label": window_label,
            "validation_start": window["start"],
            "validation_end": window["end"],
            "status": "cancelled",
            "error_message": "用户取消，线程跳过回测。",
            "report_id": None,
        }
    try:
        price_snapshot = price_frames.get(symbol)
        if price_snapshot is None:
            return {
                "symbol": symbol,
                "name": name,
                "window_label": window_label,
                "validation_start": window["start"],
                "validation_end": window["end"],
                "status": "failed",
                "error_message": "数据库缺少该标的的 K 线",
                "report_id": None,
            }
        session = _get_thread_session()
        preloaded_events = signal_events_by_symbol.get(symbol) or []
        clipped_frame, _ = _clip_price_frame_to_validation_window(
            price_snapshot["frame"],
            validation_start=window["start"],
            validation_end=window["end"],
            lookback_days=lookback_days,
            interval=interval,
            backtest_mode="signal",
        )
        signal_run = run_signal_event_backtest(
            session=session,
            price_frame=clipped_frame,
            series_id=price_snapshot["series_id"],
            symbol=symbol,
            interval=interval,
            signal_key=signal_key,
            signal_parameters=parameters,
            entry_event_types=entry_event_types or [],
            exit_event_types=exit_event_types or [],
            execution_config=execution_config,
            preloaded_events=preloaded_events,
        )
        metrics = _extract_signal_metrics(signal_run)
        # K 线 OHLCV 与成交明细交给报告渲染层画 K 线 / 买卖点 / 双轴图。
        # 渲染层只在内存里用，写库前由 _runs_for_db_storage 剥离这两个字段。
        trades_df = signal_run.get("trades")
        trades: list[dict[str, object]] = []
        if isinstance(trades_df, pd.DataFrame) and not trades_df.empty:
            synthetic_run_result = {
                "trades": trades_df,
                "equity_curve": signal_run.get("equity_curve"),
                "summary": dict(signal_run.get("summary") or {}),
            }
            for row in _build_trade_rows(synthetic_run_result):
                trades.append(_to_jsonable(row))
        return {
            "symbol": symbol,
            "name": name,
            "window_label": window_label,
            "validation_start": window["start"],
            "validation_end": window["end"],
            "status": "succeeded",
            "report_id": None,
            "equity_curve": _pool_equity_curve_payload_from_signal_run(signal_run),
            "price_bars": _price_frame_to_bars(clipped_frame),
            "trades": trades,
            "events": signal_run.get("events"),
            **metrics,
        }
    except Exception as exc:
        logger.warning(
            "内存通道样本执行失败: symbol={} window={} error={}",
            symbol,
            window_label,
            exc,
        )
        return {
            "symbol": symbol,
            "name": name,
            "window_label": window_label,
            "validation_start": window["start"],
            "validation_end": window["end"],
            "status": "failed",
            "error_message": str(exc)[:500],
            "report_id": None,
        }

def _bulk_load_pool_data(
    task: SymbolPoolSignalBacktestTaskConfig,
    specs,
    *,
    progress: TaskProgress | None = None,
) -> tuple[dict[str, dict[str, object]], dict[str, list[object]], list[str]]:
    """一次性把整个合约池的 K 线 + 信号事件加载到内存。

    返回：

    - ``price_frames``：``{symbol_upper: {"frame": DataFrame, "series_id": int, "source_label": str}}``；
    - ``signal_events_by_symbol``：``{symbol_upper: [MarketDataSignalEvent, ...]}``；
    - ``missing_symbols``：库内没有 K 线的 symbol，便于在汇总里提示。
    """

    symbols = [str(spec.symbol).upper() for spec in specs]
    if not symbols:
        return {}, {}, []

    price_frames: dict[str, dict[str, object]] = {}
    missing_symbols: list[str] = []
    bar_count = 0

    # === 一次性批量取 K 线 ===
    with managed_session() as session:
        rows = session.execute(
            select(
                MarketDataBar.bar_time,
                MarketDataBar.open,
                MarketDataBar.high,
                MarketDataBar.low,
                MarketDataBar.close,
                MarketDataBar.adj_close,
                MarketDataBar.volume,
                Instrument.symbol,
                MarketDataSeries.id,
                MarketDataSeries.interval,
                MarketDataSeries.adjustment_kind,
                DataProvider.provider_key,
            )
            .join(MarketDataSeries, MarketDataBar.series_id == MarketDataSeries.id)
            .join(Instrument, MarketDataSeries.instrument_id == Instrument.id)
            .join(DataProvider, MarketDataSeries.provider_id == DataProvider.id)
            .where(DataProvider.provider_key == "yahoo")
            .where(MarketDataSeries.interval == task.interval)
            .where(MarketDataSeries.adjustment_kind == "raw")
            .where(MarketDataSeries.is_active.is_(True))
            .where(Instrument.symbol.in_(symbols))
            .order_by(Instrument.symbol, MarketDataBar.bar_time)
        ).all()

    grouped: dict[str, list[tuple]] = {}
    series_meta: dict[str, dict[str, object]] = {}
    for row in rows:
        symbol_upper = str(row.symbol).upper()
        grouped.setdefault(symbol_upper, []).append(row)
        series_meta[symbol_upper] = {
            "series_id": int(row.id),
            "interval": str(row.interval),
            "adjustment_kind": str(row.adjustment_kind or "raw"),
            "provider_key": str(row.provider_key or "yahoo"),
        }

    for symbol in symbols:
        records = grouped.get(symbol)
        if not records:
            missing_symbols.append(symbol)
            continue
        import pandas as pd

        frame = pd.DataFrame(
            [
                {
                    "Date": row.bar_time,
                    "Open": row.open,
                    "High": row.high,
                    "Low": row.low,
                    "Close": row.close,
                    "AdjClose": row.adj_close if row.adj_close is not None else row.close,
                    "Volume": row.volume,
                }
                for row in records
            ]
        )
        if frame.empty:
            missing_symbols.append(symbol)
            continue
        frame["Date"] = pd.to_datetime(frame["Date"])
        frame = frame.sort_values("Date").set_index("Date")
        meta = series_meta[symbol]
        price_frames[symbol] = {
            "frame": frame,
            "series_id": int(meta["series_id"]),
            "interval": str(meta["interval"]),
            "adjustment_kind": str(meta["adjustment_kind"]),
            "provider_key": str(meta["provider_key"]),
            "source_label": (
                "database://market_data_series/"
                f"{meta['provider_key']}/{symbol}/{meta['interval']}/{meta['adjustment_kind']}"
            ),
        }
        bar_count += len(frame)

    if progress is not None:
        progress.print(
            f"合约池 K 线加载完成: pool={task.symbol_pool} 覆盖 {len(price_frames)}/"
            f"{len(symbols)} 个标的，共 {bar_count} 条 K 线"
        )

    # === 一次性批量取信号事件 ===
    parameters = normalize_signal_parameters(task.signal_key, dict(task.signal_parameters or {}))
    stable_hash = parameter_hash(parameters)
    series_ids = [int(meta["series_id"]) for meta in series_meta.values() if "series_id" in meta]
    signal_events_by_symbol: dict[str, list[object]] = {symbol: [] for symbol in price_frames}
    if series_ids:
        with managed_session() as session:
            event_rows = session.execute(
                select(
                    MarketDataSignalEvent.bar_time,
                    MarketDataSignalEvent.event_type,
                    MarketDataSignalEvent.label,
                    MarketDataSignalEvent.price,
                    MarketDataSeries.id,
                    Instrument.symbol,
                )
                .join(MarketDataSeries, MarketDataSignalEvent.series_id == MarketDataSeries.id)
                .join(Instrument, MarketDataSeries.instrument_id == Instrument.id)
                .where(MarketDataSeries.id.in_(series_ids))
                .where(MarketDataSignalEvent.signal_key == task.signal_key)
                .where(MarketDataSignalEvent.parameter_hash == stable_hash)
                .order_by(MarketDataSeries.id, MarketDataSignalEvent.bar_time)
            ).all()
        series_to_symbol = {int(meta["series_id"]): symbol for symbol, meta in series_meta.items() if "series_id" in meta}
        for row in event_rows:
            symbol = series_to_symbol.get(int(row.id))
            if not symbol:
                continue
            signal_events_by_symbol.setdefault(symbol, []).append(row)

    if progress is not None:
        event_total = sum(len(items) for items in signal_events_by_symbol.values())
        progress.print(
            f"合约池信号事件加载完成: pool={task.symbol_pool} 共 {event_total} 条事件，"
            f"signal_key={task.signal_key} parameter_hash={stable_hash}"
        )

    return price_frames, signal_events_by_symbol, missing_symbols

def _pool_equity_curve_payload_from_signal_run(signal_run: dict[str, object]) -> list[dict[str, object]]:
    """把 ``signal_event`` 引擎输出的 equity_curve DataFrame 拍平成 list-of-dict。

    额外带出 ``return_pct``（相对 ``TotalCapital`` 的累计百分比）和
    ``drawdown_pct``（窗口内最大回撤百分比），便于下游 per-window 报告
    与 SVG 渲染直接复用，不再回算。
    """

    curve = signal_run.get("equity_curve")
    if not isinstance(curve, pd.DataFrame) or curve.empty:
        return []
    summary = dict(signal_run.get("summary") or {})
    total_capital_raw = _to_optional_float(summary.get("TotalCapital"))
    total_capital = total_capital_raw if total_capital_raw and total_capital_raw > 0 else None
    working = curve.copy().reset_index()
    if working.columns[0] != "curve_time":
        working.rename(columns={working.columns[0]: "curve_time"}, inplace=True)
    rows: list[dict[str, object]] = []
    first_equity: float | None = None
    for row in iter_dataframe_records(working):
        equity = _to_optional_float(row.get("Equity") or row.get("equity"))
        if equity is None or equity <= 0:
            continue
        if first_equity is None:
            first_equity = equity
        curve_time = row.get("curve_time")
        drawdown_fraction = _to_optional_float(row.get("DrawdownPct") or row.get("drawdown_pct"))
        return_pct = (
            round((equity / total_capital - 1.0) * 100, 4)
            if total_capital is not None
            else None
        )
        drawdown_pct = (
            round(drawdown_fraction * 100, 4)
            if drawdown_fraction is not None
            else None
        )
        rows.append(
            {
                "curve_time": curve_time.isoformat(sep=" ")[:10] if hasattr(curve_time, "isoformat") else str(curve_time or "")[:10],
                "equity": equity,
                "normalized_equity": equity / first_equity if first_equity else None,
                "return_pct": return_pct,
                "drawdown_pct": drawdown_pct,
            }
        )
    return rows
