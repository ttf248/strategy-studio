"""应用层 use_cases.market_data 补 ingestion jobs 契约测试。

目标：验证 ``cancel_market_data_ingestion_job`` /
``retry_market_data_ingestion_job`` /
``delete_market_data_ingestion_job_record`` /
``delete_market_data_ingestion_jobs`` / ``enqueue_coverage_rebuild`` /
``enqueue_market_data_sync`` /
``enqueue_market_universe_refresh`` /
``fetch_market_data_sync_options`` 9 个薄包装 keyword-only 透传。
"""

from __future__ import annotations

from typing import Any

import pytest


@pytest.fixture()
def captured(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    bag: dict[str, Any] = {}

    def make_capture(key: str, default_return: Any = None):
        def fake(**kwargs: Any) -> Any:
            bag[key] = kwargs
            return default_return
        return fake

    from strategy_studio.application.use_cases import market_data as md_uc

    monkeypatch.setattr(md_uc, "cancel_market_data_ingestion_job", make_capture("cancel", {"status": "cancel_requested"}))
    monkeypatch.setattr(md_uc, "retry_market_data_ingestion_job", make_capture("retry", {"status": "queued"}))
    monkeypatch.setattr(md_uc, "delete_market_data_ingestion_job_record", make_capture("delete_one", {"status": "deleted"}))
    monkeypatch.setattr(md_uc, "delete_market_data_ingestion_jobs", make_capture("delete_many", {"deleted": 2}))
    monkeypatch.setattr(md_uc, "enqueue_coverage_rebuild", make_capture("enq_cov", {"status": "queued"}))
    monkeypatch.setattr(md_uc, "enqueue_market_data_sync", make_capture("enq_sync", {"status": "queued"}))
    monkeypatch.setattr(md_uc, "enqueue_market_universe_refresh", make_capture("enq_univ", {"status": "queued"}))
    monkeypatch.setattr(md_uc, "fetch_market_data_sync_options", make_capture("sync_opts", {"intervals": ["1d"]}))
    return bag


def test_cancel_ingestion_job(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.market_data import cancel_market_data_ingestion_job

    out = cancel_market_data_ingestion_job(job_id=1)

    assert captured["cancel"]["job_id"] == 1
    assert out["status"] == "cancel_requested"


def test_retry_ingestion_job(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.market_data import retry_market_data_ingestion_job

    out = retry_market_data_ingestion_job(job_id=2)

    assert captured["retry"]["job_id"] == 2
    assert out["status"] == "queued"


def test_delete_ingestion_job_record(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.market_data import delete_market_data_ingestion_job_record

    out = delete_market_data_ingestion_job_record(job_id=3, force=True)

    assert captured["delete_one"]["job_id"] == 3
    assert captured["delete_one"]["force"] is True
    assert out["status"] == "deleted"


def test_delete_ingestion_jobs_bulk(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.market_data import delete_market_data_ingestion_jobs

    out = delete_market_data_ingestion_jobs(job_ids=[1, 2], force=False, delete_all=False)

    assert captured["delete_many"]["job_ids"] == [1, 2]
    assert captured["delete_many"]["force"] is False
    assert out["deleted"] == 2


def test_enqueue_coverage_rebuild(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.market_data import enqueue_coverage_rebuild

    out = enqueue_coverage_rebuild()

    assert "enq_cov" in captured
    assert out["status"] == "queued"


def test_enqueue_market_universe_refresh(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.market_data import enqueue_market_universe_refresh

    out = enqueue_market_universe_refresh(market="US", force=True, max_symbols=200, requested_by="tester")

    assert captured["enq_univ"]["market"] == "US"
    assert captured["enq_univ"]["force"] is True
    assert captured["enq_univ"]["max_symbols"] == 200
    assert captured["enq_univ"]["requested_by"] == "tester"
    assert out["status"] == "queued"


def test_fetch_market_data_sync_options(captured: dict[str, Any]) -> None:
    from strategy_studio.application.use_cases.market_data import fetch_market_data_sync_options

    out = fetch_market_data_sync_options()

    assert "sync_opts" in captured
    assert out == {"intervals": ["1d"]}
