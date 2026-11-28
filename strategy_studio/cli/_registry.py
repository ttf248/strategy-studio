"""CLI 命令注册中心。

``cli/main.py`` 之前在 main 函数内 hard-code 了一个
``handlers = {...}`` 字典，二十多个 handler 名字列在文件尾部；新增命令
需要碰 main 末尾逻辑，跟核心解析逻辑耦合。

本模块提供：

- ``register_handler(name, fn)``：把 ``name -> callable`` 注册进全局表；
- ``get_handler(name)``：从全局表取 handler，未注册时抛 ``KeyError``；
- ``list_handlers()``：返回当前已注册 ``(name, fn)`` 的列表；
- ``reset_handlers()``：仅供单测调用，把全局表清空。
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any


Handler = Callable[[Any], int]

_handlers: dict[str, Handler] = {}


def register_handler(name: str, fn: Handler) -> None:
    """注册 CLI handler；同名覆盖由调用方负责。"""

    _handlers[name] = fn


def get_handler(name: str) -> Handler:
    """按名取 handler；未注册抛 KeyError。"""

    return _handlers[name]


def list_handlers() -> list[tuple[str, Handler]]:
    """返回当前已注册 ``(name, fn)`` 列表，按 name 排序。"""

    return sorted(_handlers.items())


def reset_handlers() -> None:
    """清空注册表；仅供单测。"""

    _handlers.clear()


__all__ = [
    "register_handler",
    "get_handler",
    "list_handlers",
    "reset_handlers",
]