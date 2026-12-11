from __future__ import annotations

"""Strategy Studio Server 独立入口。"""

import argparse
from contextlib import contextmanager
from dataclasses import replace
from multiprocessing import freeze_support
import signal
import threading
from collections.abc import Generator
from types import FrameType

import uvicorn

from strategy_studio.core.entrypoint import configure_console_encoding
from strategy_studio.core.logging import configure_logging
from strategy_studio.core.platform_api_guard import is_tcp_port_in_use, replace_existing_platform_api
from strategy_studio.core.runtime_config import activate_runtime_config, load_runtime_config
from strategy_studio.modules import (
    ModulesRuntimeConfig, activate_module_graph, resolve_module_graph,
)


class _GracefulUvicornServer(uvicorn.Server):
    """不重放已由 Uvicorn 优雅处理过的停止信号。"""

    @contextmanager
    def capture_signals(self) -> Generator[None, None, None]:
        if threading.current_thread() is not threading.main_thread():
            yield
            return

        handled_signals = (signal.SIGINT, signal.SIGTERM)
        if hasattr(signal, "SIGBREAK"):
            handled_signals += (signal.SIGBREAK,)
        original_handlers: dict[int, signal.Handlers | FrameType | None] = {
            current_signal: signal.signal(current_signal, self.handle_exit)
            for current_signal in handled_signals
        }
        try:
            yield
        finally:
            for current_signal, handler in original_handlers.items():
                signal.signal(current_signal, handler)


def _replace_existing_platform_api(host: str, port: int) -> bool:
    return replace_existing_platform_api(host, port)


def _run_server(app, host: str, port: int) -> None:
    config = uvicorn.Config(app, host=host, port=port, log_level="info")
    _GracefulUvicornServer(config).run()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Strategy Studio Server 入口，只接收 YAML 运行配置。")
    parser.add_argument("--config", required=True, help="Server 运行配置 YAML 路径")
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--profile")
    scope.add_argument("--modules")
    parser.add_argument("--nav-show-deps", action=argparse.BooleanOptionalAction, default=None)
    parser.add_argument("--start-dep-workers", action=argparse.BooleanOptionalAction, default=None)
    args = parser.parse_args(argv)

    configure_console_encoding()
    configure_logging()
    try:
        runtime_config = load_runtime_config(args.config)
        modules = runtime_config.modules
        if args.start_dep_workers is not None:
            modules = replace(modules, start_dependency_workers=args.start_dep_workers)
        graph = resolve_module_graph(
            modules, cli_profile=args.profile, cli_modules=args.modules,
            cli_nav_show_dependencies=args.nav_show_deps,
        )
    except ValueError as exc:
        parser.exit(1, f"{exc}\n")
    runtime_config = activate_runtime_config(replace(runtime_config, modules=ModulesRuntimeConfig(
        profile=None if graph.profile == "custom" else graph.profile,
        enabled=graph.requested_modules if graph.profile == "custom" else (),
        nav_show_dependencies=graph.nav_show_dependencies,
        start_dependency_workers=graph.start_dependency_workers,
    )))
    activate_module_graph(graph)

    from strategy_studio.api.app import create_app
    from strategy_studio.runtime.platform import PlatformRuntime, RuntimeOptions

    host = runtime_config.api.host
    port = runtime_config.api.port
    if is_tcp_port_in_use(host, port):
        if runtime_config.worker.replace_existing and _replace_existing_platform_api(host, port):
            print(f"已停止旧 API 进程，准备重新监听 {host}:{port}")
        else:
            raise RuntimeError(f"API 监听地址 {host}:{port} 已被占用，请先停止占用进程或修改 YAML 端口。")

    _run_server(
        create_app(
            PlatformRuntime(
                RuntimeOptions(
                    module_graph=graph,
                    max_processes=runtime_config.worker.max_processes,
                    poll_interval_seconds=runtime_config.worker.poll_interval_seconds,
                )
            )
        ),
        host,
        port,
    )
    return 0


if __name__ == "__main__":
    freeze_support()
    raise SystemExit(main())
