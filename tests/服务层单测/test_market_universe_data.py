"""``strategy_studio.domains.market_data.adapters.market_universe`` 的单元测试：验证分页 / 去重 / 截断 / 限流。"""

from __future__ import annotations

import unittest
from unittest.mock import patch

import yfinance as yf
from yfinance import EquityQuery

from strategy_studio.domains.market_data.adapters import market_universe as data_mod


class FetchMarketUniverseTests(unittest.TestCase):
    def test_unknown_market_raises(self) -> None:
        with self.assertRaises(ValueError):
            data_mod.fetch_market_universe("ZZ")

    def test_aggregates_exchanges_and_dedupes_symbols(self) -> None:
        def fake_fetch_page(exchanges, *, offset, proxy):
            if exchanges == ("NMS", "NYQ"):
                if offset == 0:
                    return [
                        {"symbol": "AAPL", "longName": "Apple", "exchange": "NMS"},
                        {"symbol": "MSFT", "longName": "Microsoft", "exchange": "NMS"},
                    ]
                return []
            return []

        with patch.object(
            data_mod,
            "_fetch_page_with_backoff",
            side_effect=fake_fetch_page,
        ):
            entries = data_mod.fetch_market_universe("US")

        # US 同时查询 NMS + NYQ，NYQ 的 AAPL 与 NMS 重复，dedupe 之后只保留 NMS 第一次命中
        self.assertEqual([entry["symbol"] for entry in entries], ["AAPL", "MSFT"])
        self.assertEqual(entries[0]["exchange"], "NMS")
        self.assertEqual(entries[0]["quote_type"], "EQUITY")
        self.assertEqual(entries[0]["rank"], 0)
        self.assertEqual(entries[1]["rank"], 1)

    def test_caps_at_max_symbols(self) -> None:
        def fake_fetch_page(exchanges, *, offset, proxy):
            # 单页 250，全部命中
            return [
                {"symbol": f"SYM{i:03d}", "longName": f"Test {i}", "exchange": "NMS"}
                for i in range(250)
            ]

        with patch.object(
            data_mod,
            "_fetch_page_with_backoff",
            side_effect=fake_fetch_page,
        ):
            entries = data_mod.fetch_market_universe("US", max_symbols=10)

        self.assertEqual(len(entries), 10)
        self.assertEqual(entries[0]["symbol"], "SYM000")
        self.assertEqual(entries[-1]["symbol"], "SYM009")

    def test_short_page_terminates_loop(self) -> None:
        """短页（< 250 条）应当只触发 1 次拉取即终止，不继续翻页。"""
        call_offsets: list[int] = []

        def fake_fetch_page(exchanges, *, offset, proxy):
            call_offsets.append(offset)
            return [
                {"symbol": "AAPL", "longName": "Apple", "exchange": "NMS"},
                {"symbol": "MSFT", "longName": "Microsoft", "exchange": "NMS"},
            ]

        with patch.object(
            data_mod,
            "_fetch_page_with_backoff",
            side_effect=fake_fetch_page,
        ):
            entries = data_mod.fetch_market_universe("US")

        self.assertEqual([entry["symbol"] for entry in entries], ["AAPL", "MSFT"])
        # 短页立刻终止
        self.assertEqual(call_offsets, [0])

    def test_full_page_advances_offset(self) -> None:
        """满页（= 250 条）应当继续翻页直到拿到短页或达到 cap。"""
        call_offsets: list[int] = []

        def fake_fetch_page(exchanges, *, offset, proxy):
            call_offsets.append(offset)
            if offset == 0:
                return [
                    {"symbol": f"SYM{i:03d}", "longName": f"Test {i}", "exchange": "NMS"}
                    for i in range(250)
                ]
            return [{"symbol": "TAIL", "longName": "Tail", "exchange": "NMS"}]

        with patch.object(
            data_mod,
            "_fetch_page_with_backoff",
            side_effect=fake_fetch_page,
        ):
            entries = data_mod.fetch_market_universe("US")

        # 满页后翻页一次再遇到短页终止
        self.assertEqual(call_offsets, [0, 250])
        self.assertEqual(entries[0]["symbol"], "SYM000")
        self.assertEqual(entries[-1]["symbol"], "TAIL")

    def test_prefetches_larger_candidate_pool_and_reorders_by_liquidity(self) -> None:
        """达到单页以上规模时，应先多抓候选，再让高流动性标的优先进入前排。"""
        call_offsets: list[int] = []

        def fake_fetch_page(exchanges, *, offset, proxy):
            call_offsets.append(offset)
            if offset == 0:
                return [
                    {
                        "symbol": f"LOW{i:03d}",
                        "longName": f"Low {i}",
                        "exchange": "NMS",
                        "regularMarketPrice": 2.0,
                        "regularMarketVolume": 800_000,
                        "marketCap": 300_000_000,
                    }
                    for i in range(250)
                ]
            return [
                {
                    "symbol": "LATE",
                    "longName": "Late Winner",
                    "exchange": "NMS",
                    "regularMarketPrice": 180.0,
                    "regularMarketVolume": 15_000_000,
                    "marketCap": 2_500_000_000_000,
                }
            ]

        with patch.object(
            data_mod,
            "_fetch_page_with_backoff",
            side_effect=fake_fetch_page,
        ):
            entries = data_mod.fetch_market_universe("US", max_symbols=250)

        self.assertEqual(call_offsets, [0, 250])
        self.assertEqual(len(entries), 250)
        self.assertEqual(entries[0]["symbol"], "LATE")

    def test_filters_out_obvious_low_liquidity_candidates(self) -> None:
        """价格 / 成交量 / 市值明显不合格的标的，不应进入最终候选池。"""

        def fake_fetch_page(exchanges, *, offset, proxy):
            return [
                {
                    "symbol": "GOOD",
                    "longName": "Good Co",
                    "exchange": "NMS",
                    "regularMarketPrice": 88.0,
                    "regularMarketVolume": 2_400_000,
                    "marketCap": 8_000_000_000,
                },
                {
                    "symbol": "JUNK",
                    "longName": "Junk Co",
                    "exchange": "NMS",
                    "regularMarketPrice": 0.24,
                    "regularMarketVolume": 8_000,
                    "marketCap": 12_000_000,
                },
            ]

        with patch.object(
            data_mod,
            "_fetch_page_with_backoff",
            side_effect=fake_fetch_page,
        ):
            entries = data_mod.fetch_market_universe("US", max_symbols=20)

        self.assertEqual([entry["symbol"] for entry in entries], ["GOOD"])

    def test_propagates_non_rate_limit_error(self) -> None:
        def fake_fetch_page(exchanges, *, offset, proxy):
            raise ValueError("boom")

        # 替换最底层 _fetch_page，让 fetch_market_universe 的外层 except 命中
        with patch.object(
            data_mod,
            "_fetch_page",
            side_effect=fake_fetch_page,
        ):
            with self.assertRaises(RuntimeError) as ctx:
                data_mod.fetch_market_universe("US")
        self.assertIn("US @ offset", str(ctx.exception))

    def test_rate_limit_backoff_retries_then_raises(self) -> None:
        attempts = {"count": 0}

        def fake_fetch_page(exchanges, *, offset, proxy):
            attempts["count"] += 1
            raise RuntimeError("HTTP 429 Too Many Requests")

        # 直接测内部带退避的辅助函数
        with patch.object(data_mod, "_fetch_page", side_effect=fake_fetch_page), patch.object(
            data_mod.time, "sleep"
        ) as mock_sleep:
            with self.assertRaises(RuntimeError) as ctx:
                data_mod._fetch_page_with_backoff(("NMS", "NYQ"), offset=0, proxy=None)
        # 1 次首试 + 3 次退避重试 = 4 次
        self.assertEqual(attempts["count"], 4)
        # 退避节拍 = 5/10/20
        self.assertEqual(mock_sleep.call_args_list[0].args, (5.0,))
        self.assertEqual(mock_sleep.call_args_list[1].args, (10.0,))
        self.assertEqual(mock_sleep.call_args_list[2].args, (20.0,))
        # 限流文案应包含可读的中文提示与代理端口，便于前端直接展示
        message = str(ctx.exception)
        self.assertIn("限流", message)
        self.assertIn("429", message)
        self.assertIn("7897", message)

    def test_rate_limit_error_from_fetch_market_universe_uses_unified_message(self) -> None:
        """外层 fetch_market_universe 捕获限流异常时应改写为统一中文文案。"""

        def fake_fetch_page(exchanges, *, offset, proxy):
            raise RuntimeError("Too Many Requests. Rate limited. Try after a while.")

        with patch.object(data_mod, "_fetch_page", side_effect=fake_fetch_page), patch.object(
            data_mod.time, "sleep"
        ):
            with self.assertRaises(RuntimeError) as ctx:
                data_mod.fetch_market_universe("US", max_symbols=5)
        message = str(ctx.exception)
        self.assertIn("限流", message)
        self.assertIn("429", message)
        # 不应再透传英文 Rate limited 原文作为主消息
        self.assertNotIn("US @ offset", message)

    def test_list_supported_markets(self) -> None:
        self.assertEqual(data_mod.list_supported_markets(), ("US", "HK", "CN", "JP"))

    def test_build_query_for_exchanges_uses_eq_for_single(self) -> None:
        """回归测试：原 'eq_exchange' 字段名无效，应改用 'exchange' 单值走 eq。"""
        query = data_mod._build_query_for_exchanges(("HKG",))
        # EQ 形态：operands 长度 2 = [field, value]
        query_dict = query.to_dict()
        self.assertEqual(query_dict["operator"], "EQ")
        self.assertEqual(query_dict["operands"], ["exchange", "HKG"])

    def test_build_query_for_exchanges_uses_is_in_for_multi(self) -> None:
        """回归测试：US 等多交易所市场应走 is-in（yfinance 0.2.65 内部转成 OR-EQ）。"""
        query = data_mod._build_query_for_exchanges(("NMS", "NYQ"))
        query_dict = query.to_dict()
        # yfinance 0.2.65 的 IS-IN 在 to_dict 里被转成 OR of EQ：
        # {"operator": "OR", "operands": [{"operator": "EQ", "operands": ["exchange", "NMS"]}, ...]}
        self.assertEqual(query_dict["operator"], "OR")
        eq_operands = [op["operands"] for op in query_dict["operands"]]
        self.assertEqual(
            sorted(tuple(op) for op in eq_operands),
            [("exchange", "NMS"), ("exchange", "NYQ")],
        )

    def test_fetch_page_does_not_use_deprecated_eq_exchange(self) -> None:
        """回归测试：调用 yf.screen 时不能用 'eq_exchange' 字段。"""
        captured: dict = {}

        class _Resp:
            def get(self, _key: str) -> list:
                return []

        def fake_screen(*, query, offset, size):
            captured["query"] = query
            captured["offset"] = offset
            captured["size"] = size
            return _Resp()

        with patch.object(yf, "screen", side_effect=fake_screen), patch.object(
            yf, "set_config"
        ):
            data_mod._fetch_page(("NMS", "NYQ"), offset=0, proxy=None)

        query_dict = captured["query"].to_dict()
        # 反解出 dict 字符串里不能出现 'eq_exchange'
        self.assertNotIn("eq_exchange", str(query_dict))


class ServiceSignatureTests(unittest.TestCase):
    """回归测试：service.refresh_market_universe 必须接受 ``market=`` 关键词。"""

    def test_refresh_accepts_market_keyword(self) -> None:
        import inspect

        from strategy_studio.domains.market_data import universe_service as service

        sig = inspect.signature(service.refresh_market_universe)
        # 第一个位置参数应当叫 market（而不是 market_code），与 API / CLI 对齐
        first_param = next(iter(sig.parameters.values()))
        self.assertEqual(first_param.name, "market")


if __name__ == "__main__":
    unittest.main()
