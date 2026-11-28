from __future__ import annotations

"""分批回填 Signals 读模型，可重复执行并按 series 断点续跑。"""

import argparse
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from sqlalchemy import select

from strategy_studio.persistence.models import MarketDataSeries
from strategy_studio.persistence.repositories.signal_read_models import rebuild_signal_read_models_for_series
from strategy_studio.persistence.session import open_session


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--series-id", type=int, action="append", default=[])
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args()

    with open_session() as session:
        statement = select(MarketDataSeries.id).where(MarketDataSeries.interval == "1d").order_by(MarketDataSeries.id)
        if args.series_id:
            statement = statement.where(MarketDataSeries.id.in_(args.series_id))
        if args.limit > 0:
            statement = statement.limit(args.limit)
        series_ids = list(session.scalars(statement))

    for index, series_id in enumerate(series_ids, start=1):
        with open_session() as session:
            version = rebuild_signal_read_models_for_series(session, series_id=int(series_id))
            session.commit()
        print(f"[{index}/{len(series_ids)}] series_id={series_id} version={version}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
