from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import requests

# 旧版本在测试末尾会用 ``DELETE /api/backtests/{id}`` 清理刚创建的回归任务。
# 本次调整统一要求单元测试不得删除数据（共用开发库），因此跳过清理；测试
# job 与 report 会作为历史数据保留在开发库。

from tests.runtime_config import enabled, resolve_config_path, section


REPO_ROOT = Path(__file__).resolve().parents[2]
RUNTIME_E2E_CONFIG = section("runtime_e2e")
RUN_RUNTIME_E2E = enabled("runtime_e2e")


def _parse_cli_result(stdout: str) -> tuple[int, list[int]]:
    """从 CLI 标准输出中提取任务号和报告号，确保文案仍可用于自动化验收。"""

    match = re.search(r"job_id=(\d+)\s+report_ids=([0-9,]+|none)", stdout)
    if match is None:
        raise AssertionError(f"未能从 CLI 输出中解析 job_id / report_ids。\nstdout:\n{stdout}")
    job_id = int(match.group(1))
    report_text = match.group(2)
    report_ids = [] if report_text == "none" else [int(item) for item in report_text.split(",") if item]
    return job_id, report_ids


def _build_local_api_session() -> requests.Session:
    """访问本机 API 时显式绕过系统代理，避免 `127.0.0.1` 请求被错误转发到外部代理。"""

    session = requests.Session()
    session.trust_env = False
    return session


