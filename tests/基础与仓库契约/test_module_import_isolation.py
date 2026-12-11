import subprocess
import sys

import pytest


@pytest.mark.parametrize(("profile", "forbidden"), [
    ("ops-only", ("pandas", "yfinance", "numba", "reportlab", "matplotlib",
                  "strategy_studio.domains.backtests", "strategy_studio.domains.dca", "strategy_studio.domains.signals")),
    ("dca-only", ("numba", "reportlab", "strategy_studio.domains.signals",
                  "strategy_studio.domains.backtests", "strategy_studio.domains.strategies")),
    ("report-viewer", ("numba", "strategy_studio.domains.backtests.execution",
                       "strategy_studio.core.workflow", "strategy_studio.domains.dca")),
])
def test_cold_start_import_isolation(profile, forbidden):
    result = subprocess.run([sys.executable, "-c", f"""
import sys
from strategy_studio.api.app import create_app
from strategy_studio.modules import resolve_module_graph
from strategy_studio.runtime.platform import PlatformRuntime, RuntimeOptions
graph = resolve_module_graph(cli_profile={profile!r})
create_app(PlatformRuntime(RuntimeOptions(module_graph=graph)), module_graph=graph).openapi()
unexpected = set({forbidden!r}) & sys.modules.keys()
assert not unexpected, unexpected
"""], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
