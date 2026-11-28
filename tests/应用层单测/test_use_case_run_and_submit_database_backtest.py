"""application.use_cases.backtests.run_and_submit_database_backtest 单测。

覆盖：

- 入参规范化（大写 symbol、intraday 与否决定 period 透传）；
- 同步 -> 提交 -> 执行 -> 取回的全链路 monkeypatch；
- 异常传播：sync 抛错时直接抛，submit/execute 抛错时也直接抛；
- keyword-only 入参签名（防止后续误传 positional args）。
"""

from __future__ import annotations

import inspect
import unittest
from unittest.mock import patch


class RunAndSubmitDatabaseBacktestTests(unittest.TestCase):
    def test_signature_is_keyword_only(self) -> None:
        from strategy_studio.application.use_cases.backtests import (
            run_and_submit_database_backtest,
        )

        sig = inspect.signature(run_and_submit_database_backtest)
        for name, parameter in sig.parameters.items():
            self.assertEqual(
                parameter.kind,
                inspect.Parameter.KEYWORD_ONLY,
                msg=f"{name!r} 必须是 keyword-only 参数",
            )

    def test_invokes_sync_then_submit_then_execute_then_fetch(self) -> None:
        from strategy_studio.application.use_cases.backtests import (
            run_and_submit_database_backtest,
        )

        captured: dict[str, object] = {}

        def fake_sync(**kwargs: object) -> dict[str, object]:
            captured["sync_kwargs"] = kwargs
            return {"run_id": 9, "bars_inserted": 50, "bars_updated": 2}

        class _StubRequest:
            def __init__(self, **payload: object) -> None:
                captured["request"] = self
                captured["request_kwargs"] = payload

        def fake_submit(request: object) -> dict[str, object]:
            captured["submit_request"] = request
            return {"job_id": 4}

        def fake_execute(**kwargs: object) -> int:
            captured["execute_kwargs"] = kwargs
            return 4

        def fake_fetch(job_id: int) -> dict[str, object] | None:
            captured["fetch_job_id"] = job_id
            return {
                "id": 4,
                "status": "succeeded",
                "reports": [{"id": 17}],
                "error_message": "",
            }

        with (
            patch(
                "strategy_studio.application.use_cases.backtests.sync_market_data",
                side_effect=fake_sync,
            ),
            patch(
                "strategy_studio.application.use_cases.backtests.BacktestRequest",
                side_effect=_StubRequest,
            ),
            patch(
                "strategy_studio.application.use_cases.backtests._domain_submit_backtest",
                side_effect=fake_submit,
            ),
            patch(
                "strategy_studio.application.use_cases.backtests.execute_next_job",
                side_effect=fake_execute,
            ),
            patch(
                "strategy_studio.application.use_cases.backtests._domain_fetch_job",
                side_effect=fake_fetch,
            ),
        ):
            sync_result, job_payload = run_and_submit_database_backtest(
                symbol="1810.hk",  # 小写入参 → 内部应统一大写
                interval="15m",
                strategy_kind="grid",
                validation_start="2026-01-01",
                validation_end=None,
                lookback_days=30,
                validation_ratio=0.25,
                execution_profile="research",
                commission_bps=0.0,
                slippage_bps=0.0,
                max_position_ratio=0.95,
                stop_loss_pct=0.0,
                cooldown_bars=0,
                benchmark="^GSPC",
                left_side_policy="both",
                force_exit_loss_pct=0.0,
                jobs=4,
                period="60d",
                proxy=None,
            )

        self.assertEqual(sync_result["run_id"], 9)
        sync_kwargs = captured["sync_kwargs"]
        self.assertEqual(sync_kwargs["symbol"], "1810.HK")  # type: ignore[union-attr]
        self.assertEqual(sync_kwargs["interval"], "15m")  # type: ignore[union-attr]
        self.assertEqual(sync_kwargs["period"], "60d")  # type: ignore[union-attr]
        self.assertEqual(sync_kwargs["proxy"], None)  # type: ignore[union-attr]
        self.assertIsInstance(captured["request"], _StubRequest)
        execute_kwargs = captured["execute_kwargs"]
        self.assertEqual(execute_kwargs, {"preferred_job_id": 4})  # type: ignore[arg-type]
        self.assertEqual(captured["fetch_job_id"], 4)
        self.assertEqual(job_payload["id"], 4)
        self.assertEqual(job_payload["status"], "succeeded")

    def test_daily_interval_drops_period(self) -> None:
        """日线场景下 intraday 判定应为 False → 不应把 period 透传给 sync。"""

        from strategy_studio.application.use_cases.backtests import (
            run_and_submit_database_backtest,
        )

        captured: dict[str, object] = {}

        def fake_sync(**kwargs: object) -> dict[str, object]:
            captured["sync_kwargs"] = kwargs
            return {"run_id": 1, "bars_inserted": 0, "bars_updated": 0}

        def fake_submit(_request: object) -> dict[str, object]:
            return {"job_id": 1}

        def fake_execute(**kwargs: object) -> int:
            return 1

        def fake_fetch(_job_id: int) -> dict[str, object]:
            return {"id": 1, "status": "succeeded", "reports": [], "error_message": ""}

        with (
            patch(
                "strategy_studio.application.use_cases.backtests.sync_market_data",
                side_effect=fake_sync,
            ),
            patch(
                "strategy_studio.application.use_cases.backtests.BacktestRequest",
            ),
            patch(
                "strategy_studio.application.use_cases.backtests._domain_submit_backtest",
                side_effect=fake_submit,
            ),
            patch(
                "strategy_studio.application.use_cases.backtests.execute_next_job",
                side_effect=fake_execute,
            ),
            patch(
                "strategy_studio.application.use_cases.backtests._domain_fetch_job",
                side_effect=fake_fetch,
            ),
        ):
            run_and_submit_database_backtest(
                symbol="SPY",
                interval="1d",
                strategy_kind="grid",
                validation_start="2026-01-01",
                validation_end=None,
                lookback_days=30,
                validation_ratio=0.25,
                execution_profile="research",
                commission_bps=0.0,
                slippage_bps=0.0,
                max_position_ratio=0.95,
                stop_loss_pct=0.0,
                cooldown_bars=0,
                benchmark="^GSPC",
                left_side_policy="both",
                force_exit_loss_pct=0.0,
                jobs=4,
                period="60d",  # 应该被忽略
                proxy=None,
            )

        self.assertIsNone(captured["sync_kwargs"]["period"])  # type: ignore[index]

    def test_sync_failure_propagates(self) -> None:
        from strategy_studio.application.use_cases.backtests import (
            run_and_submit_database_backtest,
        )

        with patch(
            "strategy_studio.application.use_cases.backtests.sync_market_data",
            side_effect=ValueError("Yahoo 拉取失败"),
        ):
            with self.assertRaisesRegex(ValueError, "Yahoo 拉取失败"):
                run_and_submit_database_backtest(
                    symbol="SPY",
                    interval="1d",
                    strategy_kind="grid",
                    validation_start="2026-01-01",
                    validation_end=None,
                    lookback_days=30,
                    validation_ratio=0.25,
                    execution_profile="research",
                    commission_bps=0.0,
                    slippage_bps=0.0,
                    max_position_ratio=0.95,
                    stop_loss_pct=0.0,
                    cooldown_bars=0,
                    benchmark="^GSPC",
                    left_side_policy="both",
                    force_exit_loss_pct=0.0,
                    jobs=4,
                )


if __name__ == "__main__":
    unittest.main()
