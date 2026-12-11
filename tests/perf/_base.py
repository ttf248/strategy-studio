"""性能测试基类与统一 helper。

提供：

- :class:`_PerfBase`：所有 perf 用例的父类。每个用例首部
  :func:`unittest.skipUnless` 串接 :data:`PERF_ENABLED`，默认下放
  ``python -m unittest discover -s tests`` 全 SKIP；
- :func:`assertPerfUnder`：把 ``baseline_p95_seconds`` / ``measured_p95_seconds``
  / ``tolerance_factor`` / ``data_size`` / ``cprof_dump`` 一次性打到
  AssertionError，方便 review / 复现；
- :func:`percentile`：对单维时间数组计算 P50 / P95 / 平均值 / 极值；
- :func:`dump_cprofile`：失败时落 ``.prof`` 到 ``outputs/perf/<date>/``。

本轮不附任何具体用例；后续性能优化任务按方法 A（service）/ B（CLI）/ C（HTTP）
逐个补 ``test_perf_*.py``。基线 JSON 走 ``tests/perf/baselines/``。
"""

from __future__ import annotations

import cProfile
import datetime as _dt
import json
import math
import os
import pathlib
import time
import unittest
from collections.abc import Callable, Iterable, Sequence


PERF_OUTPUT_ROOT = pathlib.Path("outputs") / "perf"


def percentile(samples: Sequence[float], pct: float) -> float:
    """线性插值的百分位（pct ∈ [0, 100]）。空序列返回 0.0。"""
    if not samples:
        return 0.0
    ordered = sorted(samples)
    rank = (pct / 100.0) * (len(ordered) - 1)
    lo = math.floor(rank)
    hi = math.ceil(rank)
    if lo == hi:
        return ordered[int(rank)]
    fraction = rank - lo
    return ordered[lo] + (ordered[hi] - ordered[lo]) * fraction


def summarize(samples: Sequence[float]) -> dict[str, float]:
    """返回 ``min/p50/p95/max/mean`` 的浮点字典。空序列全为 0.0。"""
    if not samples:
        return {"min": 0.0, "p50": 0.0, "p95": 0.0, "max": 0.0, "mean": 0.0}
    return {
        "min": min(samples),
        "p50": percentile(samples, 50.0),
        "p95": percentile(samples, 95.0),
        "max": max(samples),
        "mean": sum(samples) / len(samples),
    }


def dump_cprofile(callable_: Callable[[], object], output_path: pathlib.Path) -> object:
    """用 ``cProfile`` 跑一次 ``callable_``，把 prof 落到 ``output_path`` 后返回结果。"""
    profiler = cProfile.Profile()
    profiler.enable()
    try:
        return callable_()
    finally:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        profiler.dump_stats(str(output_path))
        profiler.disable()


def assertPerfUnder(
    test_case: unittest.TestCase,
    *,
    name: str,
    measured: Sequence[float],
    baseline_seconds: float,
    tolerance_factor: float,
    data_size: dict[str, object] | None = None,
    baseline_path: pathlib.Path | None = None,
    prof_path: pathlib.Path | None = None,
) -> None:
    """统一格式的 perf 断言：P95 < baseline × tolerance_factor，否则抛 AssertionError。

    :param test_case: ``self``，让 ``assertEqual`` 仍走 unittest 框架，附带调用栈。
    :param name: 用例名（写到错误消息里）。
    :param measured: 时延数组（秒）。
    :param baseline_seconds: 基线 P95（秒）。
    :param tolerance_factor: 容差倍数，例如 1.30 即允许 +30%。
    :param data_size: 数据量描述，会拼到错误消息里。
    :param baseline_path: 基线 JSON 路径，便于 review 时定位文件。
    :param prof_path: 失败时的 cProfile dump 文件位置（仅消息提示）。
    """
    summary = summarize(measured)
    ceiling = baseline_seconds * tolerance_factor
    data_size_repr = json.dumps(data_size or {}, sort_keys=True, ensure_ascii=False)
    baseline_repr = str(baseline_path) if baseline_path else "<未指定>"
    prof_repr = str(prof_path) if prof_path else "<未生成>"
    measured_p95 = summary["p95"]
    if measured_p95 <= ceiling:
        return
    test_case.fail(
        f"\nperf:: {name} 超出基线"
        f"\n  baseline.p95_seconds        = {baseline_seconds:.3f}"
        f"  (ceiling {ceiling:.3f}, tolerance_factor={tolerance_factor:.2f})"
        f"\n  measured.p95_seconds        = {measured_p95:.3f}"
        f"\n  measured.mean_seconds       = {summary['mean']:.3f}"
        f"\n  measured.min_seconds        = {summary['min']:.3f}"
        f"\n  measured.max_seconds        = {summary['max']:.3f}"
        f"\n  measured.p50_seconds        = {summary['p50']:.3f}"
        f"\n  iterations                  = {len(measured)}"
        f"\n  data_size                   = {data_size_repr}"
        f"\n  baseline_json               = {baseline_repr}"
        f"\n  cprof_dump                  = {prof_repr}",
    )


def today_dir() -> pathlib.Path:
    """``outputs/perf/<YYYY-MM-DD>/``，自动创建。"""
    stamp = _dt.datetime.now().strftime("%Y-%m-%d")
    target = PERF_OUTPUT_ROOT / stamp
    target.mkdir(parents=True, exist_ok=True)
    return target


def perf_output_subdir(name: str) -> pathlib.Path:
    """``outputs/perf/<date>/<name>/``，自动创建。"""
    target = today_dir() / name
    target.mkdir(parents=True, exist_ok=True)
    return target


__all__ = [
    "PERF_OUTPUT_ROOT",
    "assertPerfUnder",
    "dump_cprofile",
    "percentile",
    "perf_output_subdir",
    "summarize",
    "today_dir",
]


class _PerfBase(unittest.TestCase):
    """所有 perf 用例的父类（占位，本轮不附具体用例）。

    后续写 ``test_perf_*.py`` 时统一继承本类：

        from tests.perf._base import _PerfBase, assertPerfUnder
        from tests.runtime_config import enabled

        PERF_ENABLED = enabled("perf")

        @unittest.skipUnless(PERF_ENABLED, "需要 tests/test-runtime.local.yaml 启用 perf.enabled 才跑。")
        class XxxPerfTests(_PerfBase):
            def test_xxx(self) -> None:
                ...
    """
