"""回测用例：薄包装 ``strategy_studio.domains.backtests.service`` 的领域函数。

把"同步数据库行情 → 提交回测任务 → 同步执行 → 回读 job"这条链路聚到
一个函数里，让 CLI 与未来的脚本/平台后端都能调用同一份入参规范化逻辑，
而不必各自重新拼装 ``BacktestRequest``。
"""

from __future__ import annotations

from typing import Any

from strategy_studio.core.parallelism import resolve_jobs
from strategy_studio.core.strategy.registry import strategy_display_name
from strategy_studio.core.symbols import SymbolSpec
from strategy_studio.domains.backtests.service import (
    BacktestRequest,
    bulk_cancel_backtests as _domain_bulk_cancel_backtests,
)
from strategy_studio.domains.backtests.service import (
    bulk_retry_backtests as _domain_bulk_retry_backtests,
)
from strategy_studio.domains.backtests.service import (
    cancel_backtest as _domain_cancel_backtest,
)
from strategy_studio.domains.backtests.service import (
    delete_backtest_job_record as _domain_delete_backtest_job_record,
)
from strategy_studio.domains.backtests.service import (
    delete_backtest_jobs as _domain_delete_backtest_jobs,
)
from strategy_studio.domains.backtests.service import fetch_backtest_summary as _domain_fetch_backtest_summary
from strategy_studio.domains.backtests.execution import execute_next_job
from strategy_studio.domains.backtests.service import (
    fetch_job as _domain_fetch_job,
)
from strategy_studio.domains.backtests.service import (
    fetch_jobs as _domain_fetch_jobs,
)
from strategy_studio.domains.backtests.service import (
    retry_backtest as _domain_retry_backtest,
)
from strategy_studio.domains.backtests.service import (
    submit_backtest as _domain_submit_backtest,
)
from strategy_studio.domains.backtests.service import (
    submit_market_backtest as _domain_submit_market_backtest,
)
from strategy_studio.domains.market_data.adapters.yahoo import is_intraday_interval
from strategy_studio.domains.market_data.sync import sync_market_data


__all__ = [
    "run_and_submit_database_backtest",
    "submit_database_backtest_per_symbol",
    "submit_market_backtest_exp",
    "bulk_retry_backtests",
    "bulk_cancel_backtests",
    "delete_backtest_jobs",
    "fetch_job",
    "fetch_jobs",
    "fetch_backtest_summary",
    "retry_backtest",
    "cancel_backtest",
    "delete_backtest_job_record",
    "submit_backtest",
    "submit_market_backtest",
]


def _normalize_jobs(jobs: int | str) -> int:
    """与 CLI 兼容旧入口保持同一份 ``--jobs`` 规范化逻辑。"""

    return resolve_jobs(jobs)


