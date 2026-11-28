"""标的池域（symbols）。

- :mod:`.service`（原 services/symbol_pools.py）：CRUD 与加载默认池
  （nasdaq_100 / csi_300 / csi_a500 / a_share_ai_chain_2026_hot /
  cn_hk_ev_chain_2026_focus / hstech 等）。
- :mod:`.market_rules`（原 data/market_rules.py）：交易单位 / 最小手数 /
  复权规则等本市场口径常量。
- :mod:`.symbol_pools_snapshot.json`：默认标的池的种子配置，由
  :func:`strategy_studio.domains.symbols.service.load_symbol_pool_snapshot`
  读取。

与行情数据域（:mod:`strategy_studio.domains.market_data`）的关系：
- 行情域的"按标的池 / 市场同步"接口消费本域提供的 SymbolSpec 列表；
- 本域只关心"用户配置的池里有哪些标的"，不直接做行情下载。
"""
