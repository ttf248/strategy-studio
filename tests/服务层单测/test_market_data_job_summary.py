from __future__ import annotations

from types import SimpleNamespace

from strategy_studio.domains.market_data.job_summary import (
    aggregate_child_timing_summary,
    child_skipped_symbol_samples,
    final_status_from_item_statuses,
    normalize_child_job_ids,
    skipped_symbol_samples,
    summarize_ingestion_children,
    summary_failure_counts,
)


def test_summary_failure_counts_recurses_workflow_results() -> None:
    summary = {
        "workflow_results": [
            {"symbols_failed": 2},
            {"symbols_derivative_failed": 1},
            {"workflow_results": [{"symbols_skipped_by_process_date": 3}]},
        ]
    }

    assert summary_failure_counts(summary) == {
        "symbols_failed": 2,
        "symbols_derivative_failed": 1,
        "symbols_skipped": 3,
    }


def test_skipped_symbol_samples_reads_all_known_fields_once() -> None:
    summary = {
        "skipped_symbol_samples": ["AAA", "BBB"],
        "download_skipped_symbols_by_watermark": "BBB, CCC",
        "workflow_results": [{"skipped_symbols_by_process_date": ["DDD"]}],
    }

    assert skipped_symbol_samples(summary, limit=4) == ["AAA", "BBB", "CCC", "DDD"]


def test_summarize_ingestion_children_separates_failure_types() -> None:
    children = [
        SimpleNamespace(status="failed", summary_json={}, error_message="Yahoo 下载失败"),
        SimpleNamespace(status="failed", summary_json={}, error_message="派生计算失败"),
        SimpleNamespace(status="skipped", summary_json={}, error_message=""),
        SimpleNamespace(status="running", summary_json={"symbols_failed": 5}, error_message=""),
    ]

    worker_counts = summarize_ingestion_children(
        children,
        terminal_statuses={"failed", "skipped", "succeeded"},
        success_statuses={"succeeded", "skipped"},
    )
    cli_counts = summarize_ingestion_children(
        children,
        terminal_statuses={"failed", "skipped", "succeeded"},
        success_statuses={"succeeded", "skipped"},
        include_non_terminal_summary_counts=True,
        count_skipped_status=False,
    )

    assert worker_counts == {
        "symbols_failed": 1,
        "symbols_derivative_failed": 1,
        "symbols_skipped": 1,
    }
    assert cli_counts == {
        "symbols_failed": 6,
        "symbols_derivative_failed": 1,
        "symbols_skipped": 0,
    }


def test_child_helpers_and_final_status() -> None:
    children = [
        SimpleNamespace(summary_json={"skipped_symbol_samples": ["AAA"]}),
        SimpleNamespace(
            summary_json={
                "symbol_timings": [{"symbol": "AAA", "total_seconds": 1.2}],
                "timing": {"frame_seconds": 0.1, "indicator_seconds": 0.2},
            }
        ),
    ]

    assert normalize_child_job_ids(["1", 1, "bad", 0, 2]) == [1, 2]
    assert child_skipped_symbol_samples(children) == ["AAA"]
    assert aggregate_child_timing_summary(children) == {
        "symbol_timings": [{"symbol": "AAA", "total_seconds": 1.2}],
        "sub_stage_timing": {
            "frame_seconds": 0.1,
            "indicator_seconds": 0.2,
            "signal_seconds": 0.0,
            "bulk_load_seconds": 0.0,
        },
    }
    assert final_status_from_item_statuses(["succeeded", "partially_failed"], default_completed_status="succeeded") == "partially_failed"
    assert final_status_from_item_statuses(["succeeded"], default_completed_status="completed") == "completed"
