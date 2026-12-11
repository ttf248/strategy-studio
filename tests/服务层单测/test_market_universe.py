"""按市场缓存（market_data_market_universe）的仓储与服务层测试。

仓储测试采用与 ``test_market_data_repository`` 一致的 mock session 模式，
避免引入 SQLite 与 JSONB 的 dialect 差异；服务层测试通过 mock 底层
``fetch_market_universe`` + 仓储的``open_session`` 验证流程。
"""

from __future__ import annotations

import unittest
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock, patch

from strategy_studio.persistence.repositories import market_universe as repo
from strategy_studio.domains.market_data import universe_service as service


class _ScalarRows:
    def __init__(self, rows: list[object]) -> None:
        self._rows = list(rows)

    def all(self) -> list[object]:
        return list(self._rows)

    def __iter__(self):
        return iter(self._rows)


class _ExecuteResult:
    def __init__(self, payload) -> None:
        self._payload = payload
        if isinstance(payload, int):
            self.rowcount = payload
        else:
            self.rowcount = 0

    def scalar_one(self):
        if isinstance(self._payload, tuple) and len(self._payload) == 2:
            return self._payload[0]
        return self._payload

    def one(self):
        return self._payload

    def scalars(self) -> _ScalarRows:
        if isinstance(self._payload, list):
            return _ScalarRows(self._payload)
        return _ScalarRows([])


class _RepoSessionDouble:
    """最小可用的 SQLAlchemy session 替身，覆盖 repository 全部调用形态。

    把 ``Insert`` 语句的参数从 ``statement`` 中反解出来：通过遍历
    ``statement._bind_values`` (sqlalchemy 1.x/2.x 共有) 与
    ``statement._values`` 兜底；这样测试可以校验 dedupe 等批量行为。
    """

    def __init__(self) -> None:
        self.committed = 0
        self.rolled_back = 0
        self.deleted_market: list[str] = []
        self.inserted_payloads: list[list[dict[str, object]]] = []
        self.rows: list[SimpleNamespace] = []
        self._next_count = 0
        self._next_scalar_one = 0
        self._next_one: tuple[int, datetime | None] = (0, None)

    def commit(self) -> None:
        self.committed += 1

    def rollback(self) -> None:
        self.rolled_back += 1

    def _extract_insert_values(self, statement) -> list[dict[str, object]]:
        """从 ``Insert`` 语句反解 VALUES 子句：多行 VALUES 走 ``_multi_values``。

        - 批量形式 ``.values([{...}, {...}])`` 落到 ``_multi_values``，每个
          元素是 ``{Column: value}``；
        - 单行形式 ``.values(symbol=...)`` 走 ``_ordered_values``。
        """
        multi = getattr(statement, "_multi_values", None) or ()
        if multi:
            rows: list[dict[str, object]] = []
            for row in multi[0]:
                rows.append({getattr(col, "name", str(col)): value for col, value in row.items()})
            return rows
        ordered = getattr(statement, "_ordered_values", None) or ()
        if ordered:
            return [{getattr(col, "name", str(col)): value for col, value in ordered}]
        return []

    def execute(self, statement) -> _ExecuteResult:
        compiled = str(statement).lower()
        if compiled.lstrip().startswith("delete "):
            self.deleted_market.append("MARKET")
            return _ExecuteResult(len(self.rows))
        if compiled.lstrip().startswith("insert "):
            payload = self._extract_insert_values(statement)
            self.inserted_payloads.append(payload)
            for p in payload:
                self.rows.append(
                    SimpleNamespace(
                        symbol=str(p.get("symbol") or ""),
                        name=str(p.get("name") or ""),
                        exchange=str(p.get("exchange") or ""),
                        quote_type=str(p.get("quote_type") or "EQUITY"),
                        listing_status=str(p.get("listing_status") or "active"),
                        rank=int(p.get("rank") or 0),
                        source=str(p.get("source") or "screener"),
                        refreshed_at=p.get("refreshed_at") or datetime.now(UTC),
                    )
                )
            return _ExecuteResult(len(payload))
        if "count(" in compiled and "max(" in compiled:
            count = len(self.rows)
            latest = max((r.refreshed_at for r in self.rows), default=None)
            return _ExecuteResult((count, latest))
        if "count(" in compiled:
            return _ExecuteResult(len(self.rows))
        if "from market_data_market_universe" in compiled and "order by" in compiled:
            return _ExecuteResult(list(self.rows))
        return _ExecuteResult(0)

    def scalars(self, statement) -> _ScalarRows:
        compiled = str(statement).lower()
        if "from market_data_market_universe" in compiled:
            return _ScalarRows(list(self.rows))
        return _ScalarRows([])


