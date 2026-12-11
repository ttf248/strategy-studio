from unittest.mock import patch

import pytest
from sqlalchemy import event

from strategy_studio.domains.reports import queries as service
from tools.measure_report_queries import report_database


@pytest.mark.parametrize("runs", [12, 120])
@pytest.mark.parametrize("report_id,full,budget", [(1, False, 3), (1, True, 6), (2, False, 2), (2, True, 5), (99999, False, 1)])
def test_report_window_queries_are_bounded_and_preserve_content(runs, report_id, full, budget):
    with report_database(runs=runs) as (factory, engine):
        queries = []
        def count(_conn, _cursor, statement, *_args):
            queries.append(statement)
        event.listen(engine, "after_cursor_execute", count)
        try:
            with patch.object(service, "managed_session", factory):
                result = (service.fetch_report_detail if full else service.fetch_report_initial_detail)(report_id)
            if report_id == 99999:
                assert result is None
            else:
                assert result["id"] == report_id
                assert result["experiment_id"] == (1 if report_id == 1 else None)
                windows = result["windows"]
                assert len(windows) == (runs // 6 if report_id == 1 else 1)
                assert [item["validation_start"] for item in windows] == sorted(item["validation_start"] for item in windows)
                if report_id == 1:
                    window_queries = [sql for sql in queries if "strategy_experiment_runs.run_label" in sql]
                    assert len(window_queries) == 1
                    assert "parameters_json" not in window_queries[0]
                    assert "artifacts_json" not in window_queries[0]
                    assert "request_payload_json" not in window_queries[0]
                    assert [item["report_id"] for item in windows] == list(reversed([1 + 3 * index for index in range(runs // 6)]))
                    first_window = next(item for item in windows if item["report_id"] == 1)
                    assert first_window["net_return_pct"] == -4
                    assert first_window["run_label"] == "单元 0"
                    assert first_window["trade_count"] is None  # 保留既有窗口序列化的零值口径。
                    assert first_window["peak_return_pct_in_window"] == 1
                    assert len(result["trades"]) == int(full)
                    assert len(result["equity_curve"]) == int(full)
                    assert len(result["events"]) == int(full)
            assert len(queries) <= budget, f"报告读取触发 {len(queries)} 条 SQL，预算 {budget}"
        finally:
            event.remove(engine, "after_cursor_execute", count)
