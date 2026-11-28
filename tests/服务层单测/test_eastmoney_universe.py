from __future__ import annotations

import unittest

from strategy_studio.domains.market_data.adapters import eastmoney_universe as adapter


class _Response:
    def __init__(self, payload: dict[str, object]) -> None:
        self.payload = payload

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict[str, object]:
        return self.payload


class _Session:
    def __init__(self, responses: dict[tuple[str, int], dict[str, object]]) -> None:
        self.responses = responses
        self.calls: list[tuple[str, int]] = []

    def get(self, _url: str, *, params: dict[str, object], **_kwargs) -> _Response:
        key = (str(params["fs"]), int(params["pn"]))
        self.calls.append(key)
        return _Response(self.responses[key])


class EastmoneyUniverseTests(unittest.TestCase):
    def test_marks_missing_market_cap_as_delisted(self) -> None:
        first = adapter.CN_A_SHARE_BOARD_FILTERS[0]
        session = _Session(
            {
                (first, 1): {
                    "data": {
                        "total": 2,
                        "diff": [
                            {"f12": "600000", "f14": "浦发银行", "f20": 123456789},
                            {"f12": "603996", "f14": "退市样例", "f20": "-"},
                        ],
                    }
                }
            }
        )

        entries = adapter.fetch_cn_a_share_universe(max_symbols=2, session=session)

        self.assertEqual([entry["symbol"] for entry in entries], ["600000.SS", "603996.SS"])
        self.assertEqual([entry["listing_status"] for entry in entries], ["active", "delisted"])

    def test_fetches_boards_pages_and_maps_yahoo_suffixes(self) -> None:
        filters = adapter.CN_A_SHARE_BOARD_FILTERS
        responses = {
            (filters[0], 1): {"data": {"total": 101, "diff": [{"f12": "600000", "f14": "浦发银行"}] * 100}},
            (filters[0], 2): {"data": {"total": 101, "diff": [{"f12": "600001", "f14": "示例沪股"}]}},
            (filters[1], 1): {"data": {"total": 1, "diff": [{"f12": "688001", "f14": "科创样例"}]}},
            (filters[2], 1): {"data": {"total": 1, "diff": [{"f12": "000001", "f14": "深发展"}]}},
            (filters[3], 1): {"data": {"total": 1, "diff": [{"f12": "300001", "f14": "创业样例"}]}},
            (filters[4], 1): {"data": {"total": 1, "diff": [{"f12": "920001", "f14": "北交样例"}]}},
        }
        session = _Session(responses)

        entries = adapter.fetch_cn_a_share_universe(session=session)

        self.assertEqual([entry["symbol"] for entry in entries], ["600000.SS", "600001.SS", "688001.SS", "000001.SZ", "300001.SZ", "920001.BJ"])
        self.assertEqual([entry["source"] for entry in entries], ["eastmoney"] * 6)
        self.assertIn((filters[0], 2), session.calls)

    def test_max_symbols_stops_before_later_boards(self) -> None:
        first = adapter.CN_A_SHARE_BOARD_FILTERS[0]
        session = _Session({(first, 1): {"data": {"total": 1, "diff": [{"f12": "600000", "f14": "浦发银行"}]}}})

        entries = adapter.fetch_cn_a_share_universe(max_symbols=1, session=session)

        self.assertEqual([entry["symbol"] for entry in entries], ["600000.SS"])
        self.assertEqual(session.calls, [(first, 1)])

    def test_bad_payload_raises_without_silent_empty_result(self) -> None:
        session = _Session({(adapter.CN_A_SHARE_BOARD_FILTERS[0], 1): {"data": {}}})
        with self.assertRaisesRegex(RuntimeError, "响应格式异常"):
            adapter.fetch_cn_a_share_universe(max_symbols=1, session=session)


class EastmoneyHkMainBoardUniverseTests(unittest.TestCase):
    """港股主板：f12 是 5 位数字代码，去掉前导 0 后拼 ``.HK`` 即 Yahoo 代码。"""

    def test_strips_leading_zero_and_appends_hk_suffix(self) -> None:
        session = _Session(
            {
                (adapter.HK_MAIN_BOARD_FILTER, 1): {
                    "data": {
                        "total": 3,
                        "diff": [
                            {"f12": "00700", "f14": "腾讯控股", "f20": 3500000000000},
                            {"f12": "09988", "f14": "阿里巴巴-W", "f20": 1500000000000},
                            {"f12": "01810", "f14": "小米集团-W", "f20": 250000000000},
                        ],
                    }
                }
            }
        )

        entries = adapter.fetch_hk_main_board_universe(session=session)

        self.assertEqual(
            [entry["symbol"] for entry in entries],
            ["0700.HK", "9988.HK", "1810.HK"],
        )
        self.assertEqual([entry["exchange"] for entry in entries], ["HK", "HK", "HK"])
        self.assertEqual([entry["listing_status"] for entry in entries], ["active"] * 3)
        self.assertEqual([entry["source"] for entry in entries], ["eastmoney"] * 3)

    def test_skips_invalid_codes(self) -> None:
        session = _Session(
            {
                (adapter.HK_MAIN_BOARD_FILTER, 1): {
                    "data": {
                        "total": 4,
                        "diff": [
                            {"f12": "123", "f14": "太短"},
                            {"f12": "123456", "f14": "太长"},
                            {"f12": "ABCDE", "f14": "字母代码"},
                            {"f12": "00001", "f14": "长江和记"},
                        ],
                    }
                }
            }
        )

        entries = adapter.fetch_hk_main_board_universe(session=session)

        self.assertEqual([entry["symbol"] for entry in entries], ["0001.HK"])

    def test_max_symbols_stops_at_cap(self) -> None:
        session = _Session(
            {
                (adapter.HK_MAIN_BOARD_FILTER, 1): {
                    "data": {
                        "total": 5,
                        "diff": [
                            {"f12": "00001", "f14": "长江和记"},
                            {"f12": "00002", "f14": "中电控股"},
                            {"f12": "00003", "f14": "香港中华煤气"},
                            {"f12": "00005", "f14": "汇丰控股"},
                            {"f12": "00006", "f14": "电能实业"},
                        ],
                    }
                }
            }
        )

        entries = adapter.fetch_hk_main_board_universe(max_symbols=2, session=session)

        self.assertEqual([entry["symbol"] for entry in entries], ["0001.HK", "0002.HK"])

    def test_uses_hk_main_board_filter(self) -> None:
        session = _Session(
            {
                (adapter.HK_MAIN_BOARD_FILTER, 1): {
                    "data": {"total": 1, "diff": [{"f12": "00700", "f14": "腾讯控股"}]}
                }
            }
        )

        adapter.fetch_hk_main_board_universe(session=session)

        self.assertEqual(session.calls, [(adapter.HK_MAIN_BOARD_FILTER, 1)])

    def test_bad_payload_raises_without_silent_empty_result(self) -> None:
        session = _Session({(adapter.HK_MAIN_BOARD_FILTER, 1): {"data": {}}})
        with self.assertRaisesRegex(RuntimeError, "响应格式异常"):
            adapter.fetch_hk_main_board_universe(max_symbols=1, session=session)


if __name__ == "__main__":
    unittest.main()
