"""异步回测服务。"""

from __future__ import annotations

from strategy_studio.domains.backtests.job_runtime import _serialize_runtime, _set_job_runtime

from strategy_studio.domains.reports.summary_cache import (
    _get_cached,
    _set_cached,
    invalidate_summary_cache,
)



from loguru import logger

from strategy_studio.persistence.session import managed_session
from strategy_studio.persistence.repositories.backtests import count_queued_jobs_ahead, create_backtest_job, delete_backtest_job, delete_report, get_backtest_job, get_backtest_queue_positions, get_report, get_report_summary, mark_job_cancel_requested, mark_job_cancelled, list_backtest_jobs, stream_backtest_jobs_for_summary
from strategy_studio.domains.dashboard.page_summary import summarize_backtest_jobs
from strategy_studio.domains.backtests.requests import (
    BacktestRequest,
    validate_backtest_interval as _validate_backtest_interval,
)
from strategy_studio.domains.templates.service import resolve_backtest_request_payload


ACTIVE_BACKTEST_STATUSES = frozenset({"queued", "running", "cancel_requested"})


def _job_payload(request: BacktestRequest) -> dict[str, object]:
    with managed_session() as session:
        return resolve_backtest_request_payload(request, session=session)


def enqueue_backtest_request(session, request: BacktestRequest):
    if request.interval is not None:
        _validate_backtest_interval(request.interval)
    payload = resolve_backtest_request_payload(request, session=session)
    payload["interval"] = _validate_backtest_interval(str(payload.get("interval") or "1d"))
    job = create_backtest_job(session, payload)
    _set_job_runtime(
        session,
        job,
        stage_key="queued",
        message="任务已提交，等待进入执行队列。",
        progress_pct=0.0,
        requested_parallelism=int(job.request_payload_json.get("jobs") or 1),
    )
    return job


def submit_backtest(request: BacktestRequest) -> dict[str, object]:
    if request.interval is not None:
        _validate_backtest_interval(request.interval)
    with managed_session() as session:
        job = enqueue_backtest_request(session, request)
        session.commit()
        # 在 session 关闭前取出主键和状态，避免 detached 实例触发 lazy load
        job_id = job.id
        job_status = job.status
    invalidate_summary_cache()
    return {"job_id": job_id, "status": job_status}


