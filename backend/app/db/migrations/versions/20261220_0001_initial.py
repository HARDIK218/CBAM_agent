"""Initial CBAM compliance schema with pgvector support

Revision ID: 20261220_0001
Revises:
Create Date: 2026-12-20 00:01:00
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from backend.app.db.models import PortableVector

revision = "20261220_0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute(sa.text("CREATE EXTENSION IF NOT EXISTS vector"))

    op.create_table(
        "cbam_regulatory_tables",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("cn_code", sa.String(10), nullable=False),
        sa.Column("country_code", sa.String(4), nullable=False, server_default="IN"),
        sa.Column("reporting_year", sa.Integer(), nullable=False),
        sa.Column("sector", sa.String(32), nullable=False),
        sa.Column("product_name", sa.String(255), nullable=False),
        sa.Column("production_route", sa.String(64), nullable=False),
        sa.Column("good_type", sa.String(32), nullable=False),
        sa.Column("system_boundary_ref", sa.String(128), nullable=False),
        sa.Column("indirect_in_scope", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("eligible_precursor_cns", sa.JSON(), nullable=False),
        sa.Column("base_default_direct_see", sa.Numeric(12, 6), nullable=False),
        sa.Column("base_default_indirect_see", sa.Numeric(12, 6), nullable=False),
        sa.Column("default_markup_pct", sa.Numeric(6, 4), nullable=False),
        sa.Column("cbam_benchmark_sefa", sa.Numeric(12, 6), nullable=False),
        sa.Column("cbam_factor", sa.Numeric(6, 4), nullable=False),
        sa.Column("thermodynamic_min_see", sa.Numeric(12, 6), nullable=False),
        sa.Column("thermodynamic_max_see", sa.Numeric(12, 6), nullable=False),
        sa.Column("regulation_ref", sa.String(255), nullable=False),
        sa.Column("source_type", sa.String(32), nullable=False, server_default="SEED"),
        sa.Column("version_tag", sa.String(64), nullable=False, server_default="2026.1.0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint(
            "cn_code",
            "country_code",
            "reporting_year",
            "production_route",
            "version_tag",
            name="uq_cbam_reg_cn_country_year_route_ver",
        ),
    )
    op.create_index("ix_cbam_regulatory_tables_cn_code", "cbam_regulatory_tables", ["cn_code"])
    op.create_index("ix_cbam_regulatory_tables_year", "cbam_regulatory_tables", ["reporting_year"])

    op.create_table(
        "eu_ets_prices",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("period_key", sa.String(16), nullable=False, unique=True),
        sa.Column("reporting_year", sa.Integer(), nullable=False),
        sa.Column("cadence", sa.String(16), nullable=False),
        sa.Column("price_eur_per_tco2", sa.Numeric(12, 4), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date(), nullable=False),
        sa.Column("source_type", sa.String(32), nullable=False, server_default="SEED"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.create_table(
        "emission_factor_tables",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("factor_code", sa.String(64), nullable=False, unique=True),
        sa.Column("category", sa.String(32), nullable=False),
        sa.Column("display_name", sa.String(255), nullable=False),
        sa.Column("country_code", sa.String(4), nullable=False, server_default="IN"),
        sa.Column("default_ncv_gj_per_tonne", sa.Numeric(12, 6), nullable=True),
        sa.Column("ef_tco2_per_gj", sa.Numeric(12, 6), nullable=True),
        sa.Column("ef_tco2_per_mwh", sa.Numeric(12, 6), nullable=True),
        sa.Column("process_ef_tco2_per_tonne", sa.Numeric(12, 6), nullable=True),
        sa.Column("oxidation_factor", sa.Numeric(8, 6), nullable=False),
        sa.Column("density_t_per_1000l", sa.Numeric(10, 6), nullable=True),
        sa.Column("requires_ncv_lab_cert", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("source_ref", sa.String(255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.create_table(
        "regulatory_chunks",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("chunk_id", sa.String(128), nullable=False, unique=True),
        sa.Column("citation", sa.String(255), nullable=False),
        sa.Column("topic", sa.String(255), nullable=False),
        sa.Column("sector", sa.String(64), nullable=False),
        sa.Column("source_file", sa.String(255), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("embedding", PortableVector(128), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.create_table(
        "installations",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("installation_code", sa.String(64), nullable=False, unique=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("operator_legal_name", sa.String(255), nullable=False),
        sa.Column("country_code", sa.String(4), nullable=False, server_default="IN"),
        sa.Column("un_locode", sa.String(16), nullable=False),
        sa.Column("city", sa.String(128), nullable=False),
        sa.Column("state", sa.String(128), nullable=False),
        sa.Column("address", sa.Text(), nullable=False),
        sa.Column("latitude", sa.String(32), nullable=True),
        sa.Column("longitude", sa.String(32), nullable=True),
        sa.Column("contact_name", sa.String(128), nullable=False),
        sa.Column("contact_email", sa.String(255), nullable=False),
        sa.Column("contact_phone", sa.String(32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.create_table(
        "compliance_runs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("run_code", sa.String(64), nullable=False, unique=True),
        sa.Column("installation_id", sa.String(36), sa.ForeignKey("installations.id"), nullable=False),
        sa.Column("reporting_year", sa.Integer(), nullable=False),
        sa.Column("reporting_period", sa.String(32), nullable=False),
        sa.Column("cn_code", sa.String(10), nullable=False),
        sa.Column("itc_hs_code", sa.String(10), nullable=True),
        sa.Column("production_route", sa.String(64), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("total_net_output_tonnes", sa.Numeric(14, 4), nullable=False),
        sa.Column("saleable_scrap_tonnes", sa.Numeric(14, 4), nullable=False),
        sa.Column("process_loss_tonnes", sa.Numeric(14, 4), nullable=False),
        sa.Column("metallic_input_tonnes", sa.Numeric(14, 4), nullable=False),
        sa.Column("direct_emissions_tco2", sa.Numeric(16, 6), nullable=False),
        sa.Column("indirect_emissions_tco2", sa.Numeric(16, 6), nullable=False),
        sa.Column("precursor_emissions_tco2", sa.Numeric(16, 6), nullable=False),
        sa.Column("actual_direct_see", sa.Numeric(12, 6), nullable=False),
        sa.Column("actual_indirect_see", sa.Numeric(12, 6), nullable=False),
        sa.Column("actual_total_see", sa.Numeric(12, 6), nullable=False),
        sa.Column("default_total_see", sa.Numeric(12, 6), nullable=False),
        sa.Column("marked_up_default_see", sa.Numeric(12, 6), nullable=False),
        sa.Column("sefa_deduction", sa.Numeric(12, 6), nullable=False),
        sa.Column("chargeable_actual_see", sa.Numeric(12, 6), nullable=False),
        sa.Column("chargeable_default_see", sa.Numeric(12, 6), nullable=False),
        sa.Column("ets_price_eur", sa.Numeric(10, 4), nullable=False),
        sa.Column("carbon_price_paid_india_eur", sa.Numeric(14, 2), nullable=False),
        sa.Column("actual_liability_eur", sa.Numeric(16, 2), nullable=False),
        sa.Column("default_liability_eur", sa.Numeric(16, 2), nullable=False),
        sa.Column("savings_eur", sa.Numeric(16, 2), nullable=False),
        sa.Column("missing_precursor_penalty_eur", sa.Numeric(16, 2), nullable=False),
        sa.Column("mass_balance_error_pct", sa.Numeric(8, 4), nullable=False),
        sa.Column("verifier_signoff_by", sa.String(128), nullable=True),
        sa.Column("verifier_signoff_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("verifier_notes", sa.Text(), nullable=True),
        sa.Column("graph_state_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.create_table(
        "evidence_documents",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("installation_id", sa.String(36), sa.ForeignKey("installations.id"), nullable=False),
        sa.Column("run_id", sa.String(36), sa.ForeignKey("compliance_runs.id"), nullable=True),
        sa.Column("doc_type", sa.String(64), nullable=False),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("mime_type", sa.String(128), nullable=False),
        sa.Column("storage_key", sa.String(512), nullable=False),
        sa.Column("storage_bucket", sa.String(128), nullable=False),
        sa.Column("sha256_hash", sa.String(64), nullable=False),
        sa.Column("byte_size", sa.Integer(), nullable=False),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("uploaded_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.create_table(
        "activity_inputs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("run_id", sa.String(36), sa.ForeignKey("compliance_runs.id"), nullable=False),
        sa.Column("evidence_doc_id", sa.String(36), sa.ForeignKey("evidence_documents.id"), nullable=True),
        sa.Column("ncv_cert_doc_id", sa.String(36), sa.ForeignKey("evidence_documents.id"), nullable=True),
        sa.Column("input_category", sa.String(32), nullable=False),
        sa.Column("material_code", sa.String(64), nullable=False),
        sa.Column("raw_header", sa.String(255), nullable=False),
        sa.Column("raw_value", sa.String(64), nullable=False),
        sa.Column("raw_unit", sa.String(32), nullable=False),
        sa.Column("normalized_quantity", sa.Numeric(16, 6), nullable=False),
        sa.Column("normalized_unit", sa.String(16), nullable=False),
        sa.Column("ncv_gj_per_tonne", sa.Numeric(12, 6), nullable=True),
        sa.Column("energy_gj", sa.Numeric(16, 6), nullable=True),
        sa.Column("emission_factor", sa.Numeric(12, 6), nullable=False),
        sa.Column("oxidation_factor", sa.Numeric(8, 6), nullable=False),
        sa.Column("computed_tco2", sa.Numeric(16, 6), nullable=False),
        sa.Column("is_ppa_qualified", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("evidence_sha256", sa.String(64), nullable=True),
        sa.Column("ncv_cert_sha256", sa.String(64), nullable=True),
        sa.Column("lineage_note", sa.Text(), nullable=True),
    )

    op.create_table(
        "precursor_bom_items",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("run_id", sa.String(36), sa.ForeignKey("compliance_runs.id"), nullable=False),
        sa.Column("precursor_cn_code", sa.String(10), nullable=False),
        sa.Column("precursor_name", sa.String(255), nullable=False),
        sa.Column("supplier_name", sa.String(255), nullable=False),
        sa.Column("supplier_un_locode", sa.String(16), nullable=False),
        sa.Column("supplier_email", sa.String(255), nullable=False),
        sa.Column("supplier_whatsapp", sa.String(32), nullable=False),
        sa.Column("origin_country", sa.String(4), nullable=False),
        sa.Column("stock_type", sa.String(32), nullable=False),
        sa.Column("quantity_tonnes", sa.Numeric(14, 4), nullable=False),
        sa.Column("actual_direct_see", sa.Numeric(12, 6), nullable=True),
        sa.Column("actual_indirect_see", sa.Numeric(12, 6), nullable=True),
        sa.Column("applied_see", sa.Numeric(12, 6), nullable=False),
        sa.Column("used_default_fallback", sa.Boolean(), nullable=False),
        sa.Column("fallback_penalty_eur", sa.Numeric(14, 2), nullable=False),
        sa.Column("chase_status", sa.String(32), nullable=False),
        sa.Column("reminder_count", sa.Integer(), nullable=False),
        sa.Column("last_chased_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("evidence_doc_id", sa.String(36), sa.ForeignKey("evidence_documents.id"), nullable=True),
        sa.Column("evidence_sha256", sa.String(64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.create_table(
        "eu_buyers",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("buyer_code", sa.String(32), nullable=False, unique=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("eori_number", sa.String(32), nullable=False, unique=True),
        sa.Column("country_code", sa.String(4), nullable=False),
        sa.Column("contact_email", sa.String(255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.create_table(
        "buyer_shipments",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("run_id", sa.String(36), sa.ForeignKey("compliance_runs.id"), nullable=False),
        sa.Column("buyer_id", sa.String(36), sa.ForeignKey("eu_buyers.id"), nullable=False),
        sa.Column("shipping_bill_no", sa.String(64), nullable=False),
        sa.Column("shipment_date", sa.Date(), nullable=False),
        sa.Column("itc_hs_code", sa.String(10), nullable=False),
        sa.Column("cn_code", sa.String(10), nullable=False),
        sa.Column("quantity_tonnes", sa.Numeric(14, 4), nullable=False),
        sa.Column("cumulative_annual_tonnes", sa.Numeric(14, 4), nullable=False),
        sa.Column("de_minimis_exempt", sa.Boolean(), nullable=False),
        sa.Column("allocated_actual_tco2", sa.Numeric(16, 6), nullable=False),
        sa.Column("allocated_chargeable_tco2", sa.Numeric(16, 6), nullable=False),
        sa.Column("allocated_actual_eur", sa.Numeric(16, 2), nullable=False),
        sa.Column("allocated_default_eur", sa.Numeric(16, 2), nullable=False),
        sa.Column("allocated_savings_eur", sa.Numeric(16, 2), nullable=False),
        sa.Column("excel_export_path", sa.String(512), nullable=True),
        sa.Column("verifier_zip_path", sa.String(512), nullable=True),
        sa.Column("savings_pdf_path", sa.String(512), nullable=True),
    )

    op.create_table(
        "anomaly_flags",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("run_id", sa.String(36), sa.ForeignKey("compliance_runs.id"), nullable=False),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("severity", sa.String(16), nullable=False),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("regulatory_citation", sa.String(255), nullable=False),
        sa.Column("affected_entity_id", sa.String(64), nullable=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("resolution_note", sa.Text(), nullable=True),
        sa.Column("resolved_by", sa.String(128), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.create_table(
        "communication_logs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("run_id", sa.String(36), sa.ForeignKey("compliance_runs.id"), nullable=True),
        sa.Column("precursor_item_id", sa.String(36), sa.ForeignKey("precursor_bom_items.id"), nullable=True),
        sa.Column("channel", sa.String(16), nullable=False),
        sa.Column("direction", sa.String(16), nullable=False),
        sa.Column("recipient", sa.String(255), nullable=False),
        sa.Column("template_name", sa.String(128), nullable=True),
        sa.Column("message_body", sa.Text(), nullable=False),
        sa.Column("provider_message_id", sa.String(128), nullable=True),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    for table in [
        "communication_logs",
        "anomaly_flags",
        "buyer_shipments",
        "eu_buyers",
        "precursor_bom_items",
        "activity_inputs",
        "evidence_documents",
        "compliance_runs",
        "installations",
        "regulatory_chunks",
        "emission_factor_tables",
        "eu_ets_prices",
        "cbam_regulatory_tables",
    ]:
        op.drop_table(table)
