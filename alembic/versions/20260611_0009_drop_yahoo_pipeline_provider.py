"""drop yahoo_pipeline provider, add workflow_type

Revision ID: 20260611_0009
Revises: 20260610_0008
Create Date: 2026-06-11 17:00:00

设计要点
========

历史上 `data_providers` 表里同时维护了 `yahoo`（真实数据源）和
`yahoo_pipeline`（三周期 workflow 包装）。但 `yahoo_pipeline` 不是独立
数据源——它没有 series/aliases 关联，所有 `market_data_series` 仍然挂在
`yahoo` 下；它只是把 "1d/15m/1m 串行入队" 这个动作伪装成一个渠道，
让前端的"数据口径"桶、顶部状态栏的"登记渠道"卡都把它误识别为"第二个
渠道"。

本次迁移把它降级为 `DataIngestionJob.workflow_type` 字段：

- 新增 `data_ingestion_jobs.workflow_type` 列（`single` / `pipeline`），
  替代 `yahoo_pipeline` 这一伪 provider 的角色。
- 把现有 `provider_id` 指向 `yahoo_pipeline` 行的 `data_ingestion_jobs`
  与 `data_ingestion_job_items` 改写为 `yahoo` 行 id。
- 把历史 `data_ingestion_jobs.job_type` 形如 `yahoo_pipeline_*` 的行
  标记为 `workflow_type="pipeline"`，其余为 `single`。
- 清理 `data_providers` 表里的 `yahoo_pipeline` 行，让 channel 维度只剩
  Yahoo。

down 迁移按相反顺序恢复，保留 `yahoo_pipeline` 行结构以便回滚。
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20260611_0009"
down_revision = "20260610_0008"
branch_labels = None
depends_on = None


# 历史 yahoo_pipeline provider 在确保（ensure）时的原始元数据。
# 与 strategy_studio.services.sync._QUEUE_PROVIDER_DEFINITIONS["yahoo_pipeline"] 同步。
_LEGACY_YAHOO_PIPELINE_PROVIDER = {
    "provider_key": "yahoo_pipeline",
    "provider_name": "Yahoo 默认样本全周期链路",
    "provider_type": "workflow",
    "transport": "orchestration",
    "timezone": "UTC",
    "config_json": {
        "depends_on": ["yahoo"],
        "supports_intervals": ["all"],
        "pipeline_steps": ["yahoo:1d", "yahoo:15m", "yahoo:1m"],
        "default_symbol_set": "yahoo_global_active_100",
    },
}


def _resolve_provider_id(provider_key: str) -> int | None:
    """在 alembic 迁移内通过子查询拿到指定 provider_key 的 id，兼容空表。"""

    return op.get_bind().execute(
        sa.text("SELECT id FROM data_providers WHERE provider_key = :key"),
        {"key": provider_key},
    ).scalar()


def _execute(sql: sa.sql.expression.TextClause, params: dict[str, object]) -> None:
    """alembic 0.9+ 不再支持 op.execute(sql, params) 二元形式，统一走 bind.execute。"""

    op.get_bind().execute(sql, params)


def upgrade() -> None:
    bind = op.get_bind()

    # 1) 新增 workflow_type 列。PG 里 server_default 必须用 text 包装并显式引号。
    op.add_column(
        "data_ingestion_jobs",
        sa.Column(
            "workflow_type",
            sa.String(length=16),
            nullable=False,
            server_default=sa.text("'single'"),
        ),
    )
    op.create_index(
        "ix_data_ingestion_jobs_workflow_type",
        "data_ingestion_jobs",
        ["workflow_type"],
        unique=False,
    )

    # 2) 找到 yahoo_pipeline 与 yahoo 行的 id（如果不存在则 pipeline 步直接跳过）。
    pipeline_provider_id = _resolve_provider_id("yahoo_pipeline")
    yahoo_provider_id = _resolve_provider_id("yahoo")
    if pipeline_provider_id is None:
        # 没有 yahoo_pipeline 行意味着没历史数据，workflow_type 列已就位即完成任务。
        return
    if yahoo_provider_id is None:
        # 极端情况：yahoo 都不存在则直接报错，避免后续 FK 失效。
        raise RuntimeError("data_providers 表里找不到 yahoo 行，无法完成 provider_id 改写。")

    # 3) 把 data_ingestion_job_items.provider_id 指向 yahoo_pipeline 的改写为 yahoo。
    _execute(
        sa.text(
            """
            UPDATE data_ingestion_job_items
            SET provider_id = :yahoo_id
            WHERE provider_id = :pipeline_id
            """
        ),
        {"yahoo_id": yahoo_provider_id, "pipeline_id": pipeline_provider_id},
    )

    # 4) 把 data_ingestion_jobs.provider_id 指向 yahoo_pipeline 的改写为 yahoo，
    #    并按原 job_type 前缀回填 workflow_type。
    _execute(
        sa.text(
            """
            UPDATE data_ingestion_jobs
            SET provider_id = :yahoo_id,
                workflow_type = CASE
                    WHEN job_type LIKE 'yahoo_pipeline%' THEN 'pipeline'
                    ELSE 'single'
                END
            WHERE provider_id = :pipeline_id
            """
        ),
        {"yahoo_id": yahoo_provider_id, "pipeline_id": pipeline_provider_id},
    )

    # 5) 删除 data_providers 里的 yahoo_pipeline 行。
    _execute(
        sa.text("DELETE FROM data_providers WHERE provider_key = :key"),
        {"key": "yahoo_pipeline"},
    )

    # 6) 兼容性检查：清完后不应再有 workflow_type='single' 但 provider 指向已删行的孤儿 job。
    _execute(
        sa.text(
            """
            UPDATE data_ingestion_jobs
            SET provider_id = :yahoo_id
            WHERE provider_id NOT IN (SELECT id FROM data_providers)
            """
        ),
        {"yahoo_id": yahoo_provider_id},
    )


def downgrade() -> None:
    # 1) 还原 yahoo_pipeline 行（如果已经被删）。
    pipeline_provider_id = _resolve_provider_id("yahoo_pipeline")
    yahoo_provider_id = _resolve_provider_id("yahoo")
    if pipeline_provider_id is None:
        if yahoo_provider_id is None:
            raise RuntimeError("yahoo 行不存在，无法回滚：data_providers 缺少基准行。")
        _execute(
            sa.text(
                """
                INSERT INTO data_providers (
                    provider_key, provider_name, provider_type, transport, timezone, config_json, status
                ) VALUES (
                    :provider_key, :provider_name, :provider_type, :transport, :timezone, CAST(:config_json AS JSONB), 'active'
                )
                """
            ),
            {
                "provider_key": _LEGACY_YAHOO_PIPELINE_PROVIDER["provider_key"],
                "provider_name": _LEGACY_YAHOO_PIPELINE_PROVIDER["provider_name"],
                "provider_type": _LEGACY_YAHOO_PIPELINE_PROVIDER["provider_type"],
                "transport": _LEGACY_YAHOO_PIPELINE_PROVIDER["transport"],
                "timezone": _LEGACY_YAHOO_PIPELINE_PROVIDER["timezone"],
                "config_json": _sa_json_dumps(_LEGACY_YAHOO_PIPELINE_PROVIDER["config_json"]),
            },
        )
        pipeline_provider_id = _resolve_provider_id("yahoo_pipeline")

    # 2) 把 workflow_type='pipeline' 的 job 的 provider_id 改回 yahoo_pipeline。
    _execute(
        sa.text(
            """
            UPDATE data_ingestion_jobs
            SET provider_id = :pipeline_id
            WHERE workflow_type = 'pipeline'
              AND job_type LIKE 'yahoo_pipeline%'
            """
        ),
        {"pipeline_id": pipeline_provider_id},
    )

    # 3) 同步改写 job_items 的 provider_id。
    _execute(
        sa.text(
            """
            UPDATE data_ingestion_job_items AS items
            SET provider_id = :pipeline_id
            FROM data_ingestion_jobs AS jobs
            WHERE items.job_id = jobs.id
              AND jobs.workflow_type = 'pipeline'
              AND jobs.job_type LIKE 'yahoo_pipeline%'
              AND items.provider_id = :yahoo_id
            """
        ),
        {"pipeline_id": pipeline_provider_id, "yahoo_id": yahoo_provider_id},
    )

    # 4) 删 workflow_type 索引与列。
    op.drop_index("ix_data_ingestion_jobs_workflow_type", table_name="data_ingestion_jobs")
    op.drop_column("data_ingestion_jobs", "workflow_type")


def _sa_json_dumps(payload: dict[str, object]) -> str:
    """轻量 JSON 序列化，避免在 alembic 迁移里再 import 项目内工具。"""

    import json

    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