def submit_market_backtest(
    *,
    market_code: str | None = None,
    symbol_set: str | None = None,
    interval: str = "1d",
    backtest_mode: str = "strategy",
    strategy_kind: str = "grid",
    signal_key: str | None = None,
    signal_parameters: dict[str, object] | None = None,
    entry_event_types: list[str] | None = None,
    exit_event_types: list[str] | None = None,
    max_symbols: int = 50,
    # 以下参数透传到每个 BacktestRequest
    validation_start: str | None = None,
    validation_end: str | None = None,
    lookback_days: int | None = None,
    validation_ratio: float | None = None,
    execution_profile: str | None = None,
    commission_bps: float | None = None,
    slippage_bps: float | None = None,
    max_position_ratio: float | None = None,
    stop_loss_pct: float | None = None,
    cooldown_bars: int | None = None,
    benchmark: str | None = None,
    left_side_policy: str | None = None,
    force_exit_loss_pct: float | None = None,
    jobs: int | None = None,
    template_id: int | None = None,
) -> dict[str, object]:
    """按市场或标的池批量提交回测，创建一个实验批次。

    优先使用 ``symbol_set``（数据库标的池）；若未指定则从
    ``market_data_market_universe`` 表按 ``market_code`` 读取已缓存的合约清单。
    每个标的创建一个实验子任务（run），整体复用 ``submit_strategy_experiment``
    写入 ``strategy_experiments`` 表，由 Worker 异步并行执行。

    ``max_symbols`` 限制单批标的数量，防止误操作触发大量回测。
    """
    from strategy_studio.domains.backtests.experiments import (
        StrategyExperimentRunRequest,
        submit_strategy_experiment,
    )
    from strategy_studio.persistence.session import managed_session
    from strategy_studio.persistence.repositories.symbol_pools import list_symbol_pool_keys, list_symbol_pool_members_as_specs

    # --- 解析标的列表 ---
    symbols: list[str] = []
    experiment_name = ""

    if symbol_set:
        normalized_set = symbol_set.strip()
        with managed_session() as session:
            specs = list_symbol_pool_members_as_specs(session, normalized_set)
            available_keys = list_symbol_pool_keys(session)
        if not specs:
            raise ValueError(f"未知标的池：{symbol_set}，可选 {available_keys}")
        symbols = [s.symbol.upper() for s in specs]
        experiment_name = f"标的池批量回测-{normalized_set}"
    elif market_code:
        from strategy_studio.domains.market_data.universe_service import list_market_universe_entries

        normalized_market = market_code.strip().upper()
        entries = list_market_universe_entries(normalized_market, limit=max_symbols)
        if not entries:
            raise ValueError(
                f"市场 {normalized_market} 暂无缓存合约，请先执行 market-universe-refresh 拉取码表。"
            )
        symbols = [str(e["symbol"]).upper() for e in entries]
        experiment_name = f"市场批量回测-{normalized_market}"
    else:
        raise ValueError("必须指定 market_code 或 symbol_set。")

    # 去重并截断
    symbols = list(dict.fromkeys(symbols))
    if len(symbols) > max_symbols:
        logger.warning(
            "批量回测标的数 {} 超过上限 {}，截断为前 {} 个。",
            len(symbols),
            max_symbols,
            max_symbols,
        )
        symbols = symbols[:max_symbols]

    _validate_backtest_interval(interval)

    normalized_mode = str(backtest_mode or "strategy").strip().lower()
    if normalized_mode not in {"strategy", "signal"}:
        raise ValueError("backtest_mode 必须是 strategy 或 signal。")
    if normalized_mode == "signal" and not str(signal_key or "").strip():
        raise ValueError("信号批量回测必须指定 signal_key。")

    # --- 构建实验子任务请求 ---
    run_requests: list[StrategyExperimentRunRequest] = []
    for sym in symbols:
        run_requests.append(
            StrategyExperimentRunRequest(
                symbol=sym,
                interval=interval,
                backtest_mode=normalized_mode,
                strategy_kind="signal_event" if normalized_mode == "signal" else strategy_kind,
                signal_key=signal_key if normalized_mode == "signal" else None,
                signal_parameters=signal_parameters if normalized_mode == "signal" else None,
                entry_event_types=entry_event_types if normalized_mode == "signal" else None,
                exit_event_types=exit_event_types if normalized_mode == "signal" else None,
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
                template_id=template_id,
            )
        )

    logger.info(
        "市场批量回测提交：market={} symbol_set={} mode={} input={} interval={} symbols={}",
        market_code,
        symbol_set,
        normalized_mode,
        signal_key if normalized_mode == "signal" else strategy_kind,
        interval,
        len(run_requests),
    )

    input_key = str(signal_key or "") if normalized_mode == "signal" else strategy_kind
    mode_label = "信号" if normalized_mode == "signal" else "策略"
    result = submit_strategy_experiment(
        experiment_name=f"{experiment_name}-{mode_label}",
        run_requests=run_requests,
        description=f"市场={market_code or symbol_set} {mode_label}={input_key} 周期={interval} 标的数={len(symbols)}",
        requested_by="market_backtest",
        tags=[market_code or symbol_set or "", normalized_mode, input_key, interval],
        config={
            "market_code": market_code or "",
            "symbol_pool_key": symbol_set or "",
            "backtest_mode": normalized_mode,
            "input_key": input_key,
            "interval": interval,
            "symbol_count": len(symbols),
        },
        experiment_kind="symbol_pool" if symbol_set else "market_batch",
        symbol_pool_key=symbol_set or "",
        is_library_visible=True,
    )

    invalidate_summary_cache()
    return result



