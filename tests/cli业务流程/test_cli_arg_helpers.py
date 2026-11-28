"""cli._arg_helpers 单测。

背景：cli/main.py 把 ``--jobs`` 字符串解析、strategy / execution 参数装配
写成了私有 helper。本次重构把它们抽到 ``cli._arg_helpers``，行为保持
完全一致，本测试守护公共契约：

- ``resolve_jobs`` 对 ``auto`` / 整数 / 非法值的处理；
- ``add_strategy_arguments`` / ``add_execution_arguments`` 给到的
  argparse 子解析器会注册同名字段，便于在多个 CLI 子命令间共享。
"""

from __future__ import annotations

import argparse
import os
import unittest
from unittest import mock


class ResolveJobsTests(unittest.TestCase):
    def setUp(self) -> None:
        from strategy_studio.core.parallelism import resolve_jobs

        self.resolve_jobs = resolve_jobs

    def test_int_passthrough_is_clamped_to_minimum_one(self) -> None:
        self.assertEqual(self.resolve_jobs(2), 2)
        self.assertEqual(self.resolve_jobs(0), 1)
        self.assertEqual(self.resolve_jobs(-5), 1)

    def test_auto_uses_cpu_count_minus_one(self) -> None:
        with mock.patch("os.cpu_count", return_value=8):
            self.assertEqual(self.resolve_jobs("auto"), 7)
        with mock.patch("os.cpu_count", return_value=None):
            self.assertEqual(self.resolve_jobs("auto"), 1)

    def test_numeric_string_is_parsed_as_int(self) -> None:
        self.assertEqual(self.resolve_jobs("4"), 4)
        with self.assertRaises(ValueError):
            self.resolve_jobs("0")
        with self.assertRaises(ValueError):
            self.resolve_jobs("not-a-number")

    def test_string_one_is_valid(self) -> None:
        self.assertEqual(self.resolve_jobs("1"), 1)


class AddStrategyArgumentsTests(unittest.TestCase):
    def test_registers_default_strategy_field_with_grid_default(self) -> None:
        from strategy_studio.cli._arg_helpers import add_strategy_arguments

        parser = argparse.ArgumentParser()
        add_strategy_arguments(parser)
        args = parser.parse_args([])
        self.assertEqual(args.strategy, "grid")

    def test_explicit_strategy_value_passes_through(self) -> None:
        from strategy_studio.cli._arg_helpers import add_strategy_arguments

        parser = argparse.ArgumentParser()
        add_strategy_arguments(parser)
        args = parser.parse_args(["--strategy", "macd_trend"])
        self.assertEqual(args.strategy, "macd_trend")


class AddExecutionArgumentsTests(unittest.TestCase):
    def test_default_profile_is_realistic(self) -> None:
        from strategy_studio.cli._arg_helpers import add_execution_arguments

        parser = argparse.ArgumentParser()
        add_execution_arguments(parser)
        args = parser.parse_args([])
        self.assertEqual(args.execution_profile, "realistic")
        self.assertIsNone(args.commission_bps)
        self.assertIsNone(args.slippage_bps)
        self.assertEqual(args.left_side_policy, None)
        self.assertEqual(args.benchmark, None)

    def test_benchmark_and_left_side_options_are_accepted(self) -> None:
        from strategy_studio.cli._arg_helpers import add_execution_arguments

        parser = argparse.ArgumentParser()
        add_execution_arguments(parser)
        args = parser.parse_args(
            [
                "--benchmark", "buy_hold",
                "--left-side-policy", "force_exit",
                "--force-exit-loss-pct", "0.07",
                "--cooldown-bars", "3",
            ]
        )
        self.assertEqual(args.benchmark, "buy_hold")
        self.assertEqual(args.left_side_policy, "force_exit")
        self.assertAlmostEqual(args.force_exit_loss_pct, 0.07)
        self.assertEqual(args.cooldown_bars, 3)