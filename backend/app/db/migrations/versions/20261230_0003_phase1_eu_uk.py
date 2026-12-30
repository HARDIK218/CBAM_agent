"""Phase 1: Split actual vs default SEFA columns and add uk_cbam_rates table

Revision ID: 20261230_0003
Revises: 20261220_0002
Create Date: 2026-12-30 09:05:00
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "20261230_0003"
down_revision = "20261220_0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("cbam_regulatory_tables") as batch_op:
        batch_op.add_column(
            sa.Column(
                "cbam_benchmark_sefa_actual",
                sa.Numeric(12, 6),
                nullable=False,
                server_default="0",
            )
        )
        batch_op.add_column(
            sa.Column(
                "cbam_benchmark_sefa_default",
                sa.Numeric(12, 6),
                nullable=False,
                server_default="0",
            )
        )

    # Backfill both columns from existing cbam_benchmark_sefa for backward compatibility
    op.execute(
        sa.text(
            "UPDATE cbam_regulatory_tables "
            "SET cbam_benchmark_sefa_actual = cbam_benchmark_sefa, "
            "    cbam_benchmark_sefa_default = cbam_benchmark_sefa"
        )
    )

    op.create_table(
        "uk_cbam_rates",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("period_key", sa.String(16), nullable=False),
        sa.Column("reporting_year", sa.Integer(), nullable=False),
        sa.Column("sector", sa.String(32), nullable=False),
        sa.Column("uk_ets_ref_gbp_per_tco2", sa.Numeric(12, 4), nullable=False),
        sa.Column("free_allowance_adj_pct", sa.Numeric(6, 4), nullable=False),
        sa.Column("effective_tax_rate_gbp_per_tco2", sa.Numeric(12, 4), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date(), nullable=False),
        sa.Column("source_ref", sa.String(255), nullable=False),
        sa.Column("source_type", sa.String(32), nullable=False, server_default="SEED"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("period_key", "sector", name="uq_uk_cbam_rate_period_sector"),
    )
    op.create_index("ix_uk_cbam_rates_period_key", "uk_cbam_rates", ["period_key"])
    op.create_index("ix_uk_cbam_rates_reporting_year", "uk_cbam_rates", ["reporting_year"])
    op.create_index("ix_uk_cbam_rates_sector", "uk_cbam_rates", ["sector"])


def downgrade() -> None:
    op.drop_index("ix_uk_cbam_rates_sector", table_name="uk_cbam_rates")
    op.drop_index("ix_uk_cbam_rates_reporting_year", table_name="uk_cbam_rates")
    op.drop_index("ix_uk_cbam_rates_period_key", table_name="uk_cbam_rates")
    op.drop_table("uk_cbam_rates")
    with op.batch_alter_table("cbam_regulatory_tables") as batch_op:
        batch_op.drop_column("cbam_benchmark_sefa_default")
        batch_op.drop_column("cbam_benchmark_sefa_actual")