def _rerun_terminal_job(job_id: int) -> int | None:
    """把已终态（failed / cancelled）的任务重置为 queued。

    终态任务共享同一套"重跑"语义：保留原 job_id 的时间线，仅把状态机拨回 queued，
    避免出现"重跑 cancelled 实际是 no-op"的体验断层（参见 issue: 焦点任务 #254 卡在 cancelled）。
    进行中状态（queued / running / cancel_requested / succeeded）一律不动。
    """

    with managed_session() as session:
        job = get_backtest_job(session, job_id)
        if job is None:
            return None
        if job.status not in {"failed", "cancelled"}:
            return job.id
        job.status = "queued"
        job.progress_pct = 0.0
        job.started_at = None
        job.completed_at = None
        job.error_message = ""
        _set_job_runtime(
            session,
            job,
            stage_key="queued",
            message="任务已重新入队，等待 worker 再次执行。",
            progress_pct=0.0,
            requested_parallelism=int(job.request_payload_json.get("jobs") or 1),
        )
        session.commit()
    return job_id


def retry_backtest(job_id: int) -> dict[str, object]:
    queued_job_id = _rerun_terminal_job(job_id)
    return {"job_id": job_id, "queued_job_id": queued_job_id}


def cancel_backtest(job_id: int) -> dict[str, object]:
    with managed_session() as session:
        job = get_backtest_job(session, job_id)
        if job is None:
            return {"job_id": job_id, "status": "not_found", "changed": False}
        task_logger = logger.bind(job_id=job_id, job_kind="backtest")
        if job.status == "queued":
            mark_job_cancelled(session, job)
            _set_job_runtime(
                session,
                job,
                stage_key="cancelled",
                message="任务已从队列中移除，不会再继续执行。",
                progress_pct=100.0,
            )
            session.commit()
            task_logger.info("回测任务在排队阶段被取消")
            return {"job_id": job_id, "status": "cancelled", "changed": True}
        if job.status == "running":
            mark_job_cancel_requested(session, job)
            _set_job_runtime(
                session,
                job,
                stage_key="cancel_requested",
                message="已经收到取消请求，当前任务会在安全检查点尽快停下。",
                progress_pct=job.progress_pct,
            )
            session.commit()
            task_logger.info("回测任务收到取消请求")
            return {"job_id": job_id, "status": "cancel_requested", "changed": True}
        return {"job_id": job_id, "status": job.status, "changed": False}


def _delete_job_with_policy(session, job, *, force: bool) -> dict[str, object]:
    if job.status in ACTIVE_BACKTEST_STATUSES and not force:
        return {
            "job_id": job.id,
            "deleted": False,
            "deleted_report_count": 0,
            "status": "active",
            "forced": False,
        }
    deleted_report_count = delete_backtest_job(session, job)
    return {
        "job_id": job.id,
        "deleted": True,
        "deleted_report_count": deleted_report_count,
        "status": "deleted",
        "forced": bool(force and job.status in ACTIVE_BACKTEST_STATUSES),
    }


def bulk_retry_backtests(job_ids: list[int]) -> dict[str, object]:
    results = [retry_backtest(job_id) for job_id in job_ids]
    return {"results": results}


def bulk_cancel_backtests(job_ids: list[int]) -> dict[str, object]:
    results = [cancel_backtest(job_id) for job_id in job_ids]
    return {"results": results}


def _serialize_backtest_job(job, *, queue_position: int | None) -> dict[str, object]:
    """序列化任务列表行，保持首页、壳层和任务页字段口径一致。"""

    return {
        "id": job.id,
        "status": job.status,
        "job_type": job.job_type,
        "request_payload": job.request_payload_json,
        "progress_pct": job.progress_pct,
        "runtime_details": _serialize_runtime(job, queue_position=queue_position),
        "submitted_at": job.submitted_at.isoformat(sep=" "),
        "started_at": job.started_at.isoformat(sep=" ") if job.started_at else "",
        "completed_at": job.completed_at.isoformat(sep=" ") if job.completed_at else "",
        "error_message": job.error_message,
        "reports": [
            {
                "id": report.id,
                "report_name": report.report_name,
                "strategy_kind": report.strategy_kind,
                "backtest_mode": getattr(report, "backtest_mode", "strategy"),
                "signal_key": getattr(report, "signal_key", ""),
                "interval": report.interval,
            }
            for report in job.reports
        ],
    }


