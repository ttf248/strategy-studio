"""单标的与股票池定投路由。"""

from __future__ import annotations

from datetime import date
from typing import Literal
from urllib.parse import urlsplit
from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator
from strategy_studio.api.schemas import (
    DcaOpeningFieldsMixin,
    DcaPlanParametersModel,
    DcaComparisonRequestModel,
    DcaDetailsRequestModel,
    DcaRollingContextModel,
    DcaRollingRunModel,
)
from strategy_studio.application.use_cases import dca_pools as service
from strategy_studio.application.use_cases.dca_portfolio import run_portfolio_dca_backtest
from strategy_studio.application.use_cases.dca_holding_review import (
    run_holding_review,
    run_holding_review_curve,
)
from strategy_studio.core.runtime_config import get_runtime_config, resolve_runtime_relative_path
from strategy_studio.domains.dca.errors import JobActiveError
from strategy_studio.domains.dca.engine import DcaOpeningInput, DcaSettings
from strategy_studio.domains.dca.portfolio import PortfolioDcaSettings, RebalanceMode
import json
import logging
from starlette.responses import Response, StreamingResponse
from starlette.types import Receive, Scope, Send
from strategy_studio.api._http_errors import raise_http_from_exception
from strategy_studio.application.use_cases.smart_dca import (
    get_dca_comparison,
    get_dca_details,
    get_dca_mode_comparison,
)
from strategy_studio.application.use_cases.dca_rolling import get_dca_rolling_context, stream_dca_rolling


router = APIRouter(prefix="/api/dca-pools/jobs", tags=["股票池定投"])
market_router = APIRouter(tags=["股票池定投"])
portfolio_router = APIRouter(prefix="/api/dca-pools", tags=["股票池定投"])
Strategy = Literal["fixed", "alipay", "alipay_change", "danjuan"]
Mode = Literal["history", "rolling"]
_POOL_EXTRA_FIELDS = {"pool_key", "mode", "start_date", "end_date", "start_step",
                      "opening_amount", "opening_return_pct", "opening_cost", "opening_units"}


class PoolRequest(DcaPlanParametersModel, DcaOpeningFieldsMixin):
    pool_key: str = Field(min_length=1, max_length=128)
    mode: Mode
    investment_mode: Literal["amount", "ideal_amount", "quantity"] = "amount"
    base_amount: int | None = Field(default=1000, ge=1, le=1_000_000_000, strict=True)
    start_date: date | None = None
    end_date: date | None = None
    start_step: Literal["daily", "weekly"] = "daily"

    @model_validator(mode="after")
    def dates(self):
        if self.investment_mode != "quantity" and self.base_amount is None:
            raise ValueError("金额模式下请填写每期基准金额。")
        if self.mode == "history":
            if not self.start_date or not self.end_date or self.start_date > self.end_date or self.end_date > date.today():
                raise ValueError("请选择有效的历史起止日期，截止日期不能晚于今天。")
        elif self.start_date or self.end_date:
            raise ValueError("滚动回测使用全历史，不接受起止日期。")
        normalized = DcaSettings(start_date=self.start_date or date.today(), end_date=self.end_date or date.today(),
            **self.model_dump(exclude=_POOL_EXTRA_FIELDS))
        self.reference_symbol = normalized.reference_symbol
        self.weekdays = list(normalized.weekdays)
        return self


def invoke(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except JobActiveError as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("", status_code=201)
def create(request: PoolRequest):
    parameters = request.model_dump(mode="json", exclude={"pool_key", "mode"})
    if request.mode == "rolling":
        parameters.pop("start_date", None)
        parameters.pop("end_date", None)
    else:
        parameters.pop("start_step", None)
    for key in ("opening_amount", "opening_return_pct", "opening_cost", "opening_units"):
        if parameters.get(key) is None:
            parameters.pop(key, None)
    return invoke(service.create_job, request.pool_key, request.mode, parameters)


@router.get("")
def listing(mode: Mode = "history"):
    return {"items": service.list_jobs(mode)}


@router.get("/{job_id}")
def get(job_id: str):
    return invoke(service.get_job, job_id)


@router.delete("/{job_id}")
def delete(job_id: str):
    return invoke(service.delete_job, job_id)


@router.get("/{job_id}/results")
def results(job_id: str, strategy: Strategy = "fixed", months: int = Query(24, ge=3, le=1200),
            page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100), query: str = "",
            currency: str = "", status: str = "", sort: str | None = None, descending: bool = True):
    return invoke(service.results, job_id, strategy, months, page, page_size, query, currency, status, sort, descending)


