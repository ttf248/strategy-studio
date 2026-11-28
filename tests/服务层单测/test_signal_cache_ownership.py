from strategy_studio.domains.signals import equity_queries, query_api, query_cache, segment_queries


def test_revision_invalidation_clears_both_query_datasets():
    segments = query_cache._recent_segments_dataset_cache
    equity = query_cache._equity_curve_dataset_cache
    assert segment_queries._recent_segments_dataset_cache is segments
    assert equity_queries._equity_curve_dataset_cache is equity
    segments.set("ownership-test", {"items": [1]})
    equity.set("ownership-test", {"points": [2]})
    query_api._invalidate_query_caches()
    assert segments.get("ownership-test") is None
    assert equity.get("ownership-test") is None
