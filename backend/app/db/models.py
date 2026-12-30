from __future__ import annotations

import json
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Optional

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    JSON,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy.types import TypeDecorator


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_uuid() -> str:
    return str(uuid.uuid4())


class PortableVector(TypeDecorator):
    """Uses pgvector.sqlalchemy.Vector on PostgreSQL and JSON text on SQLite for local tests."""

    impl = Text
    cache_ok = True

    def __init__(self, dim: int = 128) -> None:
        super().__init__()
        self.dim = dim

    def load_dialect_impl(self, dialect: Any) -> Any:
        if dialect.name == "postgresql":
            try:
                from pgvector.sqlalchemy import Vector

                return dialect.type_descriptor(Vector(self.dim))
            except Exception:
                return dialect.type_descriptor(Text())
        return dialect.type_descriptor(Text())

    def process_bind_param(self, value: Any, dialect: Any) -> Any:
        if value is None:
            return None
        if dialect.name == "postgresql":
            return list(value)
        return json.dumps(list(value))

    def process_result_value(self, value: Any, dialect: Any) -> Any:
        if value is None:
            return None
        if isinstance(value, list):
            return [float(x) for x in value]
        if isinstance(value, str):
            return [float(x) for x in json.loads(value)]
        return [float(x) for x in value]


class Base(DeclarativeBase):
    pass


