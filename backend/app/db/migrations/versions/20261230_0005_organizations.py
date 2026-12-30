"""Phase 4: Add organizations multi-tenancy table & installations.organization_id FK

Revision ID: 20261230_0005
Revises: 20261230_0004
Create Date: 2026-12-30 09:25:00
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "20261230_0005"
down_revision = "20261230_0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "organizations",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("org_code", sa.String(64), nullable=False, unique=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("org_type", sa.String(32), nullable=False, server_default="CONSULTANCY"),
        sa.Column("city", sa.String(128), nullable=False, server_default="Pune"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_organizations_org_code", "organizations", ["org_code"])

    with op.batch_alter_table("installations") as batch_op:
        batch_op.add_column(sa.Column("organization_id", sa.String(36), nullable=True))
        batch_op.create_foreign_key(
            "fk_installations_organization_id",
            "organizations",
            ["organization_id"],
            ["id"],
        )


def downgrade() -> None:
    with op.batch_alter_table("installations") as batch_op:
        batch_op.drop_constraint("fk_installations_organization_id", type_="foreignkey")
        batch_op.drop_column("organization_id")
    op.drop_index("ix_organizations_org_code", table_name="organizations")
    op.drop_table("organizations")
