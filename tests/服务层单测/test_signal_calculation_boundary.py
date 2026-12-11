"""纯计算模块不依赖持久化，避免离线回测隐式加载数据库服务。"""
import ast
from pathlib import Path


def test_signal_calculation_does_not_import_storage_or_service():
    path = Path(__file__).resolve().parents[2] / "strategy_studio/domains/signals/calculation.py"
    forbidden = ("sqlalchemy", "strategy_studio.persistence", "strategy_studio.domains.signals.service")
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom):
            assert not (node.module or "").startswith(forbidden)
        elif isinstance(node, ast.Import):
            assert not any(alias.name.startswith(forbidden) for alias in node.names)
