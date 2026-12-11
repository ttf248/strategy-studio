from __future__ import annotations

'公共并行度参数解析。'

import os

def resolve_jobs(value: str | int) -> int:
    """解析单标的寻参的并行进程数。

    - 整数：clamp 到 >= 1；
    - 字符串 ``"auto"``：使用 ``os.cpu_count() - 1``，下限 1；
    - 其余字符串：``int(value)``，<=0 报错。
    """

    if isinstance(value, int):
        return max(1, value)
    if value == "auto":
        return max(1, (os.cpu_count() or 2) - 1)
    parsed = int(value)
    if parsed <= 0:
        raise ValueError("--jobs 必须是正整数或 auto。")
    return parsed
