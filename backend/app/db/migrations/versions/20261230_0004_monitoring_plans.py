"""Phase 2: Add monitoring_plans table for 22-element IR (EU) 2025/2547 plans

Revision ID: 20261230_0004
Revises: 20261230_0003
Create Date: 2026-12-30 09:15:00
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "20261230_0004"
down_revision = "20261230_0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "monitoring_plans",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("run_id", sa.String(36), sa.ForeignKey("compliance_runs.id"), nullable=False, unique=True),
        sa.Column("version", sa.String(16), nullable=False, server_default="v1.0"),
        sa.Column("language", sa.String(8), nullable=False, server_default="en"),
        sa.Column("retention_years", sa.Integer(), nullable=False, server_default="6"),
        sa.Column("elements_json", sa.JSON(), nullable=False),
        sa.Column("updated_by", sa.String(128), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_monitoring_plans_run_id", "monitoring_plans", ["run_id"])


def downgrade() -> None:
    op.drop_index("ix_monitoring_plans_run_id", table_name="monitoring_plans")
    op.drop_table("monitoring_plans")