class CBAMRegulatoryTable(Base):
    __tablename__ = "cbam_regulatory_tables"
    __table_args__ = (
        UniqueConstraint(
            "cn_code",
            "country_code",
            "reporting_year",
            "production_route",
            "version_tag",
            name="uq_cbam_reg_cn_country_year_route_ver",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    cn_code: Mapped[str] = mapped_column(String(10), index=True, nullable=False)
    country_code: Mapped[str] = mapped_column(String(4), index=True, default="IN")
    reporting_year: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    sector: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    product_name: Mapped[str] = mapped_column(String(255), nullable=False)
    production_route: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    good_type: Mapped[str] = mapped_column(String(32), nullable=False)  # PRECURSOR | COMPLEX
    system_boundary_ref: Mapped[str] = mapped_column(String(128), nullable=False)
    indirect_in_scope: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    eligible_precursor_cns: Mapped[list[str]] = mapped_column(JSON, default=list)
    base_default_direct_see: Mapped[Decimal] = mapped_column(Numeric(12, 6), nullable=False)
    base_default_indirect_see: Mapped[Decimal] = mapped_column(Numeric(12, 6), nullable=False)
    default_markup_pct: Mapped[Decimal] = mapped_column(Numeric(6, 4), nullable=False)
    cbam_benchmark_sefa: Mapped[Decimal] = mapped_column(Numeric(12, 6), nullable=False)
    cbam_benchmark_sefa_actual: Mapped[Decimal] = mapped_column(
        Numeric(12, 6), nullable=False, default=Decimal("0")
    )
    cbam_benchmark_sefa_default: Mapped[Decimal] = mapped_column(
        Numeric(12, 6), nullable=False, default=Decimal("0")
    )
    cbam_factor: Mapped[Decimal] = mapped_column(Numeric(6, 4), nullable=False)
    thermodynamic_min_see: Mapped[Decimal] = mapped_column(Numeric(12, 6), nullable=False)
    thermodynamic_max_see: Mapped[Decimal] = mapped_column(Numeric(12, 6), nullable=False)
    regulation_ref: Mapped[str] = mapped_column(String(255), nullable=False)
    source_type: Mapped[str] = mapped_column(String(32), default="SEED", nullable=False)
    version_tag: Mapped[str] = mapped_column(String(64), default="2026.1.0", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class UKCBAMRate(Base):
    __tablename__ = "uk_cbam_rates"
    __table_args__ = (
        UniqueConstraint("period_key", "sector", name="uq_uk_cbam_rate_period_sector"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    period_key: Mapped[str] = mapped_column(String(16), index=True, nullable=False)
    reporting_year: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    sector: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    uk_ets_ref_gbp_per_tco2: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    free_allowance_adj_pct: Mapped[Decimal] = mapped_column(Numeric(6, 4), nullable=False)
    effective_tax_rate_gbp_per_tco2: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[date] = mapped_column(Date, nullable=False)
    source_ref: Mapped[str] = mapped_column(String(255), nullable=False)
    source_type: Mapped[str] = mapped_column(String(32), default="SEED", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class EUETSPrice(Base):
    __tablename__ = "eu_ets_prices"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    period_key: Mapped[str] = mapped_column(String(16), unique=True, index=True, nullable=False)
    reporting_year: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    cadence: Mapped[str] = mapped_column(String(16), nullable=False)  # QUARTERLY | WEEKLY
    price_eur_per_tco2: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[date] = mapped_column(Date, nullable=False)
    source_type: Mapped[str] = mapped_column(String(32), default="SEED", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class EmissionFactorTable(Base):
    __tablename__ = "emission_factor_tables"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    factor_code: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    category: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    display_name: Mapped[str] = mapped_column(String(255), nullable=False)
    country_code: Mapped[str] = mapped_column(String(4), default="IN")
    default_ncv_gj_per_tonne: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 6))
    ef_tco2_per_gj: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 6))
    ef_tco2_per_mwh: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 6))
    process_ef_tco2_per_tonne: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 6))
    oxidation_factor: Mapped[Decimal] = mapped_column(Numeric(8, 6), default=Decimal("1.0000"))
    density_t_per_1000l: Mapped[Optional[Decimal]] = mapped_column(Numeric(10, 6))
    requires_ncv_lab_cert: Mapped[bool] = mapped_column(Boolean, default=False)
    source_ref: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class RegulatoryChunk(Base):
    __tablename__ = "regulatory_chunks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    chunk_id: Mapped[str] = mapped_column(String(128), unique=True, index=True, nullable=False)
    citation: Mapped[str] = mapped_column(String(255), nullable=False)
    topic: Mapped[str] = mapped_column(String(255), nullable=False)
    sector: Mapped[str] = mapped_column(String(64), default="ALL")
    source_file: Mapped[str] = mapped_column(String(255), default="ec_guidance_excerpts.json")
    content: Mapped[str] = mapped_column(Text, nullable=False)
    embedding: Mapped[Optional[list[float]]] = mapped_column(PortableVector(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Organization(Base):
    __tablename__ = "organizations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    org_code: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    org_type: Mapped[str] = mapped_column(String(32), default="CONSULTANCY", nullable=False)
    city: Mapped[str] = mapped_column(String(128), default="Pune", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    installations: Mapped[list["Installation"]] = relationship(back_populates="organization")


class Installation(Base):
    __tablename__ = "installations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    organization_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("organizations.id"), index=True, nullable=True
    )
    installation_code: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    operator_legal_name: Mapped[str] = mapped_column(String(255), nullable=False)
    country_code: Mapped[str] = mapped_column(String(4), default="IN")
    un_locode: Mapped[str] = mapped_column(String(16), nullable=False)
    city: Mapped[str] = mapped_column(String(128), nullable=False)
    state: Mapped[str] = mapped_column(String(128), nullable=False)
    address: Mapped[str] = mapped_column(Text, nullable=False)
    latitude: Mapped[Optional[str]] = mapped_column(String(32))
    longitude: Mapped[Optional[str]] = mapped_column(String(32))
    contact_name: Mapped[str] = mapped_column(String(128), nullable=False)
    contact_email: Mapped[str] = mapped_column(String(255), nullable=False)
    contact_phone: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    runs: Mapped[list["ComplianceRun"]] = relationship(back_populates="installation")
    organization: Mapped[Optional["Organization"]] = relationship(back_populates="installations")


class ComplianceRun(Base):
    __tablename__ = "compliance_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    run_code: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    installation_id: Mapped[str] = mapped_column(ForeignKey("installations.id"), nullable=False)
    reporting_year: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    reporting_period: Mapped[str] = mapped_column(String(32), nullable=False)
    cn_code: Mapped[str] = mapped_column(String(10), index=True, nullable=False)
    itc_hs_code: Mapped[Optional[str]] = mapped_column(String(10))
    production_route: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="INGESTED", index=True)

    total_net_output_tonnes: Mapped[Decimal] = mapped_column(Numeric(14, 4), default=Decimal("0"))
    saleable_scrap_tonnes: Mapped[Decimal] = mapped_column(Numeric(14, 4), default=Decimal("0"))
    process_loss_tonnes: Mapped[Decimal] = mapped_column(Numeric(14, 4), default=Decimal("0"))
    metallic_input_tonnes: Mapped[Decimal] = mapped_column(Numeric(14, 4), default=Decimal("0"))

    direct_emissions_tco2: Mapped[Decimal] = mapped_column(Numeric(16, 6), default=Decimal("0"))
    indirect_emissions_tco2: Mapped[Decimal] = mapped_column(Numeric(16, 6), default=Decimal("0"))
    precursor_emissions_tco2: Mapped[Decimal] = mapped_column(Numeric(16, 6), default=Decimal("0"))

    actual_direct_see: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=Decimal("0"))
    actual_indirect_see: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=Decimal("0"))
    actual_total_see: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=Decimal("0"))
    default_total_see: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=Decimal("0"))
    marked_up_default_see: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=Decimal("0"))
    sefa_deduction: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=Decimal("0"))
    chargeable_actual_see: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=Decimal("0"))
    chargeable_default_see: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=Decimal("0"))

    ets_price_eur: Mapped[Decimal] = mapped_column(Numeric(10, 4), default=Decimal("75.0000"))
    carbon_price_paid_india_eur: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0"))
    actual_liability_eur: Mapped[Decimal] = mapped_column(Numeric(16, 2), default=Decimal("0"))
    default_liability_eur: Mapped[Decimal] = mapped_column(Numeric(16, 2), default=Decimal("0"))
    savings_eur: Mapped[Decimal] = mapped_column(Numeric(16, 2), default=Decimal("0"))
    missing_precursor_penalty_eur: Mapped[Decimal] = mapped_column(Numeric(16, 2), default=Decimal("0"))
    mass_balance_error_pct: Mapped[Decimal] = mapped_column(Numeric(8, 4), default=Decimal("0"))

    verifier_signoff_by: Mapped[Optional[str]] = mapped_column(String(128))
    verifier_signoff_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    verifier_notes: Mapped[Optional[str]] = mapped_column(Text)
    signoff_sha256: Mapped[Optional[str]] = mapped_column(String(64))
    graph_state_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    installation: Mapped["Installation"] = relationship(back_populates="runs")
    activity_inputs: Mapped[list["ActivityInput"]] = relationship(
        back_populates="run", cascade="all, delete-orphan"
    )
    precursor_items: Mapped[list["PrecursorBOMItem"]] = relationship(
        back_populates="run", cascade="all, delete-orphan"
    )
    shipments: Mapped[list["BuyerShipment"]] = relationship(
        back_populates="run", cascade="all, delete-orphan"
    )
    anomalies: Mapped[list["AnomalyFlag"]] = relationship(
        back_populates="run", cascade="all, delete-orphan"
    )
    evidence_docs: Mapped[list["EvidenceDocument"]] = relationship(
        back_populates="run", cascade="all, delete-orphan"
    )


