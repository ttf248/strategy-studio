"""_presenters.format_task_summary_line 单测。

把 ``task_commands._task_summary`` 抽到 ``cli/_presenters`` 共享层：

- 接受 ``TaskConfig`` 实例，按其具体子类折叠为单行描述；
- 对未知子类走兜底（kind / name / symbol / interval / signal_key / window
  / export 字段），保证新子类出现时不会让 presenter 崩。
"""

from __future__ import annotations

import unittest


class FormatTaskSummaryLineTests(unittest.TestCase):
    def test_symbol_pool_csv_import_task(self) -> None:
        from strategy_studio.cli._presenters import format_task_summary_line
        from strategy_studio.application.tasks.models import SymbolPoolCsvImportTaskConfig

        task = SymbolPoolCsvImportTaskConfig(
            kind="symbol_pool_csv_import",
            name="导入自选池",
            csv_path="C:/quotes.csv",
            pool_key="csv_focus",
            pool_name="CSV 焦点池",
        )
        self.assertEqual(
            format_task_summary_line(task),
            "symbol_pool_csv_import name=导入自选池 pool=csv_focus csv=C:/quotes.csv strict=False",
        )

    def test_instrument_pipeline_task(self) -> None:
        from strategy_studio.cli._presenters import format_task_summary_line
        from strategy_studio.application.tasks.models import InstrumentPipelineTaskConfig

        task = InstrumentPipelineTaskConfig(
            kind="instrument_pipeline",
            name="inst-1",
            symbol="AAPL",
        )
        self.assertEqual(
            format_task_summary_line(task),
            "instrument_pipeline name=inst-1 symbol=AAPL",
        )

    def test_market_universe_refresh_task(self) -> None:
        from strategy_studio.cli._presenters import format_task_summary_line
        from strategy_studio.application.tasks.models import MarketUniverseRefreshTaskConfig

        task = MarketUniverseRefreshTaskConfig(
            kind="market_universe_refresh",
            name="mu-1",
            market="US",
            max_symbols=50,
        )
        self.assertEqual(
            format_task_summary_line(task),
            "market_universe_refresh name=mu-1 market=US max_symbols=50",
        )

    def test_market_signal_pipeline_task(self) -> None:
        from strategy_studio.cli._presenters import format_task_summary_line
        from strategy_studio.application.tasks.models import MarketSignalPipelineTaskConfig

        task = MarketSignalPipelineTaskConfig(
            kind="market_signal_pipeline",
            name="msp-1",
            market="HK",
            symbol_pool="hstech",
            interval="1d",
            signal_keys=("rsi_14",),
            max_symbols=None,
        )
        line = format_task_summary_line(task)
        self.assertIn("market_signal_pipeline name=msp-1", line)
        self.assertIn("symbol_pool=hstech market=HK", line)
        self.assertIn("interval=1d", line)
        self.assertIn("signal_keys=rsi_14", line)
        self.assertIn("max_symbols=-", line)


if __name__ == "__main__":
    unittest.main()
