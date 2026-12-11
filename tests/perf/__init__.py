"""性能测试子包。

仅供手工或 workflow_dispatch 触发；默认通过 ``tests/test-runtime.example.yaml``
里的 ``perf.enabled=false`` 关闭 ``unittest discover`` 自动收集，与 CI 主路径
完全解耦。
"""