@router.get("/{job_id}/items/{symbol}")
def detail(job_id: str, symbol: str, strategy: Strategy = "fixed"):
    return invoke(service.detail, job_id, symbol, strategy)


@router.post("/{job_id}/cancel")
def cancel(job_id: str):
    return invoke(service.cancel_job, job_id)


@router.post("/{job_id}/retry")
def retry(job_id: str):
    return invoke(service.retry_job, job_id)


class PortfolioAllocationItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    symbol: str = Field(min_length=1, max_length=80)
    weight: float = Field(gt=0, le=10000, allow_inf_nan=False)


class PortfolioBacktestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    allocations: list[PortfolioAllocationItem] = Field(min_length=2, max_length=10)
    start_date: date
    end_date: date
    base_amount: float = Field(default=3000.0, ge=1, le=1_000_000_000, allow_inf_nan=False)
    frequency: Literal["weekly", "monthly"] = "monthly"
    weekdays: list[Literal[1, 2, 3, 4, 5, 6, 7]] = Field(default_factory=lambda: [3], min_length=1, max_length=7)
    month_day: int = Field(default=1, ge=1, le=31, strict=True)
    rebalance_mode: RebalanceMode = "quarterly"
    rebalance_drift_pct: float = Field(default=5.0, ge=0.5, le=50, allow_inf_nan=False)
    reinvest_dividends: bool = True
    fee_rate_bps: float = Field(default=0.0, ge=0, le=1000, allow_inf_nan=False)
    slippage_bps: float = Field(default=0.0, ge=0, le=1000, allow_inf_nan=False)
    risk_free_rate_pct: float = Field(default=0.0, ge=0, le=20, allow_inf_nan=False)

    @model_validator(mode="after")
    def check_dates_and_symbols(self):
        if self.start_date > self.end_date or self.end_date > date.today():
            raise ValueError("请选择有效的组合回测起止日期，截止日期不能晚于今天。")
        symbols = [a.symbol.strip().upper() for a in self.allocations]
        if len(set(symbols)) != len(symbols):
            raise ValueError("组合内不能包含重复标的。")
        return self


@portfolio_router.post("/portfolio-backtest")
def portfolio_backtest(request: PortfolioBacktestRequest):
    settings = PortfolioDcaSettings(
        start_date=request.start_date,
        end_date=request.end_date,
        base_amount=request.base_amount,
        frequency=request.frequency,
        weekdays=tuple(sorted(set(request.weekdays))),
        month_day=request.month_day,
        rebalance_mode=request.rebalance_mode,
        rebalance_drift_pct=request.rebalance_drift_pct,
        reinvest_dividends=request.reinvest_dividends,
        fee_rate_bps=request.fee_rate_bps,
        slippage_bps=request.slippage_bps,
        risk_free_rate_pct=request.risk_free_rate_pct,
    )
    return invoke(
        run_portfolio_dca_backtest,
        allocations=[(a.symbol, a.weight) for a in request.allocations],
        settings=settings,
    )


def _local_review_directory(request: Request, response: Response):
    config = get_runtime_config()
    loopback = {"127.0.0.1", "::1", "localhost"}
    origin = request.headers.get("origin")
    forwarded_host = request.headers.get("x-forwarded-host")
    if (config.api.host not in loopback or config.frontend.host not in loopback
            or not request.client or request.client.host not in loopback
            or request.url.hostname not in loopback
            or origin and urlsplit(origin).hostname not in loopback
            or forwarded_host and urlsplit(f"//{forwarded_host}").hostname not in loopback
            or request.headers.get("sec-fetch-site") == "cross-site"):
        raise HTTPException(403, "持仓定投复盘仅支持本机访问。")
    if not config.dca_ledger_dir:
        raise HTTPException(404, "本机运行配置尚未设置 dca_ledger_dir（数据台账目录）。")
    response.headers["Cache-Control"] = "private, no-store"
    return resolve_runtime_relative_path(config.dca_ledger_dir)


