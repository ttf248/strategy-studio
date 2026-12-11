"""``propagate_market_universe_instrument_names`` 单测。

聚焦：占位名被改 / 非占位不改 / 缺合约不创建 / 空 name 跳过 / 重复执行幂等。
"""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from strategy_studio.persistence.repositories import market_data as repo


def _make_instrument(symbol: str, name: str) -> SimpleNamespace:
    return SimpleNamespace(symbol=symbol, name=name, exchange="SS", asset_type="equity", timezone="UTC")


class _SessionDouble:
    """按调用顺序回放 execute 结果的最小 session。"""

    def __init__(self, *, universe_rows, instruments):
        self._universe_rows = list(universe_rows)
        self._instruments = list(instruments)
        self.calls = []
        self.commits = 0

    def execute(self, statement) -> "_Result":
        self.calls.append(statement)
        compiled = str(statement).lower()
        if "from market_data_market_universe" in compiled:
            return _Result(rows=self._universe_rows, scalars=False)
        if "from instruments" in compiled:
            return _Result(rows=self._instruments, scalars=True)
        raise AssertionError(f"unexpected statement: {compiled[:200]}")

    def commit(self) -> None:
        self.commits += 1


class _Result:
    """区分 ``.all()`` 与 ``.scalars().all()`` 两种结果形式。"""

    def __init__(self, *, rows, scalars: bool) -> None:
        self._rows = list(rows)
        self._scalars = scalars

    def all(self):
        return list(self._rows)

    def scalars(self) -> "_Result":
        return _Result(rows=self._rows, scalars=True) if self._scalars else self


def _row(symbol: str, name: str):
    """模拟 ``select(symbol, name)`` 返回的行：可作为 (symbol, name) 元组解包。"""
    return (symbol, name)


class PropagateMarketUniverseInstrumentNamesTests(unittest.TestCase):
    def test_writes_chinese_name_to_placeholder_instrument(self) -> None:
        instrument = _make_instrument("600519.SS", "600519.SS")
        session = _SessionDouble(
            universe_rows=[_row("600519.SS", "贵州茅台")],
            instruments=[instrument],
        )

        updated = repo.propagate_market_universe_instrument_names(session, "CN")

        self.assertEqual(updated, 1)
        self.assertEqual(instrument.name, "贵州茅台")

    def test_writes_to_empty_name(self) -> None:
        instrument = _make_instrument("000001.SZ", "")
        session = _SessionDouble(
            universe_rows=[_row("000001.SZ", "平安银行")],
            instruments=[instrument],
        )

        updated = repo.propagate_market_universe_instrument_names(session, "CN")

        self.assertEqual(updated, 1)
        self.assertEqual(instrument.name, "平安银行")

    def test_does_not_overwrite_real_name(self) -> None:
        instrument = _make_instrument("600519.SS", "贵州茅台集团")
        session = _SessionDouble(
            universe_rows=[_row("600519.SS", "贵州茅台")],
            instruments=[instrument],
        )

        updated = repo.propagate_market_universe_instrument_names(session, "CN")

        self.assertEqual(updated, 0)
        self.assertEqual(instrument.name, "贵州茅台集团")

    def test_does_not_create_missing_instrument(self) -> None:
        session = _SessionDouble(
            universe_rows=[_row("999999.SS", "未入库")],
            instruments=[],
        )

        updated = repo.propagate_market_universe_instrument_names(session, "CN")

        self.assertEqual(updated, 0)
        self.assertEqual(session.commits, 0)

    def test_skips_empty_snapshot_name(self) -> None:
        instrument = _make_instrument("688981.SS", "688981.SS")
        session = _SessionDouble(
            universe_rows=[_row("688981.SS", ""), _row("688981.SS", "   ")],
            instruments=[instrument],
        )

        updated = repo.propagate_market_universe_instrument_names(session, "CN")

        self.assertEqual(updated, 0)
        self.assertEqual(instrument.name, "688981.SS")

    def test_idempotent_on_repeat_run(self) -> None:
        instrument = _make_instrument("600519.SS", "600519.SS")
        session = _SessionDouble(
            universe_rows=[_row("600519.SS", "贵州茅台")],
            instruments=[instrument],
        )

        first = repo.propagate_market_universe_instrument_names(session, "CN")
        second = repo.propagate_market_universe_instrument_names(session, "CN")

        self.assertEqual(first, 1)
        self.assertEqual(second, 0)
        self.assertEqual(instrument.name, "贵州茅台")

    def test_empty_market_code_returns_zero(self) -> None:
        session = _SessionDouble(universe_rows=[], instruments=[])
        self.assertEqual(
            repo.propagate_market_universe_instrument_names(session, "  "), 0
        )

    def test_blank_rows_returns_zero(self) -> None:
        session = _SessionDouble(universe_rows=[], instruments=[])
        self.assertEqual(
            repo.propagate_market_universe_instrument_names(session, "CN"), 0
        )