def _write_runtime_e2e_configs(base_runtime_config: Path, *, symbol: str, interval: str, strategy: str) -> tuple[Path, Path]:
    """生成联机 E2E 专用公共运行时 YAML 与 task YAML。"""

    try:
        import yaml
    except ModuleNotFoundError as exc:
        raise RuntimeError("读取测试运行配置需要安装 PyYAML。") from exc

    base_payload = yaml.safe_load(base_runtime_config.read_text(encoding="utf-8")) or {}
    if not isinstance(base_payload, dict):
        raise AssertionError(f"运行配置顶层必须是对象：{base_runtime_config}")

    temp_dir = Path(tempfile.mkdtemp(prefix="strategy-runtime-e2e-"))
    task_config = temp_dir / "runtime-e2e-task.yaml"
    runtime_config = temp_dir / "runtime-e2e-base.yaml"
    task_payload = {
        "version": 1,
        "market_data_runtime": {
            "download_intervals": [interval],
            "period_by_interval": {interval: ""},
            "derivative": {
                "indicator_keys": [],
                "signal_keys": [],
                "include_short_segments": False,
            },
        },
        "tasks": [
            {
                "kind": "signal_backtest",
                "name": "Runtime E2E 单合约回归",
                "symbol": symbol,
                "interval": interval,
                "strategy_kind": strategy,
                "in_memory": False,
                "export": {"format": "html", "path": "outputs/cli-reports/runtime-e2e"},
            }
        ],
    }
    base_payload["cli"] = {
        "max_processes": 1,
        "poll_interval_seconds": 1,
    }
    task_config.write_text(yaml.safe_dump(task_payload, allow_unicode=True, sort_keys=False), encoding="utf-8")
    runtime_config.write_text(yaml.safe_dump(base_payload, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return runtime_config, task_config


@unittest.skipUnless(RUN_RUNTIME_E2E, "需要在 tests/test-runtime.local.yaml 启用 runtime_e2e.enabled 才运行真实联机回归。")
class RuntimeEndToEndTests(unittest.TestCase):
    """覆盖 `strategy_studio_cli.py --base-config + --config -> API 查询 -> 报告详情` 的真实联机链路。

    注意：本次调整后单元测试复用开发库，不再在测试末尾通过
    ``DELETE /api/backtests/{id}`` 清理任务；job 与 report 保留为开发
    历史数据供后续查询类测试复用。
    """

    def test_main_run_creates_job_and_report_visible_from_api(self) -> None:
        api_origin = str(RUNTIME_E2E_CONFIG.get("api_origin", "http://127.0.0.1:8000")).rstrip("/")
        symbol = str(RUNTIME_E2E_CONFIG.get("symbol", "SPY")).upper()
        interval = str(RUNTIME_E2E_CONFIG.get("interval", "1d"))
        strategy = str(RUNTIME_E2E_CONFIG.get("strategy", "dca"))
        timeout_seconds = int(RUNTIME_E2E_CONFIG.get("timeout_seconds", 900))
        base_runtime_config, task_config = _write_runtime_e2e_configs(
            resolve_config_path(RUNTIME_E2E_CONFIG.get("config"), default="../config/strategy-studio.example.yaml"),
            symbol=symbol,
            interval=interval,
            strategy=strategy,
        )
        command = [
            sys.executable,
            "strategy_studio_cli.py",
            "--base-config",
            str(base_runtime_config),
            "--config",
            str(task_config),
        ]
        api_session = _build_local_api_session()

        health_response = api_session.get(f"{api_origin}/health", timeout=10)
        self.assertEqual(health_response.status_code, 200, "联机回归要求 API 先处于可访问状态。")

        result = subprocess.run(
            command,
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_seconds,
            check=False,
        )
        if result.returncode != 0:
            self.fail(
                "strategy_studio_cli.py 执行失败。\n"
                f"命令: {' '.join(command)}\n"
                f"stdout:\n{result.stdout}\n"
                f"stderr:\n{result.stderr}"
            )

        job_id, cli_report_ids = _parse_cli_result(result.stdout)

        job_response = api_session.get(f"{api_origin}/api/backtests/{job_id}", timeout=10)
        self.assertEqual(job_response.status_code, 200, f"任务详情接口不可用: job_id={job_id}")
        job_payload = job_response.json()
        self.assertEqual(job_payload["status"], "succeeded")
        self.assertEqual(job_payload["request_payload"]["symbol"], symbol)
        self.assertEqual(job_payload["request_payload"]["interval"], interval)

        api_report_ids = [int(item["id"]) for item in job_payload.get("reports", [])]
        self.assertTrue(api_report_ids, f"任务已成功但未生成报告: job_id={job_id}")
        self.assertEqual(api_report_ids, cli_report_ids, "CLI 输出的报告号与 API 实际结果不一致。")

        report_id = api_report_ids[0]
        report_summary_response = api_session.get(f"{api_origin}/api/reports/{report_id}/summary", timeout=10)
        self.assertEqual(report_summary_response.status_code, 200, f"报告摘要接口不可用: report_id={report_id}")
        report_summary = report_summary_response.json()
        self.assertEqual(report_summary["id"], report_id)
        self.assertEqual(report_summary["job_id"], job_id)
        self.assertEqual(report_summary["symbol"], symbol)
        self.assertEqual(report_summary["interval"], interval)
        self.assertEqual(report_summary["strategy_kind"], strategy)
        self.assertEqual(report_summary["equity_curve"], [])

        report_detail_response = api_session.get(f"{api_origin}/api/reports/{report_id}", timeout=10)
        self.assertEqual(report_detail_response.status_code, 200, f"报告详情接口不可用: report_id={report_id}")
        report_detail = report_detail_response.json()
        self.assertEqual(report_detail["id"], report_id)
        self.assertEqual(report_detail["job_id"], job_id)
        self.assertTrue(report_detail["equity_curve"], "报告详情未返回权益曲线。")
        self.assertIn("summary_metrics", report_detail)
        self.assertIn("parameters", report_detail)

        report_list_response = api_session.get(f"{api_origin}/api/reports?limit=10", timeout=10)
        self.assertEqual(report_list_response.status_code, 200)
        report_ids_in_list = {int(item["id"]) for item in report_list_response.json()}
        self.assertIn(report_id, report_ids_in_list, "新报告未出现在结果列表中。")


if __name__ == "__main__":
    unittest.main()
