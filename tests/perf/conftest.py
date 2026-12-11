"""性能测试 pytest 入口的最小 conftest。

仅在 ``tests/perf/`` 范围内生效，pytest 运行器会自然忽略根目录
``unittest discover`` 主路径。本轮不附具体用例；如有 Day-N 后续任务
要用 ``pytest -m perf`` 触发，可在这里扩展 fixture 与 marker。
"""

from __future__ import annotations

# 占位文件：保留是为后续 pytest runner 提前铺路。当前 CI 走
# ``python -m unittest discover -s tests``，perf 默认通过
# ``tests/test-runtime.{example,ci}.yaml`` 的 ``perf.enabled=false`` 全部 SKIP，
# 不需 pytest 配置介入。

import pytest


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """为所有 perf 用例默认打 ``perf`` marker，便于 ``pytest -m 'not perf'`` 排除。"""
    perf_marker = pytest.mark.perf
    for item in items:
        if "perf" not in item.keywords and item.fspath is not None and "tests/perf/" in str(item.fspath):
            item.keywords["perf"] = perf_marker
