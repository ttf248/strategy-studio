from __future__ import annotations

import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from strategy_studio.domains.symbols.service import (
    FIXED_SYMBOL_POOL_KEYS,
    RETIRED_SYMBOL_POOL_KEYS,
    cleanup_retired_symbol_pools,
    ensure_fixed_symbol_pools,
    load_symbol_pool_snapshot,
    update_symbol_pool_definition,
)
from strategy_studio.domains.market_data.sync import fetch_market_data_sync_options
from strategy_studio.domains.market_data.targets import _resolve_yahoo_targets
from strategy_studio.domains.market_data.runtime_config import MarketDataRuntimeConfig
from strategy_studio.core.symbols import resolve_symbol_spec


class SymbolSetTests(unittest.TestCase):
    """覆盖数据库标的池快照和 Yahoo 目标解析逻辑。"""

    def test_symbol_pool_snapshot_has_expected_managed_pools(self) -> None:
        snapshot = load_symbol_pool_snapshot()
        pools = {pool["pool_key"]: pool for pool in snapshot["pools"]}

        self.assertEqual(snapshot["default_pool_key"], "nasdaq_100")
        self.assertEqual(
            set(snapshot["managed_pool_keys"]),
            {
                "nasdaq_100",
                "sp500",
                "csi_300",
                "hstech",
                "star_50",
                "csi_a500",
                "chi_next_50",
                "a_share_bull_2014_2015_hot",
                "a_share_bull_2020_2021_hot",
                "a_share_ai_chain_2026_hot",
                "cn_hk_ev_chain_2026_focus",
                "global_indices",
            },
        )
        self.assertEqual(len(pools["nasdaq_100"]["members"]), 101)
        self.assertEqual(len(pools["sp500"]["members"]), 503)
        self.assertEqual(len(pools["csi_300"]["members"]), 300)
        self.assertEqual(len(pools["hstech"]["members"]), 30)
        self.assertEqual(len(pools["star_50"]["members"]), 50)
        self.assertEqual(len(pools["csi_a500"]["members"]), 500)
        self.assertEqual(len(pools["chi_next_50"]["members"]), 50)
        self.assertEqual(len(pools["a_share_bull_2014_2015_hot"]["members"]), 30)
        self.assertEqual(len(pools["a_share_bull_2020_2021_hot"]["members"]), 30)
        self.assertEqual(len(pools["a_share_ai_chain_2026_hot"]["members"]), 45)
        self.assertEqual(len(pools["cn_hk_ev_chain_2026_focus"]["members"]), 30)

    def test_global_indices_contains_confirmed_tradable_etfs(self) -> None:
        from strategy_studio.domains.symbols.buy_order_rules import resolve_buy_order_rule

        snapshot = load_symbol_pool_snapshot()
        pool = next(pool for pool in snapshot["pools"] if pool["pool_key"] == "global_indices")
        expected = {"159530.SZ", "511090.SS", "510300.SS", "510050.SS", "159352.SZ", "159949.SZ",
                    "510500.SS", "512100.SS", "159531.SZ", "512890.SS", "513330.SS", "588000.SS",
                    "512800.SS", "512000.SS", "159858.SZ", "513090.SS", "QQQ", "SPY",
                    "510330.SS", "512050.SS", "513910.SS", "513530.SS", "513050.SS", "515450.SS", "RSP"}
        self.assertIn("global_indices", FIXED_SYMBOL_POOL_KEYS)
        self.assertEqual(pool["name"], "全球指数合集")
        self.assertEqual(len(pool["members"]), len(expected))
        self.assertEqual({member["symbol"] for member in pool["members"]}, expected)
        self.assertEqual({member["market_code"] for member in pool["members"]}, {"CN", "US"})
        for member in pool["members"]:
            rule = resolve_buy_order_rule(member["symbol"], "etf")
            self.assertEqual(rule.market, member["market_code"])

    def test_all_pools_includes_global_indices_without_duplicates(self) -> None:
        snapshot = load_symbol_pool_snapshot()
        pool = next(pool for pool in snapshot["pools"] if pool["pool_key"] == "global_indices")
        members = [resolve_symbol_spec(row["symbol"]) for row in pool["members"]]
        with (
            patch("strategy_studio.domains.market_data.targets.list_symbol_pools",
                  return_value=[{"key": "other"}, {"key": "global_indices"}]),
            patch("strategy_studio.domains.market_data.targets.list_symbol_pool_members_as_specs",
                  side_effect=[[resolve_symbol_spec("SPY")], members]),
            patch("strategy_studio.domains.market_data.targets.list_market_universe_symbols_by_listing_status",
                  return_value=set()),
        ):
            targets = _resolve_yahoo_targets(object(), symbol=None, symbol_set="all", limit=None)
        self.assertEqual(len(targets), len(members))
        self.assertEqual({target.symbol for target in targets}, {member.symbol for member in members})

    def test_ensure_fixed_symbol_pools_inserts_missing_snapshot_pools(self) -> None:
        session = MagicMock()
        session.execute.return_value.scalars.return_value = []
        context = MagicMock()
        context.__enter__.return_value = session
        context.__exit__.return_value = None
        expected_result = {
            "managed_pool_count": 5,
            "inserted_pool_count": 5,
            "inserted_member_count": 160,
        }
        with (
            patch("strategy_studio.domains.symbols.service.managed_session", return_value=context),
            patch(
                "strategy_studio.domains.symbols.service.cleanup_retired_symbol_pools",
                return_value={
                    "retired_pool_count": 1,
                    "deleted_retired_pool_count": 0,
                    "deleted_retired_member_count": 0,
                    "deleted_retired_symbol_count": 0,
                    "deleted_retired_signal_points": 0,
                    "deleted_retired_signal_events": 0,
                    "deleted_retired_signal_segments": 0,
                    "deleted_retired_signal_runs": 0,
                },
            ),
            patch(
                "strategy_studio.domains.symbols.service.replace_managed_symbol_pools",
                return_value=expected_result,
            ) as replace_pools,
        ):
            result = ensure_fixed_symbol_pools()

        payload = replace_pools.call_args.args[1]
        self.assertEqual(tuple(payload["managed_pool_keys"]), FIXED_SYMBOL_POOL_KEYS)
        self.assertEqual(
            replace_pools.call_args.kwargs["fixed_pool_keys"],
            FIXED_SYMBOL_POOL_KEYS,
        )
        self.assertEqual(
            {pool["pool_key"] for pool in payload["pools"]},
            set(FIXED_SYMBOL_POOL_KEYS),
        )
        self.assertEqual(result["inserted_member_count"], 160)
        self.assertEqual(sum(len(pool["members"]) for pool in payload["pools"]), 160)

    def test_fixed_symbol_pool_cannot_be_updated(self) -> None:
        with self.assertRaisesRegex(ValueError, "固定研究池"):
            update_symbol_pool_definition(
                "a_share_ai_chain_2026_hot",
                {"name": "不应被修改"},
            )

    def test_symbol_pool_snapshot_uses_yahoo_symbols(self) -> None:
        snapshot = load_symbol_pool_snapshot()
        pools = {pool["pool_key"]: pool for pool in snapshot["pools"]}
        csi_symbols = {member["symbol"] for member in pools["csi_300"]["members"]}
        hstech_symbols = {member["symbol"] for member in pools["hstech"]["members"]}
        star_symbols = {member["symbol"] for member in pools["star_50"]["members"]}
        a500_symbols = {member["symbol"] for member in pools["csi_a500"]["members"]}
        chi_next_symbols = {member["symbol"] for member in pools["chi_next_50"]["members"]}
        bull_2015_symbols = {member["symbol"] for member in pools["a_share_bull_2014_2015_hot"]["members"]}
        bull_2020_symbols = {member["symbol"] for member in pools["a_share_bull_2020_2021_hot"]["members"]}
        ai_chain_symbols = {member["symbol"] for member in pools["a_share_ai_chain_2026_hot"]["members"]}
        ev_chain_symbols = {member["symbol"] for member in pools["cn_hk_ev_chain_2026_focus"]["members"]}

        self.assertIn("000001.SZ", csi_symbols)
        self.assertIn("600000.SS", csi_symbols)
        self.assertIn("0700.HK", hstech_symbols)
        self.assertIn("688981.SS", star_symbols)
        self.assertIn("300750.SZ", a500_symbols)
        self.assertIn("300059.SZ", chi_next_symbols)
        self.assertIn("601766.SS", bull_2015_symbols)
        self.assertIn("300750.SZ", bull_2020_symbols)
        self.assertIn("300308.SZ", ai_chain_symbols)
        self.assertIn("688256.SS", ai_chain_symbols)
        self.assertIn("002837.SZ", ai_chain_symbols)
        self.assertIn("002594.SZ", ev_chain_symbols)
        self.assertIn("300750.SZ", ev_chain_symbols)
        self.assertIn("601633.SS", ev_chain_symbols)
        self.assertIn("601127.SS", ev_chain_symbols)
        self.assertIn("0175.HK", ev_chain_symbols)
        self.assertIn("1810.HK", ev_chain_symbols)
        self.assertIn("9868.HK", ev_chain_symbols)

    def test_retired_symbol_pool_is_not_seeded_and_cleans_signal_history(self) -> None:
        pool = SimpleNamespace(
            pool_key=RETIRED_SYMBOL_POOL_KEYS[0],
            members=[
                SimpleNamespace(symbol="515880.SS"),
                SimpleNamespace(symbol="588000.SS"),
            ],
        )
        pool_result = MagicMock()
        pool_result.scalars.return_value.first.return_value = pool
        series_result = MagicMock()
        series_result.scalars.return_value.all.return_value = [101, 102]
        point_result = SimpleNamespace(rowcount=3)
        event_result = SimpleNamespace(rowcount=4)
        segment_result = SimpleNamespace(rowcount=5)
        run_result = SimpleNamespace(rowcount=2)
        session = MagicMock()
        session.execute.side_effect = [
            pool_result,
            series_result,
            point_result,
            event_result,
            segment_result,
            run_result,
        ]

        result = cleanup_retired_symbol_pools(session)

        self.assertEqual(result["deleted_retired_pool_count"], 1)
        self.assertEqual(result["deleted_retired_member_count"], 2)
        self.assertEqual(result["deleted_retired_symbol_count"], 2)
        self.assertEqual(result["deleted_retired_signal_points"], 3)
        self.assertEqual(result["deleted_retired_signal_events"], 4)
        self.assertEqual(result["deleted_retired_signal_segments"], 5)
        self.assertEqual(result["deleted_retired_signal_runs"], 2)
        session.delete.assert_called_once_with(pool)

    def test_cn_hk_ev_chain_pool_snapshot_dedupes_symbols_and_keeps_watchlist_oems(self) -> None:
        snapshot = load_symbol_pool_snapshot()
        pools = {pool["pool_key"]: pool for pool in snapshot["pools"]}
        members = pools["cn_hk_ev_chain_2026_focus"]["members"]
        symbols = [member["symbol"] for member in members]

        self.assertEqual(len(symbols), len(set(symbols)))
        self.assertIn("601633.SS", symbols)
        self.assertIn("601127.SS", symbols)
        self.assertIn("0175.HK", symbols)
        self.assertIn("1810.HK", symbols)
        self.assertNotIn("1211.HK", symbols)
        self.assertNotIn("1772.HK", symbols)
        self.assertNotIn("9696.HK", symbols)
        self.assertNotIn("603997.SS", symbols)

    def test_resolve_yahoo_targets_expands_all_symbol_pools_with_dedupe_and_market_filter(self) -> None:
        with (
            unittest.mock.patch(
                "strategy_studio.domains.market_data.targets.list_symbol_pools",
                return_value=[
                    {"key": "pool_a"},
                    {"key": "pool_b"},
                ],
            ),
            unittest.mock.patch(
                "strategy_studio.domains.market_data.targets.list_symbol_pool_members_as_specs",
                side_effect=[
                    [
                        SimpleNamespace(symbol="300308.SZ", name="中际旭创", category="AI", source="pool_a"),
                        SimpleNamespace(symbol="688256.SS", name="寒武纪", category="AI", source="pool_a"),
                    ],
                    [
                        SimpleNamespace(symbol="300308.SZ", name="中际旭创", category="AI", source="pool_b"),
                        SimpleNamespace(symbol="0700.HK", name="腾讯控股", category="HK", source="pool_b"),
                    ],
                ],
            ),
            unittest.mock.patch(
                "strategy_studio.domains.market_data.targets.list_market_universe_symbols_by_listing_status",
                return_value=set(),
            ),
        ):
            targets = _resolve_yahoo_targets(
                session=object(),
                symbol=None,
                symbol_set="all",
                market="CN",
                limit=None,
            )

        self.assertEqual([item.symbol for item in targets], ["300308.SZ", "688256.SS"])

    def test_resolve_yahoo_targets_filters_delisted_cn_members_from_all_symbol_pools(self) -> None:
        specs = [
            SimpleNamespace(symbol="600837.SS", name="海通证券", category="历史池", source="pool_a"),
            SimpleNamespace(symbol="600000.SS", name="浦发银行", category="历史池", source="pool_a"),
            SimpleNamespace(symbol="0700.HK", name="腾讯控股", category="历史池", source="pool_a"),
        ]
        with (
            unittest.mock.patch(
                "strategy_studio.domains.market_data.targets.list_symbol_pools",
                return_value=[{"key": "pool_a"}],
            ),
            unittest.mock.patch(
                "strategy_studio.domains.market_data.targets.list_symbol_pool_members_as_specs",
                return_value=specs,
            ),
            unittest.mock.patch(
                "strategy_studio.domains.market_data.targets.list_market_universe_symbols_by_listing_status",
                return_value={"600837.SS"},
            ) as list_delisted,
        ):
            targets = _resolve_yahoo_targets(
                session=object(),
                symbol=None,
                symbol_set="all",
                market=None,
                limit=None,
            )

        self.assertEqual([item.symbol for item in targets], ["600000.SS", "0700.HK"])
        list_delisted.assert_called_once_with(
            unittest.mock.ANY,
            "CN",
            "delisted",
            ["600837.SS", "600000.SS"],
        )

    def test_resolve_symbol_spec_uses_custom_fallback_after_static_pools_removed(self) -> None:
        spec = resolve_symbol_spec("SPY")
        self.assertEqual(spec.symbol, "SPY")
        self.assertEqual(spec.category, "自定义标的")

    def test_resolve_yahoo_targets_prefers_database_symbol_set_and_limit(self) -> None:
        with unittest.mock.patch(
            "strategy_studio.domains.market_data.targets.list_symbol_pool_members_as_specs",
            return_value=[
                SimpleNamespace(symbol="AAPL", name="Apple", category="纳斯达克 100", source="snapshot"),
                SimpleNamespace(symbol="MSFT", name="Microsoft", category="纳斯达克 100", source="snapshot"),
            ],
        ):
            targets = _resolve_yahoo_targets(
                session=object(),
                symbol=None,
                symbol_set="nasdaq_100",
                limit=2,
            )

        self.assertEqual([item.symbol for item in targets], ["AAPL", "MSFT"])

    def test_resolve_yahoo_targets_can_include_historical_pool_members(self) -> None:
        with unittest.mock.patch(
            "strategy_studio.domains.market_data.targets.list_symbol_pool_members_as_specs",
            return_value=[SimpleNamespace(symbol="OLD", name="历史成分", category="指数", source="snapshot")],
        ) as list_members:
            targets = _resolve_yahoo_targets(
                session=object(),
                symbol=None,
                symbol_set="index_pool",
                limit=None,
                include_historical_pool_members=True,
            )

        self.assertEqual([item.symbol for item in targets], ["OLD"])
        self.assertTrue(list_members.call_args.kwargs["include_historical_versions"])

    def test_resolve_yahoo_targets_uses_existing_instruments_without_symbol_set(self) -> None:
        session = SimpleNamespace()

        with unittest.mock.patch(
            "strategy_studio.domains.market_data.targets.list_instruments",
            return_value=[
                {"symbol": "1810.HK", "name": "XIAOMI - W"},
                {"symbol": "SPY", "name": "SPDR S&P 500 ETF TRUST"},
            ],
        ):
            targets = _resolve_yahoo_targets(session, symbol=None, symbol_set=None, limit=1)

        self.assertEqual(len(targets), 1)
        self.assertEqual(targets[0].symbol, "1810.HK")
        self.assertEqual(targets[0].name, "XIAOMI - W")

    def test_resolve_yahoo_targets_supports_market_scope(self) -> None:
        with unittest.mock.patch(
            "strategy_studio.domains.market_data.targets._list_cached_market_universe_as_specs",
            return_value=[
                SimpleNamespace(symbol="3690.HK", name="Meituan", category="EQUITY", source="cache"),
                SimpleNamespace(symbol="0981.HK", name="SMIC", category="EQUITY", source="cache"),
            ],
        ):
            targets = _resolve_yahoo_targets(
                session=object(),
                symbol=None,
                symbol_set=None,
                market="HK",
                limit=2,
                prefer_universe_cache=False,
            )

        self.assertEqual([item.symbol for item in targets], ["3690.HK", "0981.HK"])

    def test_resolve_yahoo_targets_rejects_empty_market_code_table(self) -> None:
        with unittest.mock.patch(
            "strategy_studio.domains.market_data.targets._list_cached_market_universe_as_specs",
            return_value=[],
        ):
            with self.assertRaisesRegex(ValueError, "拉取市场合约代码"):
                _resolve_yahoo_targets(
                    session=object(),
                    symbol=None,
                    symbol_set=None,
                    market="US",
                    limit=10,
                )

    def test_fetch_market_data_sync_options_returns_market_and_symbol_set_choices(self) -> None:
        symbol_pool_options = [
            {
                "key": "nasdaq_100",
                "label": "纳斯达克 100 指数成分股",
                "market_code": "US",
                "symbol_count": 101,
                "description": "101 个指数成分证券",
                "is_default": True,
            }
        ]
        with (
            unittest.mock.patch(
                "strategy_studio.domains.market_data.sync.managed_session",
            ) as mock_session,
            unittest.mock.patch(
                "strategy_studio.domains.market_data.sync.list_active_daily_coverage_symbols",
                return_value=[("SPY", "US"), ("QQQ", "US")],
            ),
            unittest.mock.patch(
                "strategy_studio.domains.market_data.sync.list_market_universe_counts",
                return_value=[
                    {"market_code": "US", "symbol_count": 5},
                    {"market_code": "HK", "symbol_count": 2},
                ],
            ),
            unittest.mock.patch(
                "strategy_studio.domains.market_data.sync.list_symbol_pools",
                return_value=symbol_pool_options,
            ),
            unittest.mock.patch(
                "strategy_studio.domains.market_data.sync.load_market_data_runtime_config",
                return_value=MarketDataRuntimeConfig(
                    download_intervals=("1d", "15m"),
                    period_by_interval=(("1d", ""), ("15m", "60d")),
                    indicator_keys=("ema", "macd"),
                    signal_keys=("ema_cross_20_100",),
                    source_path=str(Path(__file__).resolve().parents[2] / "config" / "strategy-studio.local.yaml"),
                ),
            ),
        ):
            mock_session.return_value.__enter__.return_value = object()
            mock_session.return_value.__exit__.return_value = False
            payload = fetch_market_data_sync_options()

        self.assertEqual(payload["default_symbol_set"], "nasdaq_100")
        self.assertEqual(payload["workflow_mode"], "pipeline")
        runtime_config = payload["runtime_config"]
        self.assertEqual(runtime_config["download_intervals"], ["1d", "15m"])
        self.assertEqual(runtime_config["source"]["label"], "config/strategy-studio.local.yaml")
        self.assertEqual(runtime_config["indicators"], [
            {"key": "ema", "display_name": "EMA"},
            {"key": "macd", "display_name": "MACD"},
        ])
        self.assertEqual(runtime_config["signals"][0]["key"], "ema_cross_20_100")
        self.assertTrue(any(item["code"] == "US" and item["with_kline_symbol_count"] == 2 and item["without_kline_symbol_count"] == 3 for item in payload["available_markets"]))
        self.assertTrue(any(item["key"] == "nasdaq_100" for item in payload["available_symbol_sets"]))


if __name__ == "__main__":
    unittest.main()