class EvidenceDocument(Base):
    __tablename__ = "evidence_documents"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    installation_id: Mapped[str] = mapped_column(ForeignKey("installations.id"), nullable=False)
    run_id: Mapped[Optional[str]] = mapped_column(ForeignKey("compliance_runs.id"), nullable=True)
    doc_type: Mapped[str] = mapped_column(String(64), nullable=False)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(128), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(512), nullable=False)
    storage_bucket: Mapped[str] = mapped_column(String(128), nullable=False)
    sha256_hash: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    byte_size: Mapped[int] = mapped_column(Integer, nullable=False)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    run: Mapped[Optional["ComplianceRun"]] = relationship(back_populates="evidence_docs")


class ActivityInput(Base):
    __tablename__ = "activity_inputs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    run_id: Mapped[str] = mapped_column(ForeignKey("compliance_runs.id"), index=True, nullable=False)
    evidence_doc_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("evidence_documents.id"), nullable=True
    )
    ncv_cert_doc_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("evidence_documents.id"), nullable=True
    )
    input_category: Mapped[str] = mapped_column(String(32), nullable=False)
    material_code: Mapped[str] = mapped_column(String(64), nullable=False)
    raw_header: Mapped[str] = mapped_column(String(255), nullable=False)
    raw_value: Mapped[str] = mapped_column(String(64), nullable=False)
    raw_unit: Mapped[str] = mapped_column(String(32), nullable=False)
    normalized_quantity: Mapped[Decimal] = mapped_column(Numeric(16, 6), nullable=False)
    normalized_unit: Mapped[str] = mapped_column(String(16), nullable=False)
    ncv_gj_per_tonne: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 6))
    energy_gj: Mapped[Optional[Decimal]] = mapped_column(Numeric(16, 6))
    emission_factor: Mapped[Decimal] = mapped_column(Numeric(12, 6), nullable=False)
    oxidation_factor: Mapped[Decimal] = mapped_column(Numeric(8, 6), default=Decimal("1.0000"))
    computed_tco2: Mapped[Decimal] = mapped_column(Numeric(16, 6), nullable=False)
    is_ppa_qualified: Mapped[bool] = mapped_column(Boolean, default=False)
    evidence_sha256: Mapped[Optional[str]] = mapped_column(String(64))
    ncv_cert_sha256: Mapped[Optional[str]] = mapped_column(String(64))
    lineage_note: Mapped[Optional[str]] = mapped_column(Text)

    run: Mapped["ComplianceRun"] = relationship(back_populates="activity_inputs")


