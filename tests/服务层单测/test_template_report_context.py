"""模板页消费字段、读取窗口及静态 API 路由的真实查询回归。"""
from unittest.mock import patch

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import event

from strategy_studio.domains.backtests import service as backtests
from strategy_studio.domains.templates import service as templates
from tools.measure_template_report_context import project_legacy_reports, report_context_database


@pytest.mark.parametrize("count", [0, 1, 30, 250])
def test_context_matches_template_fields_without_loading_report_entities(count):
    with report_context_database(count) as (factory, engine):
        with patch.object(backtests, "managed_session", factory):
            expected = project_legacy_reports(backtests.fetch_reports(limit=200))
        statements, selections, hydrated = [], [], []

        def on_sql(_connection, _cursor, statement, _parameters, context, _executemany):
            statements.append(statement)
            selections.append(list(context.compiled.statement.selected_columns.keys()))

        def on_load(_session, instance):
            hydrated.append(type(instance).__name__)

        event.listen(engine, "after_cursor_execute", on_sql)
        event.listen(factory, "loaded_as_persistent", on_load)
        try:
            with patch.object(templates, "open_session", factory):
                actual = templates.fetch_template_report_context()
            assert actual == expected
            assert len(actual) <= 200
            assert all((row["id"] - 1) % 13 != 0 for row in actual)
            assert hydrated == []
            assert len(statements) == 1
            assert selections == [["id", "symbol", "interval", "strategy_kind", "report_name", "created_at", "validation_net_return_pct"]]
            assert "parameters_json" not in statements[0]
            assert "artifacts_json" not in statements[0]
            if count == 250:
                assert len(actual) == 200
        finally:
            event.remove(engine, "after_cursor_execute", on_sql)
            event.remove(factory, "loaded_as_persistent", on_load)


def test_context_retains_zero_string_missing_and_legacy_metric_meaning():
    with report_context_database(30) as (factory, _), patch.object(templates, "open_session", factory):
        by_id = {row["id"]: row for row in templates.fetch_template_report_context()}
    assert by_id[17]["validation_net_return_pct"] == 0
    assert by_id[7]["validation_net_return_pct"] == "7.25"
    assert by_id[3]["validation_net_return_pct"] == 13.25
    assert by_id[2]["validation_net_return_pct"] == -12.5
    assert by_id[5]["validation_net_return_pct"] is None
    # 页面原先只读 validation，不应在投影优化中改取 performance 的 99。
    assert by_id[6]["validation_net_return_pct"] is None
    assert by_id[18]["report_name"] == ""


def test_template_context_use_case_delegates_without_changing_response():
    from strategy_studio.application.use_cases import templates as use_cases

    rows = [{"id": 3, "validation_net_return_pct": 0}]
    with patch.object(use_cases, "_domain_fetch_template_report_context", return_value=rows) as fetch:
        assert use_cases.fetch_template_report_context() is rows
    fetch.assert_called_once_with()


def test_context_route_precedes_integer_template_id_and_keeps_detail_route():
    from strategy_studio.api.app import create_app
    from strategy_studio.api.routes import backtests as routes

    rows = [{"id": 3, "validation_net_return_pct": "7.25"}]
    with patch.object(routes, "fetch_template_report_context", return_value=rows) as context, patch.object(
        routes, "get_strategy_template_detail", return_value={"id": 7},
    ) as detail:
        with TestClient(create_app()) as client:
            response = client.get("/api/templates/report-context")
            assert response.status_code == 200
            assert response.json() == rows
            assert client.get("/api/templates/7").json() == {"id": 7}
    context.assert_called_once_with()
    detail.assert_called_once_with(template_id=7)
