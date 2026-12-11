"""报告域（reports）。

- :mod:`.exports`（原 services/report_exports.py，521 行）：单报告 / 实验批次的
  PDF / CSV 渲染与流式下载入口。
- :mod:`.shares`（原 services/report_shares.py，91 行）：报告分享链接
  生成与撤销。
- :mod:`.artifacts`（原 services/user_artifacts_service.py，86 行）：用户
  收藏 / 笔记 / 列表等个人报告元数据。

报告数据本身（fetch_reports / serialize_report_summary 等）由
:mod:`strategy_studio.domains.backtests.service` 提供；本目录只负责
"展示与分发"环节。
"""