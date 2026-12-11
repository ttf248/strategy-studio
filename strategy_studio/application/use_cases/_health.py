"""use_case 健康检查：枚举只读模块 + 验证每个函数签名。

供 CLI ``platform list-read-use-cases --health`` 与将来可能的运维端点共用。
不触达 DB / 网络，仅做 import + signature 校验。
"""

from __future__ import annotations

import importlib
import inspect
from types import ModuleType



def health_check() -> dict[str, object]:
    """返回每个只读 use_case 模块的健康状态。"""

    from strategy_studio.application.use_cases._registry import list_read_use_case_modules

    rows: list[dict[str, object]] = []
    failed = 0
    for module in list_read_use_case_modules():
        module_name = module.__name__.rsplit(".", 1)[-1]
        status = "ok"
        exported: list[str] = []
        error: str | None = None
        try:
            reloaded = importlib.reload(module)
        except Exception as exc:  # pragma: no cover - 自检失败
            status = "failed"
            error = repr(exc)
            failed += 1
            reloaded = module
        else:
            exported = list(getattr(reloaded, "__all__", ()) or ())
            for name in exported:
                func = getattr(reloaded, name, None)
                if not callable(func):
                    status = "failed"
                    error = f"{name} 不可调用"
                    failed += 1
                    break
                sig = inspect.signature(func)
                for param in sig.parameters.values():
                    if param.kind not in (
                        inspect.Parameter.KEYWORD_ONLY,
                        inspect.Parameter.POSITIONAL_OR_KEYWORD,
                    ):
                        status = "failed"
                        error = (
                            f"{name} 的参数 {param.name} 不是 keyword/positional-or-keyword"
                        )
                        failed += 1
                        break
        rows.append(
            {
                "module": module_name,
                "status": status,
                "function_count": len(exported),
                "functions": exported,
                "error": error,
            }
        )
    return {
        "total": len(rows),
        "failed": failed,
        "status": "ok" if failed == 0 else "failed",
        "modules": rows,
    }


__all__ = ["health_check"]