class PrecursorBOMItem(Base):
    __tablename__ = "precursor_bom_items"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    run_id: Mapped[str] = mapped_column(ForeignKey("compliance_runs.id"), index=True, nullable=False)
    precursor_cn_code: Mapped[str] = mapped_column(String(10), nullable=False)
    precursor_name: Mapped[str] = mapped_column(String(255), nullable=False)
    supplier_name: Mapped[str] = mapped_column(String(255), nullable=False)
    supplier_un_locode: Mapped[str] = mapped_column(String(16), nullable=False)
    supplier_email: Mapped[str] = mapped_column(String(255), nullable=False)
    supplier_whatsapp: Mapped[str] = mapped_column(String(32), nullable=False)
    origin_country: Mapped[str] = mapped_column(String(4), default="IN")
    stock_type: Mapped[str] = mapped_column(
        String(32), default="CURRENT_PERIOD"
    )  # CURRENT_PERIOD | PRE_2026_SELF_PRODUCED | PRE_2026_PURCHASED
    quantity_tonnes: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    actual_direct_see: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 6))
    actual_indirect_see: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 6))
    applied_see: Mapped[Decimal] = mapped_column(Numeric(12, 6), nullable=False)
    used_default_fallback: Mapped[bool] = mapped_column(Boolean, default=True)
    fallback_penalty_eur: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0"))
    chase_status: Mapped[str] = mapped_column(String(32), default="PENDING")
    reminder_count: Mapped[int] = mapped_column(Integer, default=0)
    last_chased_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    evidence_doc_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("evidence_documents.id"), nullable=True
    )
    evidence_sha256: Mapped[Optional[str]] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    run: Mapped["ComplianceRun"] = relationship(back_populates="precursor_items")


