"""API 异常 → HTTPException 转换器。

把 ``api/routes/*.py`` 里反复出现的 ``try/except ValueError -> 400 /
RuntimeError -> 502`` 模式集中到一处，便于：

- 路由函数更短，专注业务；
- 新增异常类型映射时只改一处；
- 单测守护映射表（见 ``tests/Web接口契约/test_api_http_errors.py``）。
"""

from __future__ import annotations

from fastapi import HTTPException


# 异常类 → HTTP 状态码的默认映射；调用方也可显式 status_code 覆盖。
_DEFAULT_STATUS_CODE_BY_EXC: dict[type[BaseException], int] = {
    ValueError: 400,
    PermissionError: 403,
    LookupError: 404,
    RuntimeError: 502,
    NotImplementedError: 501,
}


def raise_http_from_exception(
    exc: BaseException,
    *,
    status_code: int | None = None,
) -> None:
    """根据 exc 类型映射到 HTTPException 抛出。

    - ``status_code`` 显式传入时优先使用；
    - 否则按 ``_DEFAULT_STATUS_CODE_BY_EXC`` 查表；
    - 未命中映射时落到 500。
    """

    if status_code is None:
        status_code = _DEFAULT_STATUS_CODE_BY_EXC.get(type(exc), 500)
    raise HTTPException(status_code=status_code, detail=str(exc)) from exc


__all__ = ["raise_http_from_exception"]