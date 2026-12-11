"""旧统一入口已下线。

请改用：

    python strategy_studio_cli.py --config <yaml>
    python strategy_studio_server.py --config <yaml>
"""

from multiprocessing import freeze_support

from strategy_studio.core.entrypoint import configure_console_encoding


if __name__ == "__main__":
    freeze_support()
    configure_console_encoding()
    print("main.py 已下线，请使用 strategy_studio_cli.py 或 strategy_studio_server.py，并传入 --config <yaml>。")
    raise SystemExit(2)
