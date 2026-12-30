from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional

from backend.app.db.schemas import (
    NormalizedActivityRecord,
    PhysicsCalculationResult,
    PrecursorInputSpec,
)

QUANT_6 = Decimal("0.000001")
QUANT_4 = Decimal("0.0001")
QUANT_2 = Decimal("0.01")

DEFAULT_MASS_BALANCE_TOLERANCE_PCT = Decimal("3.0000")
CEA_GRID_EF_FALLBACK_TCO2_PER_MWH = Decimal("0.716000")


@dataclass
class EvaluatedPrecursorResult:
    precursor_cn_code: str
    supplier_name: str
    stock_type: str
    quantity_tonnes: Decimal
    applied_direct_see: Decimal
    applied_indirect_see: Decimal
    applied_see: Decimal
    used_default_fallback: bool
    default_reason: str
    base_default_in_scope_see: Decimal
    marked_up_default_in_scope_see: Decimal
    emissions_direct_tco2: Decimal
    emissions_indirect_tco2: Decimal
    fallback_penalty_eur: Decimal


@dataclass
class PrecursorRollupSummary:
    items: list[EvaluatedPrecursorResult] = field(default_factory=list)
    total_precursor_direct_tco2: Decimal = Decimal("0.000000")
    total_precursor_indirect_tco2: Decimal = Decimal("0.000000")
    total_fallback_penalty_eur: Decimal = Decimal("0.00")


def evaluate_precursor_item(
    spec: PrecursorInputSpec,
    *,
    reporting_year: int,
    indirect_in_scope: bool,
    base_default_direct_see: Decimal,
    base_default_indirect_see: Decimal,
    default_markup_pct: Decimal,
    ets_price_eur: Decimal,
    pre_2026_transition_verified: bool = False,
) -> EvaluatedPrecursorResult:
    """Apply CBAM precursor actual-vs-default and 2026 pre-existing stock rules.

    Pure Decimal math — zero LLM calls.
    """
    base_default_in_scope = base_default_direct_see + (
        base_default_indirect_see if indirect_in_scope else Decimal("0")
    )
    marked_up_default_direct = (
        base_default_direct_see * (Decimal("1") + default_markup_pct)
    ).quantize(QUANT_6, rounding=ROUND_HALF_UP)
    marked_up_default_indirect = (
        base_default_indirect_see * (Decimal("1") + default_markup_pct)
    ).quantize(QUANT_6, rounding=ROUND_HALF_UP)
    marked_up_default_in_scope = marked_up_default_direct + (
        marked_up_default_indirect if indirect_in_scope else Decimal("0")
    )

    has_verified_actual = (
        spec.actual_direct_see is not None
        and spec.chase_status not in {"PENDING_VERIFICATION_APPROVAL", "REJECTED_OUT_OF_BOUNDS"}
        and (spec.evidence_sha256 is not None or spec.chase_status == "VERIFIED_ACTUAL")
    )

    if has_verified_actual:
        applied_direct = spec.actual_direct_see.quantize(QUANT_6, rounding=ROUND_HALF_UP)  # type: ignore[union-attr]
        applied_indirect = (spec.actual_indirect_see or Decimal("0")).quantize(
            QUANT_6, rounding=ROUND_HALF_UP
        )
        used_fallback = False
        reason = "VERIFIED_SUPPLIER_ACTUAL"
    elif (
        reporting_year == 2026
        and spec.stock_type == "PRE_2026_SELF_PRODUCED"
        and spec.actual_direct_see is not None
    ):
        applied_direct = spec.actual_direct_see.quantize(QUANT_6, rounding=ROUND_HALF_UP)
        applied_indirect = (spec.actual_indirect_see or Decimal("0")).quantize(
            QUANT_6, rounding=ROUND_HALF_UP
        )
        used_fallback = False
        reason = "SELF_PROXY_2026"
    elif (
        reporting_year == 2026
        and spec.stock_type == "PRE_2026_PURCHASED"
        and pre_2026_transition_verified
    ):
        applied_direct = base_default_direct_see.quantize(QUANT_6, rounding=ROUND_HALF_UP)
        applied_indirect = base_default_indirect_see.quantize(QUANT_6, rounding=ROUND_HALF_UP)
        used_fallback = True
        reason = "2026_PRE_EXISTING_PURCHASED_BASE_DEFAULT"
    else:
        applied_direct = marked_up_default_direct
        applied_indirect = marked_up_default_indirect
        used_fallback = True
        reason = "MISSING_ACTUALS_MARKED_UP_DEFAULT"

    applied_in_scope = applied_direct + (applied_indirect if indirect_in_scope else Decimal("0"))
    em_direct = (spec.quantity_tonnes * applied_direct).quantize(QUANT_6, rounding=ROUND_HALF_UP)
    em_indirect = (spec.quantity_tonnes * applied_indirect).quantize(
        QUANT_6, rounding=ROUND_HALF_UP
    )

    # Statutory mark-up surcharge penalty incurred strictly due to missing actuals
    if used_fallback and applied_in_scope > base_default_in_scope:
        penalty_eur = (
            spec.quantity_tonnes * (applied_in_scope - base_default_in_scope) * ets_price_eur
        ).quantize(QUANT_2, rounding=ROUND_HALF_UP)
    else:
        penalty_eur = Decimal("0.00")

    return EvaluatedPrecursorResult(
        precursor_cn_code=spec.precursor_cn_code,
        supplier_name=spec.supplier_name,
        stock_type=spec.stock_type,
        quantity_tonnes=spec.quantity_tonnes,
        applied_direct_see=applied_direct,
        applied_indirect_see=applied_indirect,
        applied_see=applied_in_scope,
        used_default_fallback=used_fallback,
        default_reason=reason,
        base_default_in_scope_see=base_default_in_scope.quantize(QUANT_6, rounding=ROUND_HALF_UP),
        marked_up_default_in_scope_see=marked_up_default_in_scope.quantize(
            QUANT_6, rounding=ROUND_HALF_UP
        ),
        emissions_direct_tco2=em_direct,
        emissions_indirect_tco2=em_indirect,
        fallback_penalty_eur=penalty_eur,
    )


