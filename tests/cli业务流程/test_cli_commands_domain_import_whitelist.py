"""CLI 边缘 ``from strategy_studio.domains.*`` 白名单哨兵。

策略：CLI 命令文件可以 ``from strategy_studio.domains.X`` 静态 import
**仅限**以下两类：

- 编译期常量 / 枚举（大写或以 ``_UPPER`` 形式给出，给 argparse
  ``choices=`` / 默认值用）；
- 公开 dataclass / 协议 / 异常（首字母大写的名词），给 ``argparse``
  type hints / 异常分支识别用。

任何看上去是"业务函数"（首字母小写 ``foo``，或未列入白名单的
``render_*`` / ``fetch_*`` / ``build_*`` / ``...`` 风格动词名）的
静态 import 都视为"应改走 application.use_cases"，必须显式加入
白名单才能保留——这给后续新增 CLI handler 提供一道明确的"要么
用 use_case、要么解释为什么不能"决策门。

白名单收集的位置见测试中 ``WHITELISTED_DOMAIN_IMPORTS``。
"""

from __future__ import annotations

import ast
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]
CLI_DIR = PROJECT_ROOT / "strategy_studio" / "cli"


# (file_name, module, allowed_name) 元组集合；新增 CLI → use_case
# 之外的可证例外时，必须显式写在这里并加注释说明用途。
WHITELISTED_DOMAIN_IMPORTS: frozenset[tuple[str, str, str]] = frozenset(
    {
        # argparse choices= 直接拿枚举 / 元组，编译期校验 CLI 输入。
        ("platform_commands.py", "strategy_studio.domains.platform_ops.metadata", "SYNC_MODES"),
        ("platform_commands.py", "strategy_studio.domains.platform_ops.metadata", "SYNC_PROVIDERS"),
        ("symbol_pool_commands.py", "strategy_studio.domains.symbols.pool_updaters", "SUPPORTED_POOL_UPDATE_KEYS"),
        # 任务配置加载 / 运行时配置读取，沿用 CLI 入口的统一 runtime 上下文。
        (
            "task_commands.py",
            "strategy_studio.domains.market_data.runtime_config",
            "clear_market_data_runtime_config_cache",
        ),
        (
            "task_commands.py",
            "strategy_studio.domains.market_data.runtime_config",
            "load_market_data_runtime_config",
        ),
        # argparse / 类型注解专用 dataclass。
        ("_arg_helpers.py", "strategy_studio.domains.backtests.service", "BacktestRequest"),
        # 任务配置加载期间校验 signal_key 是否合法：纯内存字典查找，
        # 与 SUPPORTED_POOL_UPDATE_KEYS 一样属于"参考数据"而非业务执
        # 行；保留直接 import 比塞一个 signals use_case 模块更轻量。
        ("task_config.py", "strategy_studio.domains.signals.calculation", "get_signal_definition"),
    }
)


class CliDomainImportWhitelistTests(unittest.TestCase):
    def _scan(self, file_name: str) -> list[tuple[str, str, str]]:
        source = (CLI_DIR / file_name).read_bytes().decode("utf-8-sig")
        tree = ast.parse(source)
        entries: list[tuple[str, str, str]] = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.ImportFrom):
                continue
            module = node.module or ""
            if not module.startswith("strategy_studio.domains"):
                continue
            for alias in node.names:
                entries.append((file_name, module, alias.name))
        return entries

    def test_no_unwhitelisted_domain_imports(self) -> None:
        offenders: list[tuple[str, str, str]] = []
        for file_name in [
            "main.py",
            "platform_commands.py",
            "symbol_pool_commands.py",
            "task_commands.py",
            "_arg_helpers.py",
            "_presenters.py",
            "_registry.py",
            "printers.py",
            "task_config.py",
            "task_progress.py",
            "task_scheduler.py",
        ]:
            path = CLI_DIR / file_name
            if not path.exists():
                continue
            for entry in self._scan(file_name):
                if entry not in WHITELISTED_DOMAIN_IMPORTS:
                    offenders.append(entry)
        if offenders:
            lines = "\n".join(
                f"  - {file} :: from {module} import {name}"
                for file, module, name in sorted(offenders)
            )
            self.fail(
                "CLI 边缘不允许静态 import 以下 \"业务函数 / 副作用触发器\"。"
                " 请改走 application.use_cases.*；若确实是 compile-time 常量或"
                " 类型注解需用的 dataclass，请在 test_cli_commands_domain_import_whitelist.py"
                " 的 WHITELISTED_DOMAIN_IMPORTS 显式白名单并加注释：\n"
                f"{lines}"
            )


if __name__ == "__main__":
    unittest.main()