def _make_session_double() -> _RepoSessionDouble:
    return _RepoSessionDouble()


class MarketUniverseRepositoryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.session = _make_session_double()

    def test_replace_market_universe_truncates_then_inserts(self) -> None:
        with patch.object(
            repo,
            "delete_market_universe_by_market",
            side_effect=lambda s, m: s.deleted_market.append(m),
        ):
            repo.bulk_insert_market_universe(
                self.session,
                "US",
                [
                    {"symbol": "AAPL", "name": "Apple", "exchange": "NMS", "rank": 0},
                    {"symbol": "MSFT", "name": "Microsoft", "exchange": "NMS", "rank": 1},
                ],
                refreshed_at=datetime(2026, 6, 25, tzinfo=UTC),
            )
            self.assertEqual(self.session.inserted_payloads[0][0]["symbol"], "AAPL")
            self.assertEqual(self.session.deleted_market, [])

            repo.delete_market_universe_by_market(self.session, "US")
            self.assertEqual(self.session.deleted_market, ["US"])
            self.session.rows.clear()

            repo.bulk_insert_market_universe(
                self.session,
                "US",
                [{"symbol": "TSLA", "name": "Tesla", "exchange": "NMS", "rank": 0}],
                refreshed_at=datetime(2026, 6, 25, tzinfo=UTC),
            )
        self.assertEqual(
            [p["symbol"] for p in self.session.inserted_payloads[-1]],
            ["TSLA"],
        )

    def test_bulk_insert_dedupes_within_batch_by_symbol(self) -> None:
        with patch.object(
            repo,
            "delete_market_universe_by_market",
            side_effect=lambda s, m: s.deleted_market.append(m),
        ):
            inserted = repo.bulk_insert_market_universe(
                self.session,
                "HK",
                [
                    {"symbol": "0700.HK", "rank": 0},
                    {"symbol": "0700.HK", "rank": 1},
                    {"symbol": "  9988.HK  ", "rank": 2},
                ],
            )
        # 行内去重后只送 2 行；mock session 把行加入 self.session.rows
        symbols = [r.symbol for r in self.session.rows]
        self.assertEqual(symbols, ["0700.HK", "9988.HK"])
        self.assertEqual(inserted, 2)

    def test_bulk_insert_persists_listing_status(self) -> None:
        repo.bulk_insert_market_universe(
            self.session,
            "CN",
            [
                {"symbol": "600000.SS", "listing_status": "active"},
                {"symbol": "603996.SS", "listing_status": "delisted"},
            ],
        )

        payload = self.session.inserted_payloads[0]
        self.assertEqual([row["listing_status"] for row in payload], ["active", "delisted"])

    def test_list_market_universe_as_specs_filters_to_active_status(self) -> None:
        active = SimpleNamespace(
            symbol="600000.SS", name="浦发银行", exchange="SH", quote_type="EQUITY",
            listing_status="active", rank=0, source="eastmoney", refreshed_at=datetime.now(UTC),
        )
        delisted = SimpleNamespace(
            symbol="603996.SS", name="退市样例", exchange="SH", quote_type="EQUITY",
            listing_status="delisted", rank=1, source="eastmoney", refreshed_at=datetime.now(UTC),
        )
        query_session = Mock()
        query_session.execute.return_value.scalars.return_value.all.return_value = [active]

        specs = repo.list_market_universe_as_specs(query_session, "CN")

        self.assertEqual([spec.symbol for spec in specs], ["600000.SS"])
        statement = str(query_session.execute.call_args.args[0]).lower()
        self.assertIn("listing_status", statement)

    def test_list_market_universe_as_specs_returns_symbol_spec(self) -> None:
        from strategy_studio.core.symbols import SymbolSpec

        self.session.rows = [
            SimpleNamespace(
                symbol="7203.T",
                name="Toyota",
                exchange="JPX",
                quote_type="EQUITY",
                rank=0,
                source="screener",
                refreshed_at=datetime(2026, 6, 25, tzinfo=UTC),
            ),
        ]
        specs = repo.list_market_universe_as_specs(self.session, "JP", limit=10)
        self.assertEqual(len(specs), 1)
        self.assertIsInstance(specs[0], SymbolSpec)
        self.assertEqual(specs[0].symbol, "7203.T")
        self.assertEqual(specs[0].name, "Toyota")

    def test_freshness_marks_stale_after_ttl(self) -> None:
        now = datetime(2026, 6, 25, tzinfo=UTC)
        self.session.rows = [
            SimpleNamespace(
                symbol="600519.SS",
                name="Kweichow",
                exchange="SHH",
                quote_type="EQUITY",
                rank=0,
                source="screener",
                refreshed_at=now - timedelta(days=10),
            )
        ]
        freshness = repo.get_market_universe_freshness(
            self.session, "CN", now=now, ttl_days=7
        )
        self.assertEqual(freshness["count"], 1)
        self.assertTrue(freshness["is_stale"])
        self.assertGreater(freshness["age_days"], 9.5)

        freshness_fresh = repo.get_market_universe_freshness(
            self.session, "CN", now=now - timedelta(days=3), ttl_days=7
        )
        self.assertFalse(freshness_fresh["is_stale"])

    def test_freshness_empty_market_is_stale(self) -> None:
        freshness = repo.get_market_universe_freshness(self.session, "US")
        self.assertEqual(freshness["count"], 0)
        self.assertTrue(freshness["is_stale"])
        self.assertIsNone(freshness["refreshed_at"])


