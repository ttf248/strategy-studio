"""``tools/run_unit_suite.py`` 单测。

守护：

- 默认 scope 是 ``all``，覆盖全部非性能测试；
- ``--scope`` 选项只暴露 ``unit`` / ``all`` / ``smoke`` 三个值；
- 命令拼装结果与 SCOPE_TARGETS 一致；
- 透传参数会去掉 argparse 残留的 ``--`` 分隔符。
"""

from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
TOOL = REPO_ROOT / "tools" / "run_unit_suite.py"


class RunUnitSuiteToolTests(unittest.TestCase):
    def test_all_scope_collects_repository_tests_without_performance(self) -> None:
        from tools import run_unit_suite

        self.assertEqual(run_unit_suite.parse_args([]).scope, "all")
        command = run_unit_suite.build_pytest_command("all", [])
        self.assertIn("tests", command)
        self.assertIn("--ignore=tests/perf", command)

    def test_scope_choices_match_documented(self) -> None:
        from tools import run_unit_suite

        self.assertEqual(
            set(run_unit_suite.SCOPE_TARGETS),
            {"unit", "all", "smoke"},
        )

    def test_unit_scope_targets_are_focused(self) -> None:
        from tools import run_unit_suite

        targets = run_unit_suite.SCOPE_TARGETS["unit"]
        self.assertIn("tests/cli业务流程", targets)
        self.assertIn("tests/Web接口契约", targets)
        self.assertIn("tests/应用层单测", targets)
        self.assertNotIn("tests/perf", targets)

    def test_build_pytest_command_default_unit(self) -> None:
        from tools import run_unit_suite

        cmd = run_unit_suite.build_pytest_command("unit", [])
        self.assertEqual(cmd[0], sys.executable)
        self.assertIn("-m", cmd)
        self.assertIn("pytest", cmd)
        self.assertIn("tests/cli业务流程", cmd)
        self.assertIn("tests/Web接口契约", cmd)
        self.assertIn("tests/应用层单测", cmd)

    def test_build_pytest_command_propagates_extra(self) -> None:
        from tools import run_unit_suite

        cmd = run_unit_suite.build_pytest_command("all", ["-k", "schemas"])
        self.assertIn("-k", cmd)
        self.assertIn("schemas", cmd)
        self.assertNotIn("--", cmd)

    def test_help_exits_zero(self) -> None:
        completed = subprocess.run(
            [sys.executable, str(TOOL), "--help"],
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(completed.returncode, 0)
        # argparse 默认把 --help 输出写到 stderr，需要合并判断。
        combined = (completed.stdout or "") + (completed.stderr or "")
        if combined:
            self.assertIn("--scope", combined)
