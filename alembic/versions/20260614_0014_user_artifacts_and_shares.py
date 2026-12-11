"""Add user artifacts, share links and template revisions.

Revision ID: 20260614_0014
Revises: 20260613_0013
Create Date: 2026-06-14

新增五张表，用于支撑报告导出（PDF / CSV）、分享链接、用户级收藏与备注、
策略模板版本历史。所有表都带 ``principal_key`` 列（默认 ``"default"``），
便于未来接入真实身份体系；当前阶段通过运行 YAML 的 ``principal_key``
配置覆盖。
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "20260614_0014"
down_revision = "20260613_0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 报告导出产物（PDF / CSV 落盘记录）
    op.create_table(
        "report_artifacts_export",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("report_id", sa.Integer(), nullable=False),
        sa.Column("principal_key", sa.String(length=64), nullable=False),
        sa.Column("format", sa.String(length=16), nullable=False),
        sa.Column("payload_path", sa.String(length=512), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=False),
        sa.Column("requested_by", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["report_id"], ["backtest_reports.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_report_artifacts_export_report_id",
        "report_artifacts_export",
        ["report_id"],
        unique=False,
    )
    op.create_index(
        "ix_report_artifacts_export_principal_key",
        "report_artifacts_export",
        ["principal_key"],
        unique=False,
    )

    # 分享链接（公共只读 token）
    op.create_table(
        "report_shares",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("report_id", sa.Integer(), nullable=False),
        sa.Column("principal_key", sa.String(length=64), nullable=False),
        sa.Column("share_token", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["report_id"], ["backtest_reports.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "principal_key", "share_token", name="uq_report_shares_principal_token"
        ),
    )
    op.create_index("ix_report_shares_report_id", "report_shares", ["report_id"], unique=False)
    op.create_index(
        "ix_report_shares_principal_key", "report_shares", ["principal_key"], unique=False
    )
    op.create_index("ix_report_shares_share_token", "report_shares", ["share_token"], unique=False)

    # 用户级收藏
    op.create_table(
        "report_favorites",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("principal_key", sa.String(length=64), nullable=False),
        sa.Column("report_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["report_id"], ["backtest_reports.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "principal_key", "report_id", name="uq_report_favorites_principal_report"
        ),
    )
    op.create_index(
        "ix_report_favorites_principal_key", "report_favorites", ["principal_key"], unique=False
    )
    op.create_index(
        "ix_report_favorites_report_id", "report_favorites", ["report_id"], unique=False
    )

    # 用户级备注
    op.create_table(
        "report_notes",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("principal_key", sa.String(length=64), nullable=False),
        sa.Column("report_id", sa.Integer(), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["report_id"], ["backtest_reports.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "principal_key", "report_id", name="uq_report_notes_principal_report"
        ),
    )
    op.create_index(
        "ix_report_notes_principal_key", "report_notes", ["principal_key"], unique=False
    )
    op.create_index("ix_report_notes_report_id", "report_notes", ["report_id"], unique=False)

    # 模板版本历史
    op.create_table(
        "template_revisions",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("template_id", sa.Integer(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("snapshot_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("change_summary", sa.String(length=255), nullable=False),
        sa.Column("created_by", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["template_id"], ["strategy_parameter_templates.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "template_id", "version", name="uq_template_revisions_template_version"
        ),
    )
    op.create_index(
        "ix_template_revisions_template_id",
        "template_revisions",
        ["template_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_template_revisions_template_id", table_name="template_revisions")
    op.drop_table("template_revisions")

    op.drop_index("ix_report_notes_report_id", table_name="report_notes")
    op.drop_index("ix_report_notes_principal_key", table_name="report_notes")
    op.drop_table("report_notes")

    op.drop_index("ix_report_favorites_report_id", table_name="report_favorites")
    op.drop_index("ix_report_favorites_principal_key", table_name="report_favorites")
    op.drop_table("report_favorites")

    op.drop_index("ix_report_shares_share_token", table_name="report_shares")
    op.drop_index("ix_report_shares_principal_key", table_name="report_shares")
    op.drop_index("ix_report_shares_report_id", table_name="report_shares")
    op.drop_table("report_shares")

    op.drop_index(
        "ix_report_artifacts_export_principal_key", table_name="report_artifacts_export"
    )
    op.drop_index("ix_report_artifacts_export_report_id", table_name="report_artifacts_export")
    op.drop_table("report_artifacts_export")