class RefreshMarketUniverseCallsPropagationTests(unittest.TestCase):
    """服务层编排：``refresh_market_universe`` 在码表提交后调用传播函数并返回计数。

    完整的 delete/insert 流程已由 ``test_market_universe.py`` 覆盖；本测试
    只关注名字回写步骤的调用契约、参数与失败兜底。
    """

    def _patch_service_io(self, fetch_return, propagate_side_effect):
        """对 ``refresh_market_universe`` 的外部依赖全部打桩。"""

        session_holder = SimpleNamespace(commit=lambda: None)

        def _session_factory(*_args, **_kwargs):
            return _ContextManager(session_holder)

        return (
            patch(
                "strategy_studio.domains.market_data.universe_service.fetch_cn_a_share_universe",
                return_value=fetch_return,
            ),
            patch(
                "strategy_studio.domains.market_data.universe_service.propagate_market_universe_instrument_names",
                side_effect=propagate_side_effect,
            ),
            patch(
                "strategy_studio.domains.market_data.universe_service.delete_market_universe_by_market",
                side_effect=lambda *args, **kwargs: None,
            ),
            patch(
                "strategy_studio.domains.market_data.universe_service.bulk_insert_market_universe",
                side_effect=lambda *args, **kwargs: len(args[2]) if len(args) > 2 else 0,
            ),
            patch(
                "strategy_studio.domains.market_data.universe_service.open_session",
                side_effect=_session_factory,
            ),
        )

    def test_returns_propagated_count_from_helper(self) -> None:
        from strategy_studio.domains.market_data import universe_service as service

        patches = self._patch_service_io(
            fetch_return=[
                {"symbol": "600000.SS", "name": "浦发银行", "exchange": "SH", "source": "eastmoney", "rank": 0},
                {"symbol": "000001.SZ", "name": "平安银行", "exchange": "SZ", "source": "eastmoney", "rank": 1},
            ],
            propagate_side_effect=lambda *args, **kwargs: 2,
        )
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

        result = service.refresh_market_universe("CN", create_job_record=False)

        self.assertEqual(result["propagated"], 2)
        self.assertEqual(result["inserted"], 2)

    def test_propagation_failure_does_not_break_refresh(self) -> None:
        from strategy_studio.domains.market_data import universe_service as service

        patches = self._patch_service_io(
            fetch_return=[{"symbol": "600000.SS", "name": "浦发银行", "exchange": "SH", "rank": 0}],
            propagate_side_effect=RuntimeError("simulated db failure"),
        )
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

        result = service.refresh_market_universe("CN", create_job_record=False)

        self.assertEqual(result["inserted"], 1)
        self.assertEqual(result["propagated"], 0)


class _ContextManager:
    def __init__(self, value) -> None:
        self._value = value

    def __enter__(self):
        return self._value

    def __exit__(self, *args):
        return None