def compute_cbam_physics(
    *,
    cn_code: str,
    production_route: str,
    reporting_year: int,
    indirect_in_scope: bool,
    net_output_tonnes: Decimal,
    saleable_scrap_tonnes: Decimal,
    process_loss_tonnes: Decimal,
    metallic_input_tonnes: Decimal,
    activities: list[NormalizedActivityRecord],
    precursor_rollup: PrecursorRollupSummary,
    thermodynamic_min_see: Decimal,
    thermodynamic_max_see: Decimal,
    mass_balance_tolerance_pct: Decimal = DEFAULT_MASS_BALANCE_TOLERANCE_PCT,
) -> PhysicsCalculationResult:
    """Deterministic CBAM mass-balance, thermodynamic bounds, and SEE calculation engine."""
    if net_output_tonnes <= Decimal("0"):
        raise ValueError("net_output_tonnes must be greater than zero")

    errors: list[str] = []

    # 1. Mass balance check
    total_accounted_output = net_output_tonnes + saleable_scrap_tonnes + process_loss_tonnes
    if metallic_input_tonnes <= Decimal("0"):
        mass_balance_error_pct = Decimal("100.0000")
        mass_balance_valid = False
        errors.append("ERR_MASS_BALANCE_VIOLATION: Metallic input tonnage must be > 0.")
    else:
        raw_err_pct = (
            (total_accounted_output - metallic_input_tonnes) / metallic_input_tonnes
        ) * Decimal("100")
        mass_balance_error_pct = raw_err_pct.quantize(QUANT_4, rounding=ROUND_HALF_UP)
        mass_balance_valid = True

        # Physically impossible yield (>100.5% finished product over metallic charge)
        if net_output_tonnes > metallic_input_tonnes * Decimal("1.005"):
            mass_balance_valid = False
            errors.append(
                f"ERR_MASS_BALANCE_VIOLATION: Net saleable output ({net_output_tonnes}t) exceeds "
                f"metallic input ({metallic_input_tonnes}t)."
            )
        elif abs(mass_balance_error_pct) > mass_balance_tolerance_pct:
            mass_balance_valid = False
            errors.append(
                f"ERR_MASS_BALANCE_VIOLATION: Output+scrap+loss ({total_accounted_output}t) vs "
                f"metallic input ({metallic_input_tonnes}t) deviates by {mass_balance_error_pct}% "
                f"(limit ±{mass_balance_tolerance_pct}%)."
            )

    # 2. Direct & indirect own installation emissions
    # Enforce hard PPA verification rule: unverified PPA claim without linked PPA_CONTRACT hash
    # falls back strictly to India CEA Grid EF (0.716 tCO2/MWh) instead of allowing 0.0 EF!
    own_direct_tco2 = Decimal("0.000000")
    own_indirect_tco2 = Decimal("0.000000")
    for act in activities:
        if act.input_category in {"FUEL", "PROCESS_MATERIAL"}:
            own_direct_tco2 += act.computed_tco2
        elif act.input_category == "ELECTRICITY":
            if act.is_ppa_qualified and not act.evidence_sha256:
                fallback_em = (
                    act.normalized_quantity * CEA_GRID_EF_FALLBACK_TCO2_PER_MWH
                ).quantize(QUANT_6, rounding=ROUND_HALF_UP)
                own_indirect_tco2 += fallback_em
            else:
                own_indirect_tco2 += act.computed_tco2

    direct_emissions_tco2 = (
        own_direct_tco2 + precursor_rollup.total_precursor_direct_tco2
    ).quantize(QUANT_6, rounding=ROUND_HALF_UP)
    indirect_emissions_tco2 = (
        own_indirect_tco2 + precursor_rollup.total_precursor_indirect_tco2
    ).quantize(QUANT_6, rounding=ROUND_HALF_UP)

    # 3. Specific Embedded Emissions (tCO2e / tonne net output)
    actual_direct_see = (direct_emissions_tco2 / net_output_tonnes).quantize(
        QUANT_6, rounding=ROUND_HALF_UP
    )
    actual_indirect_see = (indirect_emissions_tco2 / net_output_tonnes).quantize(
        QUANT_6, rounding=ROUND_HALF_UP
    )
    actual_total_see = (actual_direct_see + actual_indirect_see).quantize(
        QUANT_6, rounding=ROUND_HALF_UP
    )
    in_scope_actual_see = actual_total_see if indirect_in_scope else actual_direct_see

    # 4. Thermodynamic plausibility bounds check (on direct SEE per CN & production route)
    thermodynamic_bound_valid = (
        thermodynamic_min_see <= actual_direct_see <= thermodynamic_max_see
    )
    if not thermodynamic_bound_valid:
        errors.append(
            f"ERR_THERMODYNAMIC_BOUND: Actual direct SEE {actual_direct_see} tCO2/t for CN {cn_code} "
            f"({production_route}) falls outside physical envelope "
            f"[{thermodynamic_min_see}, {thermodynamic_max_see}] tCO2/t."
        )

    return PhysicsCalculationResult(
        cn_code=cn_code,
        production_route=production_route,
        reporting_year=reporting_year,
        indirect_in_scope=indirect_in_scope,
        net_output_tonnes=net_output_tonnes.quantize(QUANT_4, rounding=ROUND_HALF_UP),
        saleable_scrap_tonnes=saleable_scrap_tonnes.quantize(QUANT_4, rounding=ROUND_HALF_UP),
        process_loss_tonnes=process_loss_tonnes.quantize(QUANT_4, rounding=ROUND_HALF_UP),
        metallic_input_tonnes=metallic_input_tonnes.quantize(QUANT_4, rounding=ROUND_HALF_UP),
        mass_balance_error_pct=mass_balance_error_pct,
        mass_balance_valid=mass_balance_valid,
        thermodynamic_bound_valid=thermodynamic_bound_valid,
        direct_emissions_tco2=direct_emissions_tco2,
        indirect_emissions_tco2=indirect_emissions_tco2,
        precursor_emissions_tco2=(
            precursor_rollup.total_precursor_direct_tco2
            + (
                precursor_rollup.total_precursor_indirect_tco2
                if indirect_in_scope
                else Decimal("0")
            )
        ).quantize(QUANT_6, rounding=ROUND_HALF_UP),
        actual_direct_see=actual_direct_see,
        actual_indirect_see=actual_indirect_see,
        actual_total_see=actual_total_see,
        in_scope_actual_see=in_scope_actual_see,
        errors=errors,
    )
