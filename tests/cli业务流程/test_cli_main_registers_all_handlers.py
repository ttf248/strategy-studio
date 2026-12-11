"""CLI ``main`` 注册中心整盘 smoke test。

经历 25 轮重构后：

- 多套 use_case 包装 + presenter 收敛；
- AST 哨兵 + 文本哨兵禁止 CLI 重新直连 domain；
- CLI 命令分散在 main.py / platform_commands.py / symbol_pool_commands.py /
  task_commands.py。

本测试是最后一道集成门：

- 确认 ``strategy_studio.cli.main`` import 后所有 21 条 handler 都
  已注册；
- 确认 ``build_parser()`` 可以构造；
- 确认每个 handler 至少接受一个 argparse.Namespace 入参（不会因
  refactor 改变签名）；
- 确认没有任何 handler 在注册表中重复（防止手抖拷贝 register）。

执行顺序：先 ``reset_handlers()`` 清空全局表 → ``import main`` →
断言。如果后续新增 CLI 命令忘了 register，本测试会失败。
"""

from __future__ import annotations

import argparse
import unittest


EXPECTED_HANDLERS: tuple[str, ...] = (
    "run",
    "batch",
    "market",
    "task-validate",
    "task-dry-run",
    "task-run",
    "task-schedule",
    "symbol-pool-sync-fixed",
    "symbol-pool-update",
    "init-db",
    "list-read-use-cases",
    "check-db",
    "check-runtime",
    "rebuild-coverage",
    "indicators-backfill",
    "indicators-check",
    "macro-sync",
    "macro-check",
    "market-universe-refresh",
    "platform-cleanup-jobs",
    "sync-now",
    "serve",
)


class CliHandlerRegistrySmokeTests(unittest.TestCase):
    def _bootstrap_registry(self) -> None:
        """清空 + 重新执行 cli/main.py 的注册函数。"""

        from strategy_studio.cli import _registry
        from strategy_studio.cli import main as cli_main

        _registry.reset_handlers()
        cli_main._register_all_handlers()  # noqa: SLF001

    def test_all_expected_handlers_are_registered(self) -> None:
        from strategy_studio.cli import _registry

        self._bootstrap_registry()

        registered_names = {name for name, _ in _registry.list_handlers()}
        missing = set(EXPECTED_HANDLERS) - registered_names
        self.assertFalse(
            missing,
            msg=(
                "以下 handler 未在 cli/main.py 通过 register_handler 注册："
                f"{sorted(missing)}。"
                "如新增 CLI 命令，请同步在 build_parser 注册并在 EXPECTED_HANDLERS 追加。"
            ),
        )

    def test_no_duplicate_handler_registration(self) -> None:
        from strategy_studio.cli import _registry

        self._bootstrap_registry()

        names = [name for name, _ in _registry.list_handlers()]
        self.assertEqual(
            len(names),
            len(set(names)),
            msg="CLI handler 注册表出现重复项；请检查 register_handler 调用。",
        )

    def test_each_handler_accepts_namespace(self) -> None:
        """占位：保留可扩展位点——日后可对 handler 做更严的签名检查。"""

        import inspect

        from strategy_studio.cli import _registry

        self._bootstrap_registry()

        for name, fn in _registry.list_handlers():
            with self.subTest(handler=name):
                sig = inspect.signature(fn)
                self.assertGreaterEqual(
                    len(sig.parameters),
                    1,
                    msg=(
                        f"handler {name}!r 不接收任何参数；应至少能吃一个 argparse.Namespace。"
                    ),
                )

    def test_build_parser_constructs(self) -> None:
        from strategy_studio.cli import _registry
        from strategy_studio.cli import main as cli_main

        self._bootstrap_registry()
        parser = cli_main.build_parser()
        self.assertIsInstance(parser, argparse.ArgumentParser)


if __name__ == "__main__":
    unittest.main()
