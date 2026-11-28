"""CLI 命令间共享的 argparse 工具函数。

把 ``cli/main.py`` 里写死的若干私有 helper 提到独立模块，便于多入口
（``strategy_studio_cli`` 主入口 / ``task`` 子命令 / 兼容命令）共用同
一份参数定义。任何修改都需要先在 ``tests/cli业务流程/test_cli_arg_helpers.py``
跑过再合入。
"""

from __future__ import annotations
from strategy_studio.core.parallelism import resolve_jobs

import argparse

from strategy_studio.core.strategy.registry import strategy_choices
from strategy_studio.core.symbols import SymbolSpec
from strategy_studio.domains.backtests.service import BacktestRequest


__all__ = [
    "add_strategy_arguments",
    "add_execution_arguments",
    "build_backtest_request",
    "resolve_batch_symbols",
]




def add_strategy_arguments(parser: argparse.ArgumentParser) -> None:
    """注册 ``--strategy`` 选择项；可被 run / batch / market 子命令复用。"""

    parser.add_argument(
        "--strategy",
        choices=strategy_choices(),
        default="grid",
        help="策略类型，例如 grid、dca、ma_cross、macd_trend、donchian_breakout、volume_breakout、bollinger_reversion、daily_rebound、minute_rebound",
    )


def add_execution_arguments(parser: argparse.ArgumentParser) -> None:
    """注册执行口径（research / realistic）及对应风控 / 撮合参数。"""

    parser.add_argument(
        "--execution-profile",
        choices=["research", "realistic"],
        default="realistic",
        help="执行口径：research 保持简化撮合，realistic 加入费用、滑点和基础风控",
    )
    parser.add_argument("--commission-bps", type=float, default=None, help="单边手续费，单位 bps；不传则使用执行口径默认值")
    parser.add_argument("--slippage-bps", type=float, default=None, help="单边滑点，单位 bps；不传则使用执行口径默认值")
    parser.add_argument("--max-position-ratio", type=float, default=None, help="最大仓位占总资金比例，例如 0.95")
    parser.add_argument("--stop-loss-pct", type=float, default=None, help="触发停止新增网格的跌幅，例如 0.2")
    parser.add_argument("--cooldown-bars", type=int, default=None, help="触发停手后冷却的 K 线数量")
    parser.add_argument("--benchmark", choices=["cash_idle", "buy_hold"], default=None, help="报告重点对照基准；默认随执行口径")
    parser.add_argument("--grid-mode", choices=["cash"], default=None, help="网格资金模式；cash 表示不建底仓")
    parser.add_argument(
        "--left-side-policy",
        choices=["hold", "force_exit", "both"],
        default=None,
        help="左侧行情处理：hold 持有未平网格，force_exit 达到亏损阈值强平，both 同时计算两套口径",
    )
    parser.add_argument(
        "--force-exit-loss-pct",
        type=float,
        default=None,
        help="force_exit 模式下未平网格浮亏占总资金的强平阈值，例如 0.05",
    )


def build_backtest_request(
    args: argparse.Namespace,
    symbol: str | None = None,
) -> BacktestRequest:
    """把 argparse Namespace 翻译为数据库回测任务。

    既供 ``cli/main.py`` 兼容 ``run`` / ``batch`` / ``market`` 命令，
    也供 ``task`` YAML 编排器复用，避免每个入口各自手工重排字段。
    """

    return BacktestRequest(
        symbol=(symbol or args.symbol).upper(),
        interval=args.interval,
        strategy_kind=args.strategy,
        validation_start=getattr(args, "validation_start", None),
        validation_end=getattr(args, "validation_end", None),
        lookback_days=getattr(args, "lookback_days", None),
        validation_ratio=getattr(args, "validation_ratio", None),
        execution_profile=args.execution_profile,
        commission_bps=args.commission_bps,
        slippage_bps=args.slippage_bps,
        max_position_ratio=args.max_position_ratio,
        stop_loss_pct=args.stop_loss_pct,
        cooldown_bars=args.cooldown_bars,
        benchmark=args.benchmark,
        left_side_policy=args.left_side_policy,
        force_exit_loss_pct=args.force_exit_loss_pct,
        jobs=resolve_jobs(args.jobs),
    )


def resolve_batch_symbols(
    args: argparse.Namespace,
) -> tuple[list[str], dict[str, SymbolSpec]]:
    """解析批量标的：支持 ``--symbol-set`` 叠加 ``--symbols`` 逗号列表。

    返回 ``(symbols, specs_by_symbol)``，二者都已经大写去重。
    ``--symbol-set`` 走 ``application.use_cases.symbols.list_symbol_pool_specs``
    复用契约；纯 ``--symbols`` 直接构造 ``SymbolSpec`` 兜底。
    """

    from strategy_studio.application.use_cases.symbols import list_symbol_pool_specs

    specs_by_symbol: dict[str, SymbolSpec] = {}
    symbols: list[str] = []

    if args.symbol_set:
        pool_symbols, pool_specs = list_symbol_pool_specs(args.symbol_set)
        for symbol in pool_symbols:
            symbols.append(symbol)
            specs_by_symbol[symbol] = pool_specs[symbol]

    if args.symbols:
        for item in args.symbols.split(","):
            normalized = item.strip().upper()
            if not normalized:
                continue
            if normalized not in specs_by_symbol:
                specs_by_symbol[normalized] = SymbolSpec(
                    symbol=normalized,
                    name=normalized,
                    category="自定义标的",
                    source="命令行 --symbols",
                )
                symbols.append(normalized)

    deduplicated = list(dict.fromkeys(symbols))
    if not deduplicated:
        raise ValueError("batch 需要提供 --symbols 或 --symbol-set。")
    return deduplicated, specs_by_symbol