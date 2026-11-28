"""应用层可以被 API、CLI 和后台宿主独立加载。"""
import ast
from pathlib import Path
import pickle

from strategy_studio.application.tasks.models import MarketSignalPipelineTaskConfig


def test_application_does_not_import_cli():
    root = Path(__file__).resolve().parents[2] / "strategy_studio/application"
    for path in root.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8-sig"))):
            if isinstance(node, ast.ImportFrom):
                assert not (node.module or "").startswith("strategy_studio.cli"), path
            elif isinstance(node, ast.Import):
                assert not any(a.name.startswith("strategy_studio.cli") for a in node.names), path


def test_task_model_survives_process_serialization():
    task = MarketSignalPipelineTaskConfig(kind="market_signal_pipeline", name="daily", symbol_pool="hstech", market=None)
    assert pickle.loads(pickle.dumps(task)) == task