class MarketUniverseServiceTests(unittest.TestCase):
    def test_refresh_cn_uses_eastmoney_and_marks_source(self) -> None:
        session = _make_session_double()
        with (
            patch.object(service, "fetch_cn_a_share_universe", return_value=[
                {"symbol": "600000.SS", "name": "浦发银行", "exchange": "SH", "source": "eastmoney", "rank": 0}
            ]) as mock_eastmoney,
            patch.object(service, "fetch_market_universe") as mock_yahoo,
            patch.object(service, "open_session") as mock_session,
        ):
            mock_session.return_value.__enter__.return_value = session
            result = service.refresh_market_universe("CN", create_job_record=False)

        self.assertEqual(result["source"], "eastmoney")
        self.assertEqual(result["inserted"], 1)
        self.assertEqual(result["listing_status_counts"], {"active": 1, "delisted": 0})
        mock_eastmoney.assert_called_once_with(max_symbols=service.MAX_SYMBOLS_PER_MARKET, proxy=None)
        mock_yahoo.assert_not_called()

    def test_refresh_hk_uses_eastmoney_and_marks_source(self) -> None:
        session = _make_session_double()
        with (
            patch.object(service, "fetch_hk_main_board_universe", return_value=[
                {"symbol": "00700.HK", "name": "腾讯控股", "exchange": "HK", "source": "eastmoney", "rank": 0}
            ]) as mock_eastmoney,
            patch.object(service, "fetch_market_universe") as mock_yahoo,
            patch.object(service, "open_session") as mock_session,
        ):
            mock_session.return_value.__enter__.return_value = session
            result = service.refresh_market_universe("HK", create_job_record=False)

        self.assertEqual(result["market_code"], "HK")
        self.assertEqual(result["source"], "eastmoney")
        self.assertEqual(result["inserted"], 1)
        self.assertEqual(result["listing_status_counts"], {"active": 1, "delisted": 0})
        mock_eastmoney.assert_called_once_with(max_symbols=service.MAX_SYMBOLS_PER_MARKET, proxy=None)
        mock_yahoo.assert_not_called()

    def test_refresh_market_universe_writes_rows_and_returns_metadata(self) -> None:
        session = _make_session_double()
        with patch.object(service, "fetch_market_universe") as mock_fetch, patch.object(
            service, "open_session"
        ) as mock_session:
            mock_fetch.return_value = [
                {"symbol": "AAPL", "name": "Apple", "exchange": "NMS", "rank": 0},
                {"symbol": "MSFT", "name": "Microsoft", "exchange": "NMS", "rank": 1},
            ]
            mock_session.return_value.__enter__.return_value = session
            result = service.refresh_market_universe("US")

        self.assertEqual(result["market_code"], "US")
        self.assertEqual(result["fetched"], 2)
        self.assertEqual(result["inserted"], 2)
        self.assertIn("refreshed_at", result)
        self.assertEqual([row["exchange"] for row in result["exchanges"]], ["NMS"])
        self.assertFalse(result.get("skipped", False))

    def test_refresh_overwrites_existing_rows_even_when_cache_present(self) -> None:
        """市场码表刷新改为每次真实拉取，不再因为 freshness 命中而跳过。"""
        session = _make_session_double()
        session.rows = [
            SimpleNamespace(
                symbol="AAPL",
                name="Apple",
                exchange="NMS",
                quote_type="EQUITY",
                rank=0,
                source="screener",
                refreshed_at=datetime.now(UTC),
            )
        ]
        with patch.object(service, "fetch_market_universe") as mock_fetch, patch.object(
            service, "open_session"
        ) as mock_session:
            mock_fetch.return_value = [
                {"symbol": "TSLA", "name": "Tesla", "exchange": "NMS", "rank": 0}
            ]
            mock_session.return_value.__enter__.return_value = session
            result = service.refresh_market_universe("US")

        self.assertEqual(result["fetched"], 1)
        self.assertEqual(result["inserted"], 1)
        self.assertEqual(session.rows[-1].symbol, "TSLA")
        mock_fetch.assert_called_once()

    def test_refresh_force_is_backward_compatible(self) -> None:
        """force 参数保留兼容性，但当前无论取值如何都会发起拉取。"""
        session = _make_session_double()
        session.rows = [
            SimpleNamespace(
                symbol="AAPL",
                name="Apple",
                exchange="NMS",
                quote_type="EQUITY",
                rank=0,
                source="screener",
                refreshed_at=datetime.now(UTC),
            )
        ]
        with patch.object(service, "fetch_market_universe") as mock_fetch, patch.object(
            service, "open_session"
        ) as mock_session:
            mock_fetch.return_value = [
                {"symbol": "TSLA", "name": "Tesla", "exchange": "NMS", "rank": 0}
            ]
            mock_session.return_value.__enter__.return_value = session
            result = service.refresh_market_universe("US", force=True)

        self.assertEqual(result["inserted"], 1)
        mock_fetch.assert_called_once()

    def test_refresh_max_symbols_none_falls_back_to_default(self) -> None:
        """API 层 max_symbols 默认 None，显式传入不应让 int(None) 报错。"""
        session = _make_session_double()
        with patch.object(service, "fetch_market_universe") as mock_fetch, patch.object(
            service, "open_session"
        ) as mock_session:
            mock_fetch.return_value = [
                {"symbol": "AAPL", "name": "Apple", "exchange": "NMS", "rank": 0}
            ]
            mock_session.return_value.__enter__.return_value = session
            # force=True 跳过 freshness 守卫，触发 fetch_market_universe 调用
            result = service.refresh_market_universe("US", force=True, max_symbols=None)

        self.assertEqual(result["inserted"], 1)
        # fetch_market_universe 应收到服务层默认的 MAX_SYMBOLS_PER_MARKET，而不是 None
        called_max_symbols = mock_fetch.call_args.kwargs.get("max_symbols")
        self.assertEqual(called_max_symbols, service.MAX_SYMBOLS_PER_MARKET)

    def test_refresh_unknown_market_raises_value_error(self) -> None:
        with self.assertRaises(ValueError):
            service.refresh_market_universe("ZZ")

    def test_get_market_universe_freshness_returns_expected_shape(self) -> None:
        session = _make_session_double()
        with patch.object(service, "open_session") as mock_session:
            mock_session.return_value.__enter__.return_value = session
            freshness = service.get_market_universe_freshness("US")
        self.assertEqual(freshness["market_code"], "US")
        self.assertEqual(freshness["count"], 0)
        self.assertTrue(freshness["is_stale"])

    def test_resolve_market_universe_as_specs_uses_cached_rows(self) -> None:
        session = _make_session_double()
        with patch.object(service, "open_session") as mock_session, patch.object(
            service, "fetch_market_universe"
        ) as mock_fetch:
            mock_session.return_value.__enter__.return_value = session
            mock_fetch.return_value = [
                {"symbol": "AAPL", "name": "Apple", "exchange": "NMS", "rank": 0}
            ]
            service.refresh_market_universe("US")
            mock_fetch.reset_mock()
            specs = service.resolve_market_universe_as_specs("US")
        self.assertEqual([spec.symbol for spec in specs], ["AAPL"])
        mock_fetch.assert_not_called()


