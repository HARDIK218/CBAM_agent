from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional

from backend.app.db.schemas import NormalizedActivityRecord
from backend.app.engines.cbam_physics import EvaluatedPrecursorResult

QUANT_6 = Decimal("0.000001")
QUANT_4 = Decimal("0.0001")
QUANT_2 = Decimal("0.01")

# IR (EU) 2025/2546 Article 5 materiality thresholds
MATERIALITY_PCT = Decimal("0.05")

# Auditable evidence-quality uncertainty bands
UNC_MISSING_HASH = Decimal("0.2500")          # ±25.0% missing immutable SHA-256 proof
UNC_UNCERTIFIED_SOLID_FUEL = Decimal("0.1200") # ±12.0% uncertified IPCC default NCV
UNC_LAB_CERT_SOLID_FUEL = Decimal("0.0200")    # ±2.0% ISO/IEC 17025 lab-certified NCV
UNC_CALIBRATED_METER_ELEC = Decimal("0.0150")  # ±1.5% calibrated utility meter PDF
UNC_STANDARD_METERED = Decimal("0.0250")       # ±2.5% metered fuel / process material with hash
UNC_VERIFIED_TIER2 = Decimal("0.0300")         # ±3.0% verified Tier-2 supplier actual SEE

SOLID_FUELS = {"INDIAN_STEAM_COAL", "IMPORTED_COKING_COAL", "PET_COKE"}


@dataclass
class MaterialityStreamResult:
    stream_id: str
    stream_type: str  # ACTIVITY | PRECURSOR
    label: str
    material_code: str
    evidence_tier: str
    in_scope_for_see: bool
    quantity_value: Decimal
    quantity_unit: str
    contribution_see_tco2_per_t: Decimal
    uncertainty_pct: Decimal
    partial_derivative_formula: str
    delta_see_tco2_per_t: Decimal
    pct_of_materiality_ceiling: Decimal
    risk_band: str  # HIGH | MEDIUM | LOW
    remediation_action: Optional[str] = None


@dataclass
class MaterialityAnalysisResult:
    cn_code: str
    reporting_year: int
    net_output_tonnes: Decimal
    indirect_in_scope: bool
    actual_in_scope_see: Decimal
    sefa_deduction: Decimal
    see_materiality_ceiling: Decimal   # 5% of total in-scope SEE (IR (EU) 2025/2546 Art. 5)
    sefa_materiality_ceiling: Decimal  # 5% of SEFA
    rss_combined_delta_see: Decimal
    rss_pct_of_ceiling: Decimal
    linear_worst_case_delta_see: Decimal
    linear_pct_of_ceiling: Decimal
    predicted_verifier_opinion: str    # SATISFACTORY_READY | SATISFACTORY_WITH_COMMENTS_RISK | UNSATISFACTORY_MATERIAL_RISK
    regulatory_basis: str
    items: list[MaterialityStreamResult] = field(default_factory=list)
    top_corrective_actions: list[dict[str, str]] = field(default_factory=list)


def _risk_band(pct_of_ceiling: Decimal) -> str:
    if pct_of_ceiling >= Decimal("50.00"):
        return "HIGH"
    if pct_of_ceiling >= Decimal("20.00"):
        return "MEDIUM"
    return "LOW"


