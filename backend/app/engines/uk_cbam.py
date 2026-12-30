from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional

QUANT_6 = Decimal("0.000001")
QUANT_4 = Decimal("0.0001")
QUANT_2 = Decimal("0.01")

UK_CBAM_THRESHOLD_GBP = Decimal("50000.00")
UK_CBAM_COVERED_SECTORS: frozenset[str] = frozenset({
    "ALUMINIUM", "CEMENT", "FERTILISER", "HYDROGEN", "IRON_STEEL",
})

# Normalize US/EU spelling to canonical HMRC UK CBAM sector names
_SECTOR_ALIAS_MAP: dict[str, str] = {
    "ALUMINUM": "ALUMINIUM",
    "ALUMINIUM": "ALUMINIUM",
    "FERTILIZER": "FERTILISER",
    "FERTILISER": "FERTILISER",
    "CEMENT": "CEMENT",
    "HYDROGEN": "HYDROGEN",
    "IRON_STEEL": "IRON_STEEL",
    "STEEL": "IRON_STEEL",
}


def normalize_uk_sector(sector: str, cn_code: Optional[str] = None) -> str:
    """Validate and normalize sector for UK CBAM (5 covered sectors, NO electricity)."""
    if cn_code:
        digits = "".join(ch for ch in cn_code if ch.isdigit())
        if digits.startswith("2716"):
            raise ValueError(
                "UK CBAM excludes Electricity (CN 2716*). Covered sectors: "
                "Aluminium, Cement, Fertiliser, Hydrogen, Iron & Steel."
            )
    key = sector.strip().upper()
    if key == "ELECTRICITY":
        raise ValueError(
            "UK CBAM excludes Electricity. Covered sectors: "
            "Aluminium, Cement, Fertiliser, Hydrogen, Iron & Steel."
        )
    if key not in _SECTOR_ALIAS_MAP:
        raise ValueError(f"Unsupported UK CBAM sector: '{sector}'.")
    return _SECTOR_ALIAS_MAP[key]


@dataclass
class UKCBAMCalculationResult:
    period_key: str
    sector: str
    cn_code: str
    live_from: str
    indirect_in_scope: bool  # Always False from 1 Jan 2027 (UK Autumn Budget 2025 / GOV.UK Sept 2026)
    net_export_tonnes: Decimal
    actual_direct_see: Decimal
    actual_indirect_see_excluded: Decimal
    total_direct_tco2: Decimal
    uk_ets_ref_gbp_per_tco2: Decimal
    free_allowance_adj_pct: Decimal
    effective_tax_rate_gbp_per_tco2: Decimal
    gross_uk_liability_gbp: Decimal
    carbon_price_relief_gbp: Decimal
    net_uk_liability_gbp: Decimal
    customs_value_gbp: Decimal
    uk_threshold_gbp: Decimal
    uk_threshold_exempt: bool
    default_see_reference: Decimal
    default_uk_liability_gbp: Decimal
    savings_vs_default_gbp: Decimal
    eu_liability_eur_equivalent: Decimal
    eu_liability_gbp_equivalent: Decimal
    eur_to_gbp_rate: Decimal
    delta_uk_minus_eu_gbp: Decimal
    effective_tax_per_tonne_gbp: Decimal
    regime_notes: list[str]


