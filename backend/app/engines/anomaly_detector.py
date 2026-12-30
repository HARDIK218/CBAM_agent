from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional

from backend.app.db.schemas import NormalizedActivityRecord, PhysicsCalculationResult
from backend.app.engines.cbam_physics import EvaluatedPrecursorResult

SOLID_FUELS_REQUIRING_NCV_CERT = {"INDIAN_STEAM_COAL", "IMPORTED_COKING_COAL", "PET_COKE"}


@dataclass
class DetectedAnomaly:
    code: str
    severity: str  # BLOCKER | WARNING | INFO
    title: str
    description: str
    regulatory_citation: str
    affected_entity_id: Optional[str] = None


def detect_anomalies(
    *,
    physics: PhysicsCalculationResult,
    activities: list[NormalizedActivityRecord],
    precursors: list[EvaluatedPrecursorResult],
    prior_quarter_direct_see: Optional[Decimal] = None,
    has_de_minimis_buyers: bool = False,
    de_minimis_buyer_names: Optional[list[str]] = None,
    installation_un_locode: Optional[str] = "PROVIDED",
    installation_latitude: Optional[str] = "PROVIDED",
    installation_longitude: Optional[str] = "PROVIDED",
) -> list[DetectedAnomaly]:
    """Deterministic pre-verifier audit anomaly detector."""
    flags: list[DetectedAnomaly] = []

    # 0. Installation geospatial / UN/LOCODE verification (IR (EU) 2025/2620)
    if (
        not installation_un_locode
        or not str(installation_un_locode).strip()
        or not installation_latitude
        or not installation_longitude
    ):
        flags.append(
            DetectedAnomaly(
                code="FLAG_MISSING_UNLOCODE_OR_GPS",
                severity="WARNING",
                title="Missing Installation UN/LOCODE or GPS Coordinates",
                description=(
                    "Installation metadata is missing UN/LOCODE or latitude/longitude coordinates "
                    "required for A_InstData in the EC Operator's Emissions Report V1.0."
                ),
                regulatory_citation="EC Operator's Emissions Report V1.0 (Tab A_InstData)",
            )
        )

    # 1. Mass balance, thermodynamic, and hard CALC_ERROR blockers
    for err in physics.errors:
        if err.startswith("CALC_ERROR"):
            flags.append(
                DetectedAnomaly(
                    code="CALC_ERROR",
                    severity="BLOCKER",
                    title="Deterministic Calculation Error",
                    description=err,
                    regulatory_citation="IR (EU) 2025/2620 Annex III",
                )
            )
    if not physics.mass_balance_valid:
        for err in physics.errors:
            if err.startswith("ERR_MASS_BALANCE_VIOLATION"):
                flags.append(
                    DetectedAnomaly(
                        code="ERR_MASS_BALANCE_VIOLATION",
                        severity="BLOCKER",
                        title="Metallic Mass Balance Violation",
                        description=err,
                        regulatory_citation="EC Guidance Section 6.2 & IR (EU) 2025/2620",
                    )
                )
    if not physics.thermodynamic_bound_valid:
        for err in physics.errors:
            if err.startswith("ERR_THERMODYNAMIC_BOUND"):
                flags.append(
                    DetectedAnomaly(
                        code="ERR_THERMODYNAMIC_BOUND",
                        severity="BLOCKER",
                        title="Thermodynamic SEE Envelope Breach",
                        description=err,
                        regulatory_citation="IR (EU) 2025/2620 Annex III & Route Physics Bounds",
                    )
                )

    # 2. Evidence lineage, NCV lab certificates, and PPA verification
    for act in activities:
        if not act.evidence_sha256:
            flags.append(
                DetectedAnomaly(
                    code="FLAG_MISSING_EVIDENCE_HASH",
                    severity="BLOCKER",
                    title=f"Missing SHA-256 Evidence Lineage: {act.material_code}",
                    description=(
                        f"Activity input '{act.raw_header}' ({act.normalized_quantity} "
                        f"{act.normalized_unit}) is not linked to an immutable MinIO/S3 document hash."
                    ),
                    regulatory_citation="IR (EU) 2025/2620 Art. 8 (Verifier Audit Trail)",
                    affected_entity_id=act.material_code,
                )
            )
        if act.material_code in SOLID_FUELS_REQUIRING_NCV_CERT and not act.ncv_cert_sha256:
            is_high_volume = act.normalized_quantity > Decimal("100")
            flags.append(
                DetectedAnomaly(
                    code="FLAG_MISSING_NCV_LAB_CERT",
                    severity="WARNING",
                    title=(
                        f"High-Volume Coal (>100t) Missing NCV Lab Cert: {act.material_code}"
                        if is_high_volume
                        else f"Missing Accredited NCV Lab Certificate: {act.material_code}"
                    ),
                    description=(
                        f"Solid fuel batch '{act.raw_header}' ({act.normalized_quantity} t) uses "
                        "an IPCC/default NCV because no ISO/IEC 17025 lab certificate is linked."
                        + (
                            " Elevated verifier materiality: batch exceeds 100 t threshold."
                            if is_high_volume
                            else ""
                        )
                    ),
                    regulatory_citation="IR (EU) 2025/2620 Annex III Section B.3",
                    affected_entity_id=act.material_code,
                )
            )
        if act.input_category == "ELECTRICITY" and act.is_ppa_qualified and not act.evidence_sha256:
            flags.append(
                DetectedAnomaly(
                    code="FLAG_INVALID_PPA",
                    severity="WARNING",
                    title="Unverified Zero-Emission PPA Claim — CEA 0.716 Fallback Applied",
                    description=(
                        f"Electricity input '{act.raw_header}' claims 0.0 tCO2/MWh without a "
                        "verified PPA_CONTRACT attached. Engine forced India CEA Grid EF (0.716 tCO2/MWh)."
                    ),
                    regulatory_citation="IR (EU) 2025/2620 Annex IV Section D.2.4",
                    affected_entity_id=act.material_code,
                )
            )
        if (
            act.input_category == "ELECTRICITY"
            and act.material_code == "CAPTIVE_SOLAR_PPA"
            and not act.is_ppa_qualified
        ):
            flags.append(
                DetectedAnomaly(
                    code="FLAG_INVALID_PPA",
                    severity="WARNING",
                    title="PPA Physical-Link Criteria Not Met — Grid EF Applied",
                    description=(
                        f"Electricity entry '{act.raw_header}' failed PPA qualification criteria "
                        "and fell back to the India CEA Grid EF (0.716 tCO2/MWh)."
                    ),
                    regulatory_citation="IR (EU) 2025/2620 Annex IV Section D.2.4",
                    affected_entity_id=act.material_code,
                )
            )

    # 3. Missing Tier-2 precursor actuals
    for p in precursors:
        if p.used_default_fallback:
            flags.append(
                DetectedAnomaly(
                    code="FLAG_MISSING_PRECURSOR_ACTUALS",
                    severity="WARNING",
                    title=f"Tier-2 Precursor Fallback Penalty: {p.supplier_name}",
                    description=(
                        f"{p.quantity_tonnes} t of CN {p.precursor_cn_code} from {p.supplier_name} "
                        f"is using {p.default_reason} ({p.applied_see} tCO2/t vs base default "
                        f"{p.base_default_in_scope_see} tCO2/t). Incremental statutory mark-up "
                        f"penalty: €{p.fallback_penalty_eur}."
                    ),
                    regulatory_citation="IR (EU) 2025/2620 Annex III & Default Mark-Up Rules",
                    affected_entity_id=p.supplier_name,
                )
            )

    # 4. >15% Quarter-over-Quarter swing check
    if prior_quarter_direct_see and prior_quarter_direct_see > Decimal("0"):
        delta_pct = (
            abs(physics.actual_direct_see - prior_quarter_direct_see) / prior_quarter_direct_see
        ) * Decimal("100")
        delta_pct_q = delta_pct.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if delta_pct_q > Decimal("15.00"):
            flags.append(
                DetectedAnomaly(
                    code="FLAG_QOQ_SWING",
                    severity="WARNING",
                    title=f"Quarter-over-Quarter SEE Swing ({delta_pct_q}%)",
                    description=(
                        f"Direct SEE moved from {prior_quarter_direct_see} to "
                        f"{physics.actual_direct_see} tCO2/t (>{Decimal('15.00')}% variance). "
                        "Verifier inquiry expected."
                    ),
                    regulatory_citation="IR (EU) 2025/2620 Art. 8 & Verifier Materiality Checks",
                )
            )

    # 5. Scope transparency note
    if not physics.indirect_in_scope:
        flags.append(
            DetectedAnomaly(
                code="INFO_ANNEX_II_INDIRECT_EXCLUDED",
                severity="INFO",
                title="Annex II Indirect Emissions Excluded from Charge",
                description=(
                    f"CN {physics.cn_code} is an Annex II good. Indirect electricity emissions "
                    f"({physics.actual_indirect_see} tCO2/t) are recorded for audit transparency "
                    "only and excluded from CBAM certificate liability."
                ),
                regulatory_citation="Regulation (EU) 2023/956, Annex II",
            )
        )
    else:
        flags.append(
            DetectedAnomaly(
                code="INFO_INDIRECT_IN_SCOPE",
                severity="INFO",
                title="Indirect Emissions Included in Charge",
                description=(
                    f"CN {physics.cn_code} is outside Annex II (Cement/Fertilizer scope). "
                    f"Indirect emissions ({physics.actual_indirect_see} tCO2/t) are included in "
                    "CBAM certificate liability."
                ),
                regulatory_citation="Regulation (EU) 2023/956, Art. 7(2) & Annex I",
            )
        )

    # 6. De minimis buyers notification
    if has_de_minimis_buyers:
        names = ", ".join(de_minimis_buyer_names or [])
        flags.append(
            DetectedAnomaly(
                code="INFO_DE_MINIMIS_EXEMPTION",
                severity="INFO",
                title="50-Tonne De Minimis Buyer Exemption Applied",
                description=(
                    f"Buyers below the 50t cumulative annual threshold ({names}) are flagged "
                    "DE_MINIMIS_EXEMPT with €0 certificate charge."
                ),
                regulatory_citation="CBAM Simplification Package (Art. 2a 50t Threshold)",
            )
        )

    return flags
