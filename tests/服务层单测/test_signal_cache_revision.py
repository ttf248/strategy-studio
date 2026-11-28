from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from strategy_studio.api.app import create_app
from strategy_studio.domains.signals import query_api


@pytest.fixture(autouse=True)
def reset_revision():
    query_api._cache_revision = None
    query_api._invalidate_query_caches()
    yield
    query_api._cache_revision = None
    query_api._invalidate_query_caches()


def test_visibility_token_tracks_transactionally_committed_revision_shards():
    session = MagicMock()
    session.get_bind.return_value.dialect.name = "postgresql"
    initial = [(shard, 0) for shard in range(64)]
    changed = [*initial]
    changed[13] = (13, 1)
    session.execute.return_value.all.side_effect = [initial, initial, initial, changed]
    with patch.object(query_api, "open_session") as factory:
        factory.return_value.__enter__.return_value = session
        tokens = [query_api.latest_signal_data_version() for _ in range(4)]
    assert tokens[0] == tokens[1] == tokens[2]
    assert tokens[3] != tokens[0]
    assert all(0 < value < 2**53 for value in tokens)
    assert session.scalar.call_count == 0
    assert session.execute.call_count == 4


def test_changed_revision_invalidates_search_curve_and_benchmark_caches():
    query_api._cache_revision = 7
    query_api._benchmark_bars_cache.set("test", ["old"])
    with patch.object(query_api, "latest_signal_data_version", return_value=8), \
         patch.object(query_api, "invalidate_recent_segments_dataset_cache") as invalidate, \
         patch.object(query_api, "fetch_recent_signal_segments", return_value={"items": []}):
        assert query_api.fetch_signal_segment_search({})["data_version"] == 8
        assert invalidate.call_count == 1
        assert query_api._benchmark_bars_cache.get("test") is None


def test_revision_is_stable_when_database_returns_shards_in_different_order():
    session = MagicMock()
    session.get_bind.return_value.dialect.name = "postgresql"
    rows = [(shard, shard * 3) for shard in range(64)]
    session.execute.return_value.all.side_effect = [rows, list(reversed(rows))]
    with patch.object(query_api, "open_session") as factory:
        factory.return_value.__enter__.return_value = session
        assert query_api.latest_signal_data_version() == query_api.latest_signal_data_version()


def test_non_postgresql_versions_remain_disabled():
    session = MagicMock()
    session.get_bind.return_value.dialect.name = "sqlite"
    with patch.object(query_api, "open_session") as factory:
        factory.return_value.__enter__.return_value = session
        assert query_api.latest_signal_data_version() == 0
    session.execute.assert_not_called()


def test_commit_during_query_discards_old_result_and_retries():
    with patch.object(query_api, "latest_signal_data_version", side_effect=[7, 8, 8, 8]), \
         patch.object(query_api, "fetch_recent_signal_segments", side_effect=[{"items": ["old"]}, {"items": ["new"]}]):
        result = query_api.fetch_signal_segment_search({})
    assert result["items"] == ["new"] and result["data_version"] == 8


def test_continuous_writes_bound_retry_instead_of_returning_mixed_result():
    with patch.object(query_api, "latest_signal_data_version", side_effect=[7, 8, 8, 9]), \
         patch.object(query_api, "fetch_recent_signal_segments", return_value={}) as read:
        with pytest.raises(query_api.StaleSignalDataVersion):
            query_api.fetch_signal_segment_search({})
    assert read.call_count == 2


@pytest.mark.parametrize("read", [query_api.fetch_signal_segment_equity, query_api.fetch_signal_segment_trades])
def test_dependent_queries_reject_previous_revision(read):
    with patch.object(query_api, "latest_signal_data_version", return_value=9):
        with pytest.raises(query_api.StaleSignalDataVersion):
            read({"data_version": 8})


def test_benchmark_prices_are_reused_without_mutating_cached_curve():
    curve = {"points": [{"time": "2026-01-01"}, {"time": "2026-02-01"}]}
    with patch.object(query_api, "latest_signal_data_version", return_value=9), \
         patch.object(query_api, "fetch_recent_signal_segment_equity_curve", return_value=curve), \
         patch.object(query_api, "fetch_price_bars", return_value=[{"close": 100}]) as prices:
        first = query_api.fetch_signal_segment_equity({})
        assert query_api.fetch_signal_segment_equity({}) == first
        assert prices.call_count == 1
        assert "benchmark_bars" not in curve


def test_options_etag_tracks_content_even_when_data_version_does_not_change():
    client = TestClient(create_app())
    with patch("strategy_studio.api.routes.platform.fetch_signal_segment_options_uc", return_value={"data_version": 1, "presets": []}) as options:
        initial = client.get("/api/signals/segments/options")
        assert initial.headers["cache-control"] == "private, no-cache"
        etag = initial.headers["etag"]
        unchanged = client.get("/api/signals/segments/options", headers={"If-None-Match": "W/" + etag})
        assert unchanged.status_code == 304 and unchanged.content == b""
        options.return_value = {"data_version": 1, "presets": [{"id": 1}]}
        changed = client.get("/api/signals/segments/options", headers={"If-None-Match": etag})
        assert changed.status_code == 200 and changed.headers["etag"] != etag


@pytest.mark.parametrize("path,method", [("search", "search"), ("equity-curve/query", "equity"), ("trade-records/query", "trades")])
def test_version_conflict_is_409_for_every_query(path, method):
    with patch(f"strategy_studio.api.routes.platform.fetch_signal_segment_{method}_uc", side_effect=query_api.StaleSignalDataVersion("数据版本已从 1 更新为 2")):
        response = TestClient(create_app()).post("/api/signals/segments/" + path, json={})
    assert response.status_code == 409
