from datetime import datetime, timedelta

import pytest

from strategy_studio.core.logging import _DateRoutedSink


@pytest.mark.parametrize("order", [("main", "business", "worker"), ("worker", "business", "main")])
def test_retention_is_independent_of_sink_order_and_preserves_other_files(tmp_path, order):
    now = datetime(2026, 10, 30)
    dates = {}
    for age in (14, 20, 30, 31):
        directory = tmp_path / (now - timedelta(days=age)).strftime("%Y-%m-%d")
        directory.mkdir()
        for category in order:
            (directory / f"{category}.log").write_text(category)
        dates[age] = directory
    (dates[31] / "audit.txt").write_text("owned by another tool")
    for category in order:
        sink = _DateRoutedSink(category, tmp_path, 14 if category == "main" else 30, clock=lambda: now)
        try:
            sink("today\n")
        finally:
            sink.close()
    assert (dates[14] / "main.log").exists()
    for age in (20, 30):
        assert not (dates[age] / "main.log").exists()
        assert (dates[age] / "business.log").exists()
        assert (dates[age] / "worker.log").exists()
    assert list(dates[31].iterdir()) == [dates[31] / "audit.txt"]


def test_cross_day_removes_empty_expired_directory(tmp_path):
    now = datetime(2026, 10, 30)
    old = tmp_path / "2026-10-16"
    old.mkdir()
    (old / "http.log").write_text("boundary")
    sink = _DateRoutedSink("http", tmp_path, 14, clock=lambda: now)
    try:
        sink("day one\n")
        assert old.exists()
        now += timedelta(days=1)
        sink("day two\n")
        assert not old.exists()
    finally:
        sink.close()
