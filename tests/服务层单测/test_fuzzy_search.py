from unittest.mock import MagicMock, patch

from strategy_studio.domains.market_data.adapters.yahoo import search_symbols
from strategy_studio.domains.symbols.fuzzy_search import (
    enrich_instrument_aliases,
    expand_remote_lookup_queries,
    fuzzy_match_score,
)


def test_fuzzy_match_supports_code_chinese_english_and_subsequence():
    aliases = enrich_instrument_aliases("510300.SS", "沪深300ETF华泰柏瑞", ("Huatai-PineBridge CSI 300 ETF",))
    fields = ("510300.SS", "沪深300ETF华泰柏瑞", "SSE", *aliases)

    exact = fuzzy_match_score("510300.SS", *fields)
    compact_code = fuzzy_match_score("510300ss", *fields)
    prefix_code = fuzzy_match_score("5103", *fields)
    chinese_multi = fuzzy_match_score("沪深 柏瑞", *fields)
    chinese_subseq = fuzzy_match_score("沪深柏瑞", *fields)
    english_alias = fuzzy_match_score("huatai csi", *fields)
    fullwidth = fuzzy_match_score("５１０３００", *fields)

    assert exact is not None and compact_code is not None and prefix_code is not None
    assert chinese_multi is not None and chinese_subseq is not None
    assert english_alias is not None and fullwidth is not None
    assert exact >= prefix_code > chinese_subseq
    assert fuzzy_match_score("不存在的股票", *fields) is None


def test_cross_language_aliases_match_between_chinese_and_english():
    aapl_aliases = enrich_instrument_aliases("AAPL", "Apple Inc. Common Stock")
    assert fuzzy_match_score("苹果", "AAPL", "Apple Inc. Common Stock", *aapl_aliases) is not None
    assert fuzzy_match_score("apple", "AAPL", "Apple Inc. Common Stock", *aapl_aliases) is not None
    assert fuzzy_match_score("aapl", "AAPL", "Apple Inc. Common Stock", *aapl_aliases) is not None

    xiaomi_aliases = enrich_instrument_aliases("1810.HK", "小米集团-W", ("Xiaomi Corporation",))
    assert fuzzy_match_score("1810hk", "1810.HK", "小米集团-W", *xiaomi_aliases) is not None
    assert fuzzy_match_score("xiaomi", "1810.HK", "小米集团-W", *xiaomi_aliases) is not None
    assert fuzzy_match_score("小米", "1810.HK", "小米集团-W", *xiaomi_aliases) is not None


def test_expand_remote_lookup_queries_and_yahoo_chinese_fallback():
    expanded = expand_remote_lookup_queries("英伟达")
    assert "NVDA" in expanded

    def fake_search(*, query, **_kwargs):
        mock = MagicMock()
        if query == "NVDA":
            mock.quotes = [
                {
                    "symbol": "NVDA",
                    "shortname": "NVIDIA Corporation",
                    "longname": "NVIDIA Corporation",
                    "exchange": "NMS",
                    "exchDisp": "NASDAQ",
                    "quoteType": "EQUITY",
                    "typeDisp": "Equity",
                    "score": 99999,
                }
            ]
        else:
            mock.quotes = []
        return mock

    with patch("strategy_studio.domains.market_data.adapters.yahoo.yf.Search", side_effect=fake_search), patch(
        "strategy_studio.domains.market_data.adapters.yahoo.yf.set_config"
    ):
        results = search_symbols("英伟达", max_results=5)
    assert len(results) == 1
    assert results[0]["symbol"] == "NVDA"
