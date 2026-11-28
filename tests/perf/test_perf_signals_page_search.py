"""Signals 页面 search 接口的真实数据库性能回归。"""

from __future__ import annotations

import json
import time
import unittest
from pathlib import Path

from tests.perf._base import _PerfBase, dump_cprofile, perf_output_subdir, summarize
from tests.runtime_config import enabled, section


PERF_ENABLED = enabled("perf")
_DEFAULT_WINDOWS = (60, 365, 1825, 3650)


def _query_windows() -> tuple[int, ...]:
    configured = section("perf").get("signals_page_query_windows_days", _DEFAULT_WINDOWS)
    if not isinstance(configured, list):
        return _DEFAULT_WINDOWS
    windows = tuple(sorted({max(1, min(int(days), 3650)) for days in configured}))
    return windows or _DEFAULT_WINDOWS


@unittest.skipUnless(PERF_ENABLED, "需要 tests/test-runtime.local.yaml 启用 perf.enabled 才跑。")
class SignalsPageSearchPerfTests(_PerfBase):
    """覆盖短、中、长查询窗口；默认直连本机 PostgreSQL。"""

    @classmethod
    def setUpClass(cls) -> None:
        from strategy_studio.core.runtime_config import load_and_activate_default_runtime_config

        load_and_activate_default_runtime_config(None)

    def test_search_windows_keep_result_contract_and_emit_timings(self) -> None:
        from strategy_studio.domains.signals.query_api import fetch_signal_segment_search
        from strategy_studio.domains.signals.query_cache import invalidate_recent_segments_dataset_cache

        config = section("perf")
        iterations = max(1, int(config.get("signals_page_iterations", 1)))
        max_p95_by_days = dict(config.get("signals_page_max_p95_seconds_by_days") or {})
        output_dir = perf_output_subdir("signals-page-search")
        measured: dict[str, dict[str, object]] = {}
        for days in _query_windows():
            samples: list[float] = []
            payload: dict[str, object] = {}
            for _ in range(iterations):
                # 量冷缓存精确路径，避免 TTL 掩盖长窗口的真实扫描成本。
                invalidate_recent_segments_dataset_cache()
                started = time.perf_counter()
                payload = fetch_signal_segment_search({"days": days, "page": 1, "page_size": 16})
                samples.append(time.perf_counter() - started)

            self.assertEqual(payload["days"], days)
            self.assertLessEqual(len(payload["items"]), 16)
            self.assertEqual(payload["count"], payload["total"])
            self.assertIn("summary", payload)
            self.assertIn("top_symbols", payload)
            max_p95 = max_p95_by_days.get(str(days), max_p95_by_days.get(days))
            if max_p95 is not None:
                self.assertLessEqual(
                    summarize(samples)["p95"],
                    float(max_p95),
                    f"Signals search {days} 天窗口超过配置的 P95 上限 {max_p95}s",
                )
            measured[str(days)] = {
                "samples_seconds": samples,
                "summary_seconds": summarize(samples),
                "total": payload["total"],
                "top_symbols": len(payload["top_symbols"]),
            }

        profile_path = output_dir / "longest-window.prof"
        longest_window = max(_query_windows())
        invalidate_recent_segments_dataset_cache()
        dump_cprofile(
            lambda: fetch_signal_segment_search({"days": longest_window, "page": 1, "page_size": 16}),
            profile_path,
        )
        report_path = output_dir / "result.json"
        report_path.write_text(
            json.dumps(
                {
                    "query_windows_days": list(_query_windows()),
                    "iterations": iterations,
                    "measurements": measured,
                    "profile": str(profile_path),
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        print(f"\nSignals search perf report: {Path(report_path)}")
