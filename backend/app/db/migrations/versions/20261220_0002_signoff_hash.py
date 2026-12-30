"""Add signoff_sha256 cryptographic attestation column to compliance_runs

Revision ID: 20261220_0002
Revises: 20261220_0001
Create Date: 2026-12-20 01:05:00
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "20261220_0002"
down_revision = "20261220_0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("compliance_runs", sa.Column("signoff_sha256", sa.String(64), nullable=True))


def downgrade() -> None:
    op.drop_column("compliance_runs", "signoff_sha256")
