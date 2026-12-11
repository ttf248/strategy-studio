"""处理水印域（watermarks）。

- :mod:`.service`（原 services/processing_watermarks.py，80 行）：按
  ``domain + process_key`` 跟踪某个标的 / 序列当天是否已处理过；用于
  ``macro_sync`` 与 ``market_data pipeline`` 的"今日已完成跳过"逻辑。

依赖：
- 写入 :mod:`strategy_studio.persistence.repositories.processing_watermarks`。
"""