def serialize_backtest_job(job, session) -> dict[str, object]:
    """单任务详情按当前队列独立计算位置。"""

    position = count_queued_jobs_ahead(session, job) + 1 if job.status == "queued" else None
    return _serialize_backtest_job(job, queue_position=position)


def serialize_backtest_jobs(jobs, session) -> list[dict[str, object]]:
    """列表及快照共享一次队列读取，不逐任务查询位置。"""

    positions = get_backtest_queue_positions(session, jobs)
    return [_serialize_backtest_job(job, queue_position=positions.get(job.id)) for job in jobs]



def fetch_jobs(limit: int = 100) -> list[dict[str, object]]:
    with managed_session() as session:
        jobs = list_backtest_jobs(session, limit=limit)
        return serialize_backtest_jobs(jobs, session)


# 摘要 TTL 缓存：避免前端频繁轮询时每次都全表扫描 + O(N) 序列化。


def fetch_backtest_summary() -> dict[str, object]:
    """返回回测任务顶部摘要，供页面首屏统一展示。

    子任务 2 优化：旧实现走 ``list_backtest_jobs(limit=None)`` 全表加载 +
    ``serialize_backtest_job`` 全量序列化（含 selectinload reports），在任务量
    增长后会成为 N+1 抓取的瓶颈。改为单次 ``stream_backtest_jobs_for_summary``
    轻量投影，仅拉 status / job_type / JSONB 关键字段，避免 reports 关系触发的
    额外查询。
    """
    cached = _get_cached("backtest_summary")
    if cached is not None:
        return cached  # type: ignore[return-value]
    with managed_session() as session:
        jobs = stream_backtest_jobs_for_summary(session)
    result = summarize_backtest_jobs(jobs)
    _set_cached("backtest_summary", result)
    return result


def fetch_job(job_id: int) -> dict[str, object] | None:
    with managed_session() as session:
        job = get_backtest_job(session, job_id)
        if job is None:
            return None
        return serialize_backtest_job(job, session)










def delete_backtest_job_record(job_id: int, *, force: bool = False) -> dict[str, object]:
    """删除回测任务；force=True 时允许直接清除活跃/卡死任务。"""

    with managed_session() as session:
        job = get_backtest_job(session, job_id)
        if job is None:
            return {
                "job_id": job_id,
                "deleted": False,
                "deleted_report_count": 0,
                "status": "not_found",
                "forced": False,
            }
        result = _delete_job_with_policy(session, job, force=force)
        if not result["deleted"]:
            return result
        session.commit()
    invalidate_summary_cache()
    return result


def delete_backtest_jobs(job_ids: list[int], *, force: bool = False, delete_all: bool = False) -> dict[str, object]:
    """批量删除任务；可按指定列表删除，也可一键清空全部。"""

    with managed_session() as session:
        jobs = list_backtest_jobs(session, limit=None)
        job_map = {job.id: job for job in jobs}
        normalized_job_ids = sorted({int(job_id) for job_id in job_ids if int(job_id) > 0}, reverse=True)
        target_job_ids = [job.id for job in jobs] if delete_all else normalized_job_ids
        results: list[dict[str, object]] = []
        deleted_count = 0
        deleted_report_count = 0

        for job_id in target_job_ids:
            job = job_map.get(job_id)
            if job is None:
                results.append(
                    {
                        "job_id": job_id,
                        "deleted": False,
                        "deleted_report_count": 0,
                        "status": "not_found",
                        "forced": False,
                    }
                )
                continue
            result = _delete_job_with_policy(session, job, force=force)
            results.append(result)
            if result["deleted"]:
                deleted_count += 1
                deleted_report_count += int(result["deleted_report_count"])

        if deleted_count > 0:
            session.commit()
            invalidate_summary_cache()

        status = "deleted" if results and all(item["deleted"] for item in results) else "partial"
        if not results:
            status = "empty"
        return {
            "requested_count": len(target_job_ids),
            "deleted_count": deleted_count,
            "deleted_report_count": deleted_report_count,
            "force": force,
            "delete_all": delete_all,
            "status": status,
            "results": results,
        }