class ResolveYahooTargetsCacheTests(unittest.TestCase):
    """验证 ``_resolve_yahoo_targets`` 在市场模式下严格依赖数据库码表。"""

    def test_market_path_raises_when_code_table_empty(self) -> None:
        with patch(
            "strategy_studio.domains.market_data.targets._list_cached_market_universe_as_specs",
            return_value=[],
        ):
            from strategy_studio.domains.market_data.targets import _resolve_yahoo_targets

            with self.assertRaisesRegex(ValueError, "拉取市场合约代码"):
                _resolve_yahoo_targets(
                    object(),
                    symbol=None,
                    symbol_set=None,
                    market="HK",
                    limit=2,
                )

    def test_market_path_uses_cache_when_available(self) -> None:
        cached_specs = [
            SimpleNamespace(symbol="0001.HK", name="Test", category="ETF", source="cache"),
            SimpleNamespace(symbol="0002.HK", name="Test2", category="ETF", source="cache"),
        ]
        with patch(
            "strategy_studio.domains.market_data.targets._list_cached_market_universe_as_specs",
            return_value=cached_specs,
        ):
            from strategy_studio.domains.market_data.targets import _resolve_yahoo_targets

            targets = _resolve_yahoo_targets(
                object(),
                symbol=None,
                symbol_set=None,
                market="HK",
                limit=10,
            )
        self.assertEqual([item.symbol for item in targets], ["0001.HK", "0002.HK"])

    def test_market_path_still_reads_code_table_when_prefer_cache_flag_disabled(self) -> None:
        cached_specs = [
            SimpleNamespace(symbol="0700.HK", name="Tencent", category="EQUITY", source="cache"),
        ]
        with patch(
            "strategy_studio.domains.market_data.targets._list_cached_market_universe_as_specs",
            return_value=cached_specs,
        ):
            from strategy_studio.domains.market_data.targets import _resolve_yahoo_targets

            targets = _resolve_yahoo_targets(
                object(),
                symbol=None,
                symbol_set=None,
                market="HK",
                limit=1,
                prefer_universe_cache=False,
            )
        self.assertEqual(targets[0].symbol, "0700.HK")


if __name__ == "__main__":
    unittest.main()