def run_and_submit_database_backtest(
    *,
    symbol: str,
    interval: str,
    strategy_kind: str,
    validation_start: str,
    validation_end: str | None,
    lookback_days: int,
    validation_ratio: float,
    execution_profile: str,
    commission_bps: float,
    slippage_bps: float,
    max_position_ratio: float,
    stop_loss_pct: float,
    cooldown_bars: int,
    benchmark: str,
    left_side_policy: str,
    force_exit_loss_pct: float,
    jobs: int | str,
    period: str | None = None,
    proxy: str | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """同步数据库行情 + 提单 + 同步执行 + 回读 job。

    返回 ``(sync_result, job_payload)``。handler 自行负责把这两份 dict 折
    叠成 stdout 行 / 退出码。

    所有参数都是 keyword-only，避免与 CLI 多余位置参数混淆；symbol 统一
    大写；日线场景（``is_intraday_interval(interval) == False``）下不传
    period，避免下游误用分钟窗口。
    """

    intraday_mode = is_intraday_interval(interval)
    sync_result = sync_market_data(
        symbol=symbol.upper(),
        interval=interval,
        proxy=proxy,
        period=period if intraday_mode else None,
    )

    request = BacktestRequest(
        symbol=symbol.upper(),
        interval=interval,
        strategy_kind=strategy_kind,
        validation_start=validation_start,
        validation_end=validation_end,
        lookback_days=lookback_days,
        validation_ratio=validation_ratio,
        execution_profile=execution_profile,
        commission_bps=commission_bps,
        slippage_bps=slippage_bps,
        max_position_ratio=max_position_ratio,
        stop_loss_pct=stop_loss_pct,
        cooldown_bars=cooldown_bars,
        benchmark=benchmark,
        left_side_policy=left_side_policy,
        force_exit_loss_pct=force_exit_loss_pct,
        jobs=_normalize_jobs(jobs),
    )
    submit_result = _domain_submit_backtest(request)
    job_id = int(submit_result["job_id"])
    execute_next_job(preferred_job_id=job_id)
    payload = _domain_fetch_job(job_id)
    if payload is None:
        raise RuntimeError(f"数据库回测任务提交后无法读取详情: job_id={job_id}")
    return sync_result, payload


def _build_row_dict(
    symbol: str,
    spec: SymbolSpec,
    interval: str,
    strategy_kind: str,
    sync_result: dict[str, Any] | None,
    job_payload: dict[str, Any] | None,
    error_message: str = "",
) -> dict[str, object]:
    """把单个标的的回测结果折叠成 ``handle_batch`` 使用的行 dict。"""

    return {
        "Symbol": symbol,
        "Name": spec.name,
        "Category": spec.category,
        "Status": (job_payload.get("status") if job_payload else "failed") or "failed",
        "Interval": interval,
        "Strategy": strategy_display_name(strategy_kind),
        "JobId": int(job_payload["id"]) if job_payload and job_payload.get("id") is not None else "",
        "ReportIds": ",".join(
            str(item["id"])
            for item in ((job_payload or {}).get("reports") or [])
            if isinstance(item, dict) and "id" in item
        ),
        "SyncRunId": int(sync_result["run_id"]) if sync_result and sync_result.get("run_id") is not None else "",
        "Error": error_message,
    }


def submit_database_backtest_per_symbol(
    *,
    symbols: list[str],
    specs_by_symbol: dict[str, SymbolSpec],
    strategy_kind: str,
    interval: str,
    download: bool,
    validation_start: str,
    validation_end: str | None,
    lookback_days: int,
    validation_ratio: float,
    execution_profile: str,
    commission_bps: float,
    slippage_bps: float,
    max_position_ratio: float,
    stop_loss_pct: float,
    cooldown_bars: int,
    benchmark: str,
    left_side_policy: str,
    force_exit_loss_pct: float,
    jobs: int | str,
    period: str | None = None,
    proxy: str | None = None,
) -> list[dict[str, object]]:
    """对 ``symbols`` 中每个标的跑一次回测，返回 ``handle_batch`` 风格的行 dict 列表。

    - 失败不抛错，而是把信息折叠进行的 ``Status='failed'`` 与 ``Error`` 字段；
    - ``download=True`` 时 use_case 内部仍走同一条 ``run_and_submit_database_backtest``，
      由它在 intraday 场景下读取 period；
    - handler 层通过 :func:`format_database_backtest_batch_row_lines` 直接序列化输出。
    """

    rows: list[dict[str, object]] = []
    for symbol in symbols:
        spec = specs_by_symbol[symbol]
        try:
            _sync_result, job_payload = run_and_submit_database_backtest(
                symbol=symbol,
                interval=interval,
                strategy_kind=strategy_kind,
                validation_start=validation_start,
                validation_end=validation_end,
                lookback_days=lookback_days,
                validation_ratio=validation_ratio,
                execution_profile=execution_profile,
                commission_bps=commission_bps,
                slippage_bps=slippage_bps,
                max_position_ratio=max_position_ratio,
                stop_loss_pct=stop_loss_pct,
                cooldown_bars=cooldown_bars,
                benchmark=benchmark,
                left_side_policy=left_side_policy,
                force_exit_loss_pct=force_exit_loss_pct,
                jobs=jobs,
                period=period if download else None,
                proxy=proxy,
            )
        except Exception as exc:
            rows.append(
                _build_row_dict(
                    symbol=symbol,
                    spec=spec,
                    interval=interval,
                    strategy_kind=strategy_kind,
                    sync_result=None,
                    job_payload=None,
                    error_message=str(exc),
                )
            )
            continue
        rows.append(
            _build_row_dict(
                symbol=symbol,
                spec=spec,
                interval=interval,
                strategy_kind=strategy_kind,
                sync_result=None,
                job_payload=job_payload,
            )
        )
    return rows


def submit_market_backtest_exp(
    *,
    market_code: str | None,
    symbol_set: str | None,
    interval: str,
    strategy_kind: str,
    max_symbols: int | None,
    validation_start: str,
    validation_end: str | None,
    lookback_days: int,
    validation_ratio: float,
    execution_profile: str,
    commission_bps: float,
    slippage_bps: float,
    max_position_ratio: float,
    stop_loss_pct: float,
    cooldown_bars: int,
    benchmark: str,
    left_side_policy: str,
    force_exit_loss_pct: float,
    jobs: int | str,
) -> dict[str, object]:
    """把 :func:`strategy_studio.domains.backtests.service.submit_market_backtest`
    包成 use_case：所有入参 keyword-only；`jobs` 走 :func:`resolve_jobs` 归一化。

    不做状态保留，纯薄包装：handler 与将来的后端 worker 共享同一份入参
    规范化，避免 CLI 直接调 domains 时签名漂移。
    """

    return _domain_submit_market_backtest(
        market_code=market_code,
        symbol_set=symbol_set,
        interval=interval,
        strategy_kind=strategy_kind,
        max_symbols=max_symbols,
        validation_start=validation_start,
        validation_end=validation_end,
        lookback_days=lookback_days,
        validation_ratio=validation_ratio,
        execution_profile=execution_profile,
        commission_bps=commission_bps,
        slippage_bps=slippage_bps,
        max_position_ratio=max_position_ratio,
        stop_loss_pct=stop_loss_pct,
        cooldown_bars=cooldown_bars,
        benchmark=benchmark,
        left_side_policy=left_side_policy,
        force_exit_loss_pct=force_exit_loss_pct,
        jobs=resolve_jobs(jobs),
    )


# --- 批量操作 -------------------------------------------------------


def bulk_retry_backtests(*, job_ids: list[int]) -> dict[str, object]:
    """对一组任务逐个重试，返回 ``{"results": [...]}`` 聚合字典。

    薄包装 ``domains.backtests.service.bulk_retry_backtests``；API/CLI
    都通过本入口触发，便于统一 keyword-only 契约。
    """

    return _domain_bulk_retry_backtests(job_ids)


def bulk_cancel_backtests(*, job_ids: list[int]) -> dict[str, object]:
    """对一组任务逐个取消，返回 ``{"results": [...]}`` 聚合字典。"""

    return _domain_bulk_cancel_backtests(job_ids)


def delete_backtest_jobs(
    *,
    job_ids: list[int],
    force: bool = False,
    delete_all: bool = False,
) -> dict[str, object]:
    """批量删除任务；支持 ``delete_all=True`` 一键清空。"""

    return _domain_delete_backtest_jobs(job_ids, force=force, delete_all=delete_all)


# --- 只读 -----------------------------------------------------------


def fetch_job(*, job_id: int) -> dict[str, object] | None:
    """按 job_id 读取一条任务；不存在返回 ``None``。"""

    return _domain_fetch_job(job_id)


def fetch_jobs(*, limit: int = 100) -> list[dict[str, object]]:
    """读取最近 ``limit`` 条任务，按 ``id`` 倒序。"""

    return _domain_fetch_jobs(limit)


def fetch_backtest_summary() -> dict[str, object]:
    """读取任务库 / 报告库的总览摘要（首页 KPI 用）。"""

    return _domain_fetch_backtest_summary()


# --- 单条写 --------------------------------------------------------


def retry_backtest(*, job_id: int) -> dict[str, object]:
    """重试一条任务；返回 ``{"job_id", "queued_job_id", ...}``。"""

    return _domain_retry_backtest(job_id)


def cancel_backtest(*, job_id: int) -> dict[str, object]:
    """取消一条任务；返回 ``{"status", "job_id", ...}``。"""

    return _domain_cancel_backtest(job_id)


def delete_backtest_job_record(*, job_id: int, force: bool = False) -> dict[str, object]:
    """物理删除一条任务记录；``force=True`` 可删除运行中的任务。"""

    return _domain_delete_backtest_job_record(job_id, force=force)


def submit_backtest(*, request: BacktestRequest) -> dict[str, object]:
    """提交一条回测任务，返回 ``{"job_id", "status"}``。"""

    return _domain_submit_backtest(request)


def submit_market_backtest(**kwargs) -> dict[str, object]:
    """市场级回测实验批次提交：薄包装 ``domains.backtests.service.submit_market_backtest``。

    domain 函数签名 keyword-only 且参数多达 22 项，这里用 ``**kwargs``
    透传，避免与新增字段脱节；调用方应在路由层把
    ``MarketBacktestRequestModel.model_dump()`` 拍平后传入。
    CLI / 任务调用方应改用 :func:`submit_market_backtest_exp`，后者用
    market_code / symbol_set 等显式字段 + ``resolve_jobs`` 规范化。
    """

    return _domain_submit_market_backtest(**kwargs)