@portfolio_router.get("/holding-review")
def holding_review(request: Request, response: Response,
                   horizon: int = Query(18, ge=12, le=60),
                   fee_bps: int = Query(0, ge=0, le=100)):
    return invoke(run_holding_review, _local_review_directory(request, response), horizon=horizon, fee_bps=fee_bps)


@portfolio_router.get("/holding-review/curve")
def holding_review_curve(request: Request, response: Response, start_date: date,
                         alternative: Literal["monthly", "split"],
                         horizon: int = Query(18, ge=12, le=60), fee_bps: int = Query(0, ge=0, le=100),
                         symbol: str | None = Query(None, min_length=1, max_length=32)):
    return invoke(run_holding_review_curve, _local_review_directory(request, response),
                  start_date=start_date, horizon=horizon, fee_bps=fee_bps, alternative=alternative, symbol=symbol)


_OPENING_FIELDS = {"opening_amount", "opening_return_pct", "opening_cost", "opening_units"}


@market_router.post("/api/market-data/dca-rolling-context")
def post_dca_rolling_context(request: DcaRollingContextModel) -> dict[str, object]:
    try:
        return get_dca_rolling_context(**request.model_dump())
    except ValueError as exc:
        raise_http_from_exception(exc)


@market_router.post("/api/market-data/dca-rolling")
def post_dca_rolling(request: DcaRollingRunModel) -> StreamingResponse:
    try:
        events = stream_dca_rolling(**request.model_dump())
    except ValueError as exc:
        raise_http_from_exception(exc)

    def chunks():
        try:
            for event in events:
                yield json.dumps(event, ensure_ascii=False, allow_nan=False) + "\n"
        except ValueError as exc:
            yield json.dumps({"type": "error", "message": str(exc)}, ensure_ascii=False) + "\n"
        except Exception:
            logging.exception("定投滚动研究失败")
            yield json.dumps({"type": "error", "message": "研究计算失败，请重试或检查服务日志。"}, ensure_ascii=False) + "\n"
        finally:
            events.close()

    class RollingResponse(StreamingResponse):
        async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
            try:
                await super().__call__(scope, receive, send)
            finally:
                events.close()

    return RollingResponse(chunks(), media_type="application/x-ndjson",
        headers={"Cache-Control": "no-store, no-transform", "X-Accel-Buffering": "no"})


@market_router.post("/api/market-data/dca-comparison")
def post_dca_comparison(request: DcaComparisonRequestModel) -> dict[str, object]:
    try:
        settings = DcaSettings(**request.model_dump(exclude={"symbol", "include_curves", *_OPENING_FIELDS}))
        return get_dca_comparison(symbol=request.symbol, settings=settings, include_curves=request.include_curves,
                                  opening_input=_extract_opening_input(request))
    except ValueError as exc:
        raise_http_from_exception(exc)


@market_router.post("/api/market-data/dca-mode-comparison")
def post_dca_mode_comparison(request: DcaComparisonRequestModel) -> dict[str, object]:
    try:
        settings = DcaSettings(**{**request.model_dump(exclude={"symbol", "include_curves", *_OPENING_FIELDS}), "investment_mode": "amount"})
        return get_dca_mode_comparison(symbol=request.symbol, settings=settings, opening_input=_extract_opening_input(request))
    except ValueError as exc:
        raise_http_from_exception(exc)


@market_router.post("/api/market-data/dca-details")
def post_dca_details(request: DcaDetailsRequestModel) -> dict[str, object]:
    try:
        settings = DcaSettings(**request.model_dump(exclude={"symbol", "strategy", "include_curves", *_OPENING_FIELDS}))
        return get_dca_details(symbol=request.symbol, settings=settings, strategy=request.strategy,
                               opening_input=_extract_opening_input(request))
    except ValueError as exc:
        raise_http_from_exception(exc)


def _extract_opening_input(request) -> DcaOpeningInput | None:
    if request.opening_amount is not None:
        return DcaOpeningInput(holding_amount=request.opening_amount, holding_return_pct=request.opening_return_pct)
    if request.opening_cost is not None:
        return DcaOpeningInput(cost=request.opening_cost, units=request.opening_units)
    return None


def get_routers() -> tuple[APIRouter, ...]:
    return router, portfolio_router, market_router
