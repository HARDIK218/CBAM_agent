from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal, Optional
from pydantic import BaseModel, ConfigDict, Field


class DecimalModel(BaseModel):
    model_config = ConfigDict(from_attributes=True, arbitrary_types_allowed=True)


class NormalizedActivityRecord(DecimalModel):
    input_category: Literal["FUEL", "ELECTRICITY", "PROCESS_MATERIAL", "METALLIC_INPUT"]
    material_code: str
    raw_header: str
    raw_value: str
    raw_unit: str
    normalized_quantity: Decimal
    normalized_unit: Literal["t", "MWh", "GJ"]
    ncv_gj_per_tonne: Optional[Decimal] = None
    energy_gj: Optional[Decimal] = None
    emission_factor: Decimal
    oxidation_factor: Decimal = Decimal("1.0000")
    computed_tco2: Decimal
    is_ppa_qualified: bool = False
    evidence_doc_id: Optional[str] = None
    evidence_sha256: Optional[str] = None
    ncv_cert_doc_id: Optional[str] = None
    ncv_cert_sha256: Optional[str] = None
    lineage_note: Optional[str] = None


class PrecursorInputSpec(DecimalModel):
    precursor_cn_code: str
    precursor_name: str
    supplier_name: str
    supplier_un_locode: str = "INPNQ"
    supplier_email: str
    supplier_whatsapp: str
    origin_country: str = "IN"
    stock_type: Literal["CURRENT_PERIOD", "PRE_2026_SELF_PRODUCED", "PRE_2026_PURCHASED"] = (
        "CURRENT_PERIOD"
    )
    quantity_tonnes: Decimal
    actual_direct_see: Optional[Decimal] = None
    actual_indirect_see: Optional[Decimal] = None
    chase_status: str = "PENDING"
    evidence_doc_id: Optional[str] = None
    evidence_sha256: Optional[str] = None


class PhysicsCalculationResult(DecimalModel):
    cn_code: str
    production_route: str
    reporting_year: int
    indirect_in_scope: bool
    net_output_tonnes: Decimal
    saleable_scrap_tonnes: Decimal
    process_loss_tonnes: Decimal
    metallic_input_tonnes: Decimal
    mass_balance_error_pct: Decimal
    mass_balance_valid: bool
    thermodynamic_bound_valid: bool
    direct_emissions_tco2: Decimal
    indirect_emissions_tco2: Decimal
    precursor_emissions_tco2: Decimal
    actual_direct_see: Decimal
    actual_indirect_see: Decimal
    actual_total_see: Decimal
    in_scope_actual_see: Decimal
    errors: list[str] = Field(default_factory=list)


class FinanceCalculationResult(DecimalModel):
    reporting_year: int
    ets_price_eur: Decimal
    cbam_factor: Decimal
    cbam_benchmark_sefa: Decimal
    cbam_benchmark_sefa_actual: Decimal = Decimal("0")
    cbam_benchmark_sefa_default: Decimal = Decimal("0")
    sefa_deduction: Decimal
    sefa_deduction_actual: Decimal = Decimal("0")
    sefa_deduction_default: Decimal = Decimal("0")
    default_markup_pct: Decimal
    base_default_in_scope_see: Decimal
    marked_up_default_see: Decimal
    actual_in_scope_see: Decimal
    chargeable_actual_see: Decimal
    chargeable_default_see: Decimal
    carbon_price_paid_india_eur: Decimal
    carbon_price_deduction_blocked: bool = False
    carbon_price_block_reason: Optional[str] = None
    net_export_tonnes: Decimal
    actual_liability_eur: Decimal
    default_liability_eur: Decimal
    savings_eur: Decimal
    missing_precursor_penalty_eur: Decimal


class SimulatorRequest(BaseModel):
    run_id: str
    ppa_renewable_share_pct: Decimal = Decimal("0")
    dri_actual_see_override: Optional[Decimal] = None
    carbon_price_paid_india_eur: Decimal = Decimal("0")
    ets_price_override_eur: Optional[Decimal] = None
    reporting_year_override: Optional[int] = None


class SimulatorResponse(DecimalModel):
    run_id: str
    baseline_actual_liability_eur: Decimal
    baseline_default_liability_eur: Decimal
    baseline_savings_eur: Decimal
    simulated_actual_see: Decimal
    simulated_actual_liability_eur: Decimal
    simulated_default_liability_eur: Decimal
    simulated_savings_eur: Decimal
    incremental_savings_eur: Decimal
    notes: list[str]


class SignoffRequest(BaseModel):
    verifier_name: str
    notes: Optional[str] = None
    override_warnings: bool = False


class ResolveAnomalyRequest(BaseModel):
    resolution_note: str
    resolved_by: str
    action: Literal["RESOLVED", "OVERRIDDEN"] = "RESOLVED"


class PrecursorChaseRequest(BaseModel):
    precursor_item_id: Optional[str] = None
    channel: Literal["WHATSAPP", "EMAIL", "BOTH"] = "BOTH"
    force_outside_business_hours: bool = False


class SupplierActualSubmission(BaseModel):
    precursor_item_id: str
    actual_direct_see: Decimal
    actual_indirect_see: Decimal = Decimal("0")
    supplier_un_locode: Optional[str] = None
    notes: Optional[str] = None


class RegulatoryQueryRequest(BaseModel):
    question: str
    sector: Optional[str] = None
    cn_code: Optional[str] = None


class RegulatoryCitationResponse(BaseModel):
    answer: str
    citations: list[dict[str, str]]
    numeric_disclaimer: str


class ActivityUpdateRequest(BaseModel):
    raw_value: Optional[str] = None
    normalized_quantity: Optional[Decimal] = None
    ncv_gj_per_tonne: Optional[Decimal] = None
    is_ppa_qualified: Optional[bool] = None
    lineage_note: Optional[str] = None


class RunWorkflowRequest(BaseModel):
    run_id: str
    action: Literal["FULL_PIPELINE", "RECALCULATE", "GENERATE_PACKETS"] = "FULL_PIPELINE"
    buyer_id: Optional[str] = None