def compute_uk_cbam_liability(
    *,
    period_key: str,
    sector: str,
    cn_code: str,
    net_export_tonnes: Decimal,
    actual_direct_see: Decimal,
    actual_indirect_see: Decimal,
    default_direct_see: Decimal,
    uk_ets_ref_gbp_per_tco2: Decimal,
    free_allowance_adj_pct: Decimal,
    effective_tax_rate_gbp_per_tco2: Decimal,
    eu_actual_liability_eur: Decimal,
    eur_to_gbp_rate: Decimal = Decimal("0.8400"),
    carbon_price_paid_gbp: Decimal = Decimal("0.00"),
    cumulative_12m_customs_value_gbp: Optional[Decimal] = None,
    unit_customs_value_gbp_per_tonne: Decimal = Decimal("750.00"),
    declaration_basis: str = "ACTUAL",
) -> UKCBAMCalculationResult:
    """Deterministic UK CBAM engine (live 1 January 2027) using pure Decimal arithmetic.

    Rules modeled:
    - 5 covered sectors: Aluminium, Cement, Fertiliser, Hydrogen, Iron & Steel (no electricity).
    - Direct emissions only (indirect emissions excluded from scope from 1 Jan 2027).
    - Quarterly HMRC sector-specific tax rate (GBP/tCO2) replaces EU SEFA deduction.
    - £50,000 rolling 12-month importer customs value threshold.
    - Relief for effectively paid third-country carbon prices (e.g. India CCTS in GBP).
    """
    uk_sector = normalize_uk_sector(sector, cn_code=cn_code)
    tonnes = max(Decimal("0.0000"), net_export_tonnes).quantize(QUANT_4, rounding=ROUND_HALF_UP)
    direct_see = max(Decimal("0.000000"), actual_direct_see).quantize(QUANT_6, rounding=ROUND_HALF_UP)
    indirect_excl = max(Decimal("0.000000"), actual_indirect_see).quantize(QUANT_6, rounding=ROUND_HALF_UP)
    def_see = max(Decimal("0.000000"), default_direct_see).quantize(QUANT_6, rounding=ROUND_HALF_UP)

    total_direct_tco2 = (tonnes * direct_see).quantize(QUANT_6, rounding=ROUND_HALF_UP)
    tax_rate = effective_tax_rate_gbp_per_tco2.quantize(QUANT_4, rounding=ROUND_HALF_UP)
    gross_gbp = (total_direct_tco2 * tax_rate).quantize(QUANT_2, rounding=ROUND_HALF_UP)
    default_gross_gbp = (tonnes * def_see * tax_rate).quantize(QUANT_2, rounding=ROUND_HALF_UP)

    customs_value = (
        cumulative_12m_customs_value_gbp
        if cumulative_12m_customs_value_gbp is not None
        else (tonnes * unit_customs_value_gbp_per_tonne)
    ).quantize(QUANT_2, rounding=ROUND_HALF_UP)
    threshold_exempt = customs_value < UK_CBAM_THRESHOLD_GBP

    notes: list[str] = [
        "UK CBAM live from 1 January 2027 across 5 sectors (Aluminium, Cement, Fertiliser, Hydrogen, Iron & Steel); Electricity excluded.",
        f"Direct emissions only: indirect electricity SEE ({indirect_excl} tCO2/t) is excluded per UK Autumn Budget 2025 / GOV.UK Sept 2026.",
        f"Quarterly HMRC rate £{tax_rate}/tCO2 applied directly (UK ETS £{uk_ets_ref_gbp_per_tco2}/t adjusted for {free_allowance_adj_pct * Decimal('100'):.1f}% free-allowance factor; no EU SEFA subtraction).",
    ]

    requested_relief = max(Decimal("0.00"), carbon_price_paid_gbp).quantize(QUANT_2, rounding=ROUND_HALF_UP)
    if declaration_basis.upper() == "DEFAULT" and requested_relief > Decimal("0.00"):
        relief_applied = Decimal("0.00")
        notes.append(
            "Third-country carbon price relief held at £0.00 on default-value basis pending verified actual evidence."
        )
    else:
        relief_applied = requested_relief

    if threshold_exempt:
        net_gbp = Decimal("0.00")
        savings_gbp = Decimal("0.00")
        notes.append(
            f"Importer cumulative 12-month customs value (£{customs_value:,.2f}) is below £50,000.00 UK CBAM threshold (EXEMPT)."
        )
    else:
        net_gbp = max(Decimal("0.00"), gross_gbp - relief_applied).quantize(QUANT_2, rounding=ROUND_HALF_UP)
        savings_gbp = (default_gross_gbp - net_gbp).quantize(QUANT_2, rounding=ROUND_HALF_UP)

    eu_gbp_equiv = (eu_actual_liability_eur * eur_to_gbp_rate).quantize(QUANT_2, rounding=ROUND_HALF_UP)
    delta_uk_minus_eu = (net_gbp - eu_gbp_equiv).quantize(QUANT_2, rounding=ROUND_HALF_UP)
    eff_per_t = (
        (net_gbp / tonnes).quantize(QUANT_2, rounding=ROUND_HALF_UP)
        if tonnes > Decimal("0")
        else Decimal("0.00")
    )

    return UKCBAMCalculationResult(
        period_key=period_key,
        sector=uk_sector,
        cn_code=cn_code,
        live_from="2027-01-01",
        indirect_in_scope=False,
        net_export_tonnes=tonnes,
        actual_direct_see=direct_see,
        actual_indirect_see_excluded=indirect_excl,
        total_direct_tco2=total_direct_tco2,
        uk_ets_ref_gbp_per_tco2=uk_ets_ref_gbp_per_tco2.quantize(QUANT_4, rounding=ROUND_HALF_UP),
        free_allowance_adj_pct=free_allowance_adj_pct.quantize(QUANT_4, rounding=ROUND_HALF_UP),
        effective_tax_rate_gbp_per_tco2=tax_rate,
        gross_uk_liability_gbp=gross_gbp,
        carbon_price_relief_gbp=relief_applied,
        net_uk_liability_gbp=net_gbp,
        customs_value_gbp=customs_value,
        uk_threshold_gbp=UK_CBAM_THRESHOLD_GBP,
        uk_threshold_exempt=threshold_exempt,
        default_see_reference=def_see,
        default_uk_liability_gbp=default_gross_gbp,
        savings_vs_default_gbp=savings_gbp,
        eu_liability_eur_equivalent=eu_actual_liability_eur.quantize(QUANT_2, rounding=ROUND_HALF_UP),
        eu_liability_gbp_equivalent=eu_gbp_equiv,
        eur_to_gbp_rate=eur_to_gbp_rate.quantize(QUANT_4, rounding=ROUND_HALF_UP),
        delta_uk_minus_eu_gbp=delta_uk_minus_eu,
        effective_tax_per_tonne_gbp=eff_per_t,
        regime_notes=notes,
    )
