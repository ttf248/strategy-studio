"""股票池定投后台研究接口。"""
from datetime import date
from typing import Literal
from fastapi import APIRouter, HTTPException, Query
from pydantic import Field, model_validator
from strategy_studio.api.schemas import DcaPlanParametersModel
from strategy_studio.application.use_cases import dca_pools as service
from strategy_studio.domains.dca.errors import JobActiveError
from strategy_studio.domains.dca.engine import DcaSettings

router = APIRouter(prefix="/api/dca-pools/jobs", tags=["股票池定投"])
Strategy = Literal["fixed", "alipay", "alipay_change", "danjuan"]
Mode = Literal["history", "rolling"]


class PoolRequest(DcaPlanParametersModel):
    pool_key: str = Field(min_length=1, max_length=128)
    mode: Mode
    investment_mode: Literal["amount"] = "amount"
    base_amount: int = Field(default=1000, ge=1, le=1_000_000_000, strict=True)
    start_date: date | None = None
    end_date: date | None = None

    @model_validator(mode="after")
    def dates(self):
        if self.mode == "history":
            if not self.start_date or not self.end_date or self.start_date > self.end_date or self.end_date > date.today():
                raise ValueError("请选择有效的历史起止日期，截止日期不能晚于今天。")
        elif self.start_date or self.end_date:
            raise ValueError("滚动胜率使用全历史，不接受起止日期。")
        normalized = DcaSettings(start_date=self.start_date or date.today(), end_date=self.end_date or date.today(),
            **self.model_dump(exclude={"pool_key", "mode", "start_date", "end_date"}))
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
        parameters.pop("start_date")
        parameters.pop("end_date")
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
def results(job_id: str, strategy: Strategy = "fixed", months: int = Query(24, ge=13, le=1200),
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