def compute_materiality_risk(
    *,
    cn_code: str,
    reporting_year: int,
    net_output_tonnes: Decimal,
    indirect_in_scope: bool,
    actual_in_scope_see: Decimal,
    sefa_deduction: Decimal,
    activities: list[NormalizedActivityRecord],
    precursors: list[EvaluatedPrecursorResult],
    has_open_blockers: bool = False,
    has_open_warnings: bool = False,
    precursor_best_estimates: Optional[dict[str, Decimal]] = None,
) -> MaterialityAnalysisResult:
    """Analytical partial-derivative error propagation engine under IR (EU) 2025/2546 Art. 5.

    Pure decimal.Decimal math (including Decimal.sqrt() for RSS) — zero float(), zero LLM math.
    Materiality is 5% of total SEE per tonne (by CN code) and 5% of SEFA — NOT a tolerance band.
    """
    if net_output_tonnes <= Decimal("0"):
        raise ValueError("net_output_tonnes must be positive for materiality propagation")

    see_ceiling = (actual_in_scope_see * MATERIALITY_PCT).quantize(QUANT_6, rounding=ROUND_HALF_UP)
    sefa_ceiling = (sefa_deduction * MATERIALITY_PCT).quantize(QUANT_6, rounding=ROUND_HALF_UP)
    effective_ceiling = see_ceiling if see_ceiling > Decimal("0") else Decimal("0.000001")

    items: list[MaterialityStreamResult] = []
    has_missing_hash = False
    rss_sum_sq = Decimal("0")
    linear_sum = Decimal("0")

    # 1. Activity input streams (dSEE / dQ_i * delta_Q_i)
    for idx, act in enumerate(activities):
        in_scope = act.input_category in {"FUEL", "PROCESS_MATERIAL"} or (
            act.input_category == "ELECTRICITY" and indirect_in_scope
        )
        contrib_see = (act.computed_tco2 / net_output_tonnes).quantize(
            QUANT_6, rounding=ROUND_HALF_UP
        )

        if not act.evidence_sha256:
            has_missing_hash = True
            unc_pct = UNC_MISSING_HASH
            ev_tier = "MISSING_EVIDENCE_HASH"
            remediation = (
                f"Upload primary bill/invoice for '{act.raw_header}' ({act.material_code}) "
                f"to anchor SHA-256 lineage (cuts stream uncertainty from ±25% to ±2.5%)."
            )
        elif act.material_code in SOLID_FUELS and not act.ncv_cert_sha256:
            unc_pct = UNC_UNCERTIFIED_SOLID_FUEL
            ev_tier = "UNCERTIFIED_DEFAULT_NCV"
            remediation = (
                f"Attach ISO/IEC 17025 lab NCV certificate for '{act.raw_header}' "
                f"(cuts uncertainty from ±12% to ±2.0%)."
            )
        elif act.material_code in SOLID_FUELS and act.ncv_cert_sha256:
            unc_pct = UNC_LAB_CERT_SOLID_FUEL
            ev_tier = "ISO_17025_LAB_CERTIFIED_NCV"
            remediation = None
        elif act.input_category == "ELECTRICITY":
            unc_pct = UNC_CALIBRATED_METER_ELEC
            ev_tier = "CALIBRATED_UTILITY_METER" if not act.is_ppa_qualified else "VERIFIED_PPA_CONTRACT"
            remediation = None
        else:
            unc_pct = UNC_STANDARD_METERED
            ev_tier = "METERED_WITH_SHA256"
            remediation = None

        if in_scope:
            delta_see = (contrib_see * unc_pct).quantize(QUANT_6, rounding=ROUND_HALF_UP)
            formula = f"(∂SEE/∂Q = {contrib_see / act.normalized_quantity if act.normalized_quantity > 0 else Decimal('0'):.6f}) × ΔQ ({unc_pct * Decimal('100'):.1f}%)"
            rss_sum_sq += delta_see * delta_see
            linear_sum += delta_see
        else:
            delta_see = Decimal("0.000000")
            formula = "Annex II exclusion: ∂(Chargeable Direct SEE)/∂(Indirect Electricity) = 0"

        pct_of_ceil = (
            ((delta_see / effective_ceiling) * Decimal("100")).quantize(QUANT_2, rounding=ROUND_HALF_UP)
            if in_scope
            else Decimal("0.00")
        )

        items.append(
            MaterialityStreamResult(
                stream_id=f"ACT-{idx + 1}",
                stream_type="ACTIVITY",
                label=act.raw_header,
                material_code=act.material_code,
                evidence_tier=ev_tier,
                in_scope_for_see=in_scope,
                quantity_value=act.normalized_quantity.quantize(QUANT_4, rounding=ROUND_HALF_UP),
                quantity_unit=act.normalized_unit,
                contribution_see_tco2_per_t=contrib_see,
                uncertainty_pct=(unc_pct * Decimal("100")).quantize(QUANT_2, rounding=ROUND_HALF_UP),
                partial_derivative_formula=formula,
                delta_see_tco2_per_t=delta_see,
                pct_of_materiality_ceiling=pct_of_ceil,
                risk_band=_risk_band(pct_of_ceil) if in_scope else "LOW",
                remediation_action=remediation if in_scope else None,
            )
        )

    # 2. Tier-2 precursor streams (dSEE / dSEE_j * delta_SEE_j)
    best_map = precursor_best_estimates or {}
    for idx, p in enumerate(precursors):
        sens = (p.quantity_tonnes / net_output_tonnes).quantize(QUANT_6, rounding=ROUND_HALF_UP)
        contrib_see = (sens * p.applied_see).quantize(QUANT_6, rounding=ROUND_HALF_UP)

        if p.used_default_fallback:
            best_est = best_map.get(p.precursor_cn_code) or best_map.get(p.supplier_name) or p.base_default_in_scope_see
            spread = max(
                abs(p.applied_see - best_est),
                (p.applied_see * UNC_VERIFIED_TIER2).quantize(QUANT_6, rounding=ROUND_HALF_UP),
            )
            unc_pct = (
                ((spread / p.applied_see) * Decimal("100")).quantize(QUANT_2, rounding=ROUND_HALF_UP)
                if p.applied_see > Decimal("0")
                else Decimal("0.00")
            )
            ev_tier = "UNVERIFIED_TIER2_DEFAULT_FALLBACK"
            formula = f"(∂SEE/∂SEE_p = {sens:.4f}) × |applied {p.applied_see:.4f} − base {best_est:.4f}|"
            remediation = (
                f"Collect verified Q-period SEE sheet from {p.supplier_name} (CN {p.precursor_cn_code}) "
                f"to remove default mark-up spread and cut €{p.fallback_penalty_eur:,.2f} penalty."
            )
        else:
            spread = (p.applied_see * UNC_VERIFIED_TIER2).quantize(QUANT_6, rounding=ROUND_HALF_UP)
            unc_pct = (UNC_VERIFIED_TIER2 * Decimal("100")).quantize(QUANT_2, rounding=ROUND_HALF_UP)
            ev_tier = "VERIFIED_TIER2_ACTUAL"
            formula = f"(∂SEE/∂SEE_p = {sens:.4f}) × ΔSEE_p (±3.0% verified)"
            remediation = None

        delta_see = (sens * spread).quantize(QUANT_6, rounding=ROUND_HALF_UP)
        pct_of_ceil = ((delta_see / effective_ceiling) * Decimal("100")).quantize(
            QUANT_2, rounding=ROUND_HALF_UP
        )
        rss_sum_sq += delta_see * delta_see
        linear_sum += delta_see

        items.append(
            MaterialityStreamResult(
                stream_id=f"PREC-{idx + 1}",
                stream_type="PRECURSOR",
                label=f"{p.supplier_name} (CN {p.precursor_cn_code})",
                material_code=p.precursor_cn_code,
                evidence_tier=ev_tier,
                in_scope_for_see=True,
                quantity_value=p.quantity_tonnes.quantize(QUANT_4, rounding=ROUND_HALF_UP),
                quantity_unit="t",
                contribution_see_tco2_per_t=contrib_see,
                uncertainty_pct=unc_pct,
                partial_derivative_formula=formula,
                delta_see_tco2_per_t=delta_see,
                pct_of_materiality_ceiling=pct_of_ceil,
                risk_band=_risk_band(pct_of_ceil),
                remediation_action=remediation,
            )
        )

    # Sort descending by materiality impact
    items.sort(key=lambda x: x.delta_see_tco2_per_t, reverse=True)

    rss_delta = rss_sum_sq.sqrt().quantize(QUANT_6, rounding=ROUND_HALF_UP)
    linear_delta = linear_sum.quantize(QUANT_6, rounding=ROUND_HALF_UP)
    rss_pct = ((rss_delta / effective_ceiling) * Decimal("100")).quantize(
        QUANT_2, rounding=ROUND_HALF_UP
    )
    linear_pct = ((linear_delta / effective_ceiling) * Decimal("100")).quantize(
        QUANT_2, rounding=ROUND_HALF_UP
    )

    if has_open_blockers or has_missing_hash or rss_pct >= Decimal("100.00"):
        opinion = "UNSATISFACTORY_MATERIAL_RISK"
    elif has_open_warnings or rss_pct >= Decimal("50.00") or linear_pct >= Decimal("100.00"):
        opinion = "SATISFACTORY_WITH_COMMENTS_RISK"
    else:
        opinion = "SATISFACTORY_READY"

    top_actions: list[dict[str, str]] = []
    for item in items:
        if item.remediation_action and len(top_actions) < 3:
            top_actions.append(
                {
                    "rank": str(len(top_actions) + 1),
                    "stream": item.label,
                    "delta_see_tco2_per_t": str(item.delta_see_tco2_per_t),
                    "pct_of_ceiling": str(item.pct_of_materiality_ceiling),
                    "action": item.remediation_action,
                }
            )

    return MaterialityAnalysisResult(
        cn_code=cn_code,
        reporting_year=reporting_year,
        net_output_tonnes=net_output_tonnes.quantize(QUANT_4, rounding=ROUND_HALF_UP),
        indirect_in_scope=indirect_in_scope,
        actual_in_scope_see=actual_in_scope_see.quantize(QUANT_6, rounding=ROUND_HALF_UP),
        sefa_deduction=sefa_deduction.quantize(QUANT_6, rounding=ROUND_HALF_UP),
        see_materiality_ceiling=see_ceiling,
        sefa_materiality_ceiling=sefa_ceiling,
        rss_combined_delta_see=rss_delta,
        rss_pct_of_ceiling=rss_pct,
        linear_worst_case_delta_see=linear_delta,
        linear_pct_of_ceiling=linear_pct,
        predicted_verifier_opinion=opinion,
        regulatory_basis="IR (EU) 2025/2546 Art. 5 (5% of SEE by CN code & 5% of SEFA)",
        items=items,
        top_corrective_actions=top_actions,
    )
