"""cProfile 脚本：单独跑一次 rebuild_signal_read_models_for_series，定位瓶颈。"""

from __future__ import annotations

import argparse
import cProfile
import io
import pstats
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from strategy_studio.core.entrypoint import configure_console_encoding
from strategy_studio.core.logging import configure_logging
from strategy_studio.core.runtime_config import load_and_activate_default_runtime_config
from strategy_studio.persistence.session import open_session
from strategy_studio.persistence.repositories.signal_read_models import (
    rebuild_signal_read_models_for_series,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="cProfile the read model rebuild.")
    parser.add_argument("--series-id", type=int, required=True, help="target series id")
    parser.add_argument("--top", type=int, default=40, help="top N rows")
    parser.add_argument("--sort", default="cumulative")
    args = parser.parse_args(argv)

    configure_console_encoding()
    configure_logging()
    load_and_activate_default_runtime_config(None)

    profiler = cProfile.Profile()
    profiler.enable()
    with open_session() as session:
        new_version = rebuild_signal_read_models_for_series(
            session,
            series_id=args.series_id,
            source_run_id=None,
        )
        session.commit()
    profiler.disable()

    stream = io.StringIO()
    stats = pstats.Stats(profiler, stream=stream).sort_stats(args.sort)
    stats.print_stats(args.top)
    print(stream.getvalue())
    print(f"rebuild_signal_read_models_for_series returned version={new_version}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