class EUBuyer(Base):
    __tablename__ = "eu_buyers"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    buyer_code: Mapped[str] = mapped_column(String(32), unique=True, index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    eori_number: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    country_code: Mapped[str] = mapped_column(String(4), nullable=False)
    contact_email: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    shipments: Mapped[list["BuyerShipment"]] = relationship(back_populates="buyer")


class BuyerShipment(Base):
    __tablename__ = "buyer_shipments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    run_id: Mapped[str] = mapped_column(ForeignKey("compliance_runs.id"), index=True, nullable=False)
    buyer_id: Mapped[str] = mapped_column(ForeignKey("eu_buyers.id"), index=True, nullable=False)
    shipping_bill_no: Mapped[str] = mapped_column(String(64), nullable=False)
    shipment_date: Mapped[date] = mapped_column(Date, nullable=False)
    itc_hs_code: Mapped[str] = mapped_column(String(10), nullable=False)
    cn_code: Mapped[str] = mapped_column(String(10), nullable=False)
    quantity_tonnes: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    cumulative_annual_tonnes: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    de_minimis_exempt: Mapped[bool] = mapped_column(Boolean, default=False)
    allocated_actual_tco2: Mapped[Decimal] = mapped_column(Numeric(16, 6), default=Decimal("0"))
    allocated_chargeable_tco2: Mapped[Decimal] = mapped_column(Numeric(16, 6), default=Decimal("0"))
    allocated_actual_eur: Mapped[Decimal] = mapped_column(Numeric(16, 2), default=Decimal("0"))
    allocated_default_eur: Mapped[Decimal] = mapped_column(Numeric(16, 2), default=Decimal("0"))
    allocated_savings_eur: Mapped[Decimal] = mapped_column(Numeric(16, 2), default=Decimal("0"))
    excel_export_path: Mapped[Optional[str]] = mapped_column(String(512))
    verifier_zip_path: Mapped[Optional[str]] = mapped_column(String(512))
    savings_pdf_path: Mapped[Optional[str]] = mapped_column(String(512))

    run: Mapped["ComplianceRun"] = relationship(back_populates="shipments")
    buyer: Mapped["EUBuyer"] = relationship(back_populates="shipments")


class AnomalyFlag(Base):
    __tablename__ = "anomaly_flags"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    run_id: Mapped[str] = mapped_column(ForeignKey("compliance_runs.id"), index=True, nullable=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)  # BLOCKER | WARNING | INFO
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    regulatory_citation: Mapped[str] = mapped_column(String(255), nullable=False)
    affected_entity_id: Mapped[Optional[str]] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16), default="OPEN")  # OPEN | RESOLVED | OVERRIDDEN
    resolution_note: Mapped[Optional[str]] = mapped_column(Text)
    resolved_by: Mapped[Optional[str]] = mapped_column(String(128))
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    run: Mapped["ComplianceRun"] = relationship(back_populates="anomalies")


class CommunicationLog(Base):
    __tablename__ = "communication_logs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    run_id: Mapped[Optional[str]] = mapped_column(ForeignKey("compliance_runs.id"), nullable=True)
    precursor_item_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("precursor_bom_items.id"), nullable=True
    )
    channel: Mapped[str] = mapped_column(String(16), nullable=False)  # WHATSAPP | EMAIL
    direction: Mapped[str] = mapped_column(String(16), nullable=False)  # OUTBOUND | INBOUND
    recipient: Mapped[str] = mapped_column(String(255), nullable=False)
    template_name: Mapped[Optional[str]] = mapped_column(String(128))
    message_body: Mapped[str] = mapped_column(Text, nullable=False)
    provider_message_id: Mapped[Optional[str]] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(String(32), default="SENT")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class MonitoringPlan(Base):
    __tablename__ = "monitoring_plans"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    run_id: Mapped[str] = mapped_column(
        ForeignKey("compliance_runs.id"), unique=True, index=True, nullable=False
    )
    version: Mapped[str] = mapped_column(String(16), default="v1.0", nullable=False)
    language: Mapped[str] = mapped_column(String(8), default="en", nullable=False)
    retention_years: Mapped[int] = mapped_column(Integer, default=6, nullable=False)
    elements_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    updated_by: Mapped[Optional[str]] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
