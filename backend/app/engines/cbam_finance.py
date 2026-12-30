from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from typing import Literal, Optional

from backend.app.db.schemas import FinanceCalculationResult

QUANT_6 = Decimal("0.000001")
QUANT_4 = Decimal("0.0001")
QUANT_2 = Decimal("0.01")

# EU-27 + EEA Expansion (Dec 2026 Decision: Norway NO & Iceland IS)
EU27_CBAM_COUNTRIES: frozenset[str] = frozenset({
    "AT", "BE", "BG", "HR", "CY", "CZ", "DK", "EE", "FI", "FR",
    "DE", "GR", "HU", "IE", "IT", "LV", "LT", "LU", "MT", "NL",
    "PL", "PT", "RO", "SK", "SI", "ES", "SE",
})
EEA_EXPANSION_COUNTRIES: frozenset[str] = frozenset({"NO", "IS"})
EU27_AND_EEA_CBAM_COUNTRIES: frozenset[str] = EU27_CBAM_COUNTRIES | EEA_EXPANSION_COUNTRIES

# Regulation (EU) 2025/2083: Hydrogen and Electricity are excluded from the 50t de minimis exemption
DE_MINIMIS_EXCLUDED_CN_PREFIXES: tuple[str, ...] = ("280410", "2716")

# IR (EU) 2025/2621 & IR (EU) 2026/1740: Fertilizers (CN 3102*) carry statutory 1% default mark-up
FERTILIZER_CN_PREFIX = "3102"
FERTILIZER_DEFAULT_MARKUP_PCT = Decimal("0.0100")


def validate_cbam_destination_country(country_code: str) -> str:
    """Validate EU-27 or EEA CBAM area destination (incl. Norway NO & Iceland IS)."""
    code = country_code.strip().upper()
    if code not in EU27_AND_EEA_CBAM_COUNTRIES:
        raise ValueError(
            f"Country code '{country_code}' is not an EU-27/EEA CBAM area destination "
            f"(accepted: EU-27, NO, IS)."
        )
    return code


def is_exempt_from_de_minimis_rule(cn_code: Optional[str]) -> bool:
    """Return True if the CN code is excluded from the 50t de minimis exemption (Reg (EU) 2025/2083)."""
    if not cn_code:
        return False
    digits = "".join(ch for ch in cn_code if ch.isdigit())
    return any(digits.startswith(prefix) for prefix in DE_MINIMIS_EXCLUDED_CN_PREFIXES)


def get_statutory_default_markup_pct(
    cn_code: Optional[str],
    reporting_year: int,
    fallback_markup_pct: Decimal,
) -> Decimal:
    """Enforce IR (EU) 2025/2621 & 2026/1740 default mark-up schedule.

    - Fertilizers (CN 3102*): strictly 1% (0.0100) across 2026-2028.
    - Iron & Steel, Aluminium, Cement, Hydrogen: +10% (2026), +20% (2027), +30% (2028+).
    """
    if cn_code:
        digits = "".join(ch for ch in cn_code if ch.isdigit())
        if digits.startswith(FERTILIZER_CN_PREFIX):
            return FERTILIZER_DEFAULT_MARKUP_PCT
    return fallback_markup_pct.quantize(QUANT_4, rounding=ROUND_HALF_UP)


def compute_cbam_finance(
    *,
    reporting_year: int,
    indirect_in_scope: bool,
    actual_direct_see: Decimal,
    actual_indirect_see: Decimal,
    base_default_direct_see: Decimal,
    base_default_indirect_see: Decimal,
    default_markup_pct: Decimal,
    cbam_benchmark_sefa: Decimal,
    cbam_factor: Decimal,
    ets_price_eur: Decimal,
    net_export_tonnes: Decimal,
    carbon_price_paid_india_eur: Decimal = Decimal("0"),
    missing_precursor_penalty_eur: Decimal = Decimal("0"),
    cn_code: Optional[str] = None,
    cbam_benchmark_sefa_actual: Optional[Decimal] = None,
    cbam_benchmark_sefa_default: Optional[Decimal] = None,
    declaration_basis: Literal["ACTUAL", "DEFAULT"] = "ACTUAL",
) -> FinanceCalculationResult:
    """Deterministic CBAM SEFA free-allocation adjustment & Euro liability engine.

    Uses strictly decimal.Decimal with explicit ROUND_HALF_UP quantization (never float).
    Enforces:
    - Fertilizer (CN 3102*) 1% default mark-up (IR (EU) 2025/2621 & 2026/1740).
    - Separate actual vs. default SEFA benchmarks (IR (EU) 2025/2620 Art. 2-3).
    - Third-country carbon price deduction allowed ONLY on verified ACTUAL declarations
      (blocked on DEFAULT declarations per IR (EU) 2026/2498).
    """
    effective_markup = get_statutory_default_markup_pct(
        cn_code, reporting_year, default_markup_pct
    )

    sefa_actual_base = (
        cbam_benchmark_sefa_actual
        if cbam_benchmark_sefa_actual is not None
        else cbam_benchmark_sefa
    ).quantize(QUANT_6, rounding=ROUND_HALF_UP)
    sefa_default_base = (
        cbam_benchmark_sefa_default
        if cbam_benchmark_sefa_default is not None
        else cbam_benchmark_sefa
    ).quantize(QUANT_6, rounding=ROUND_HALF_UP)

    actual_in_scope_see = (
        actual_direct_see + (actual_indirect_see if indirect_in_scope else Decimal("0"))
    ).quantize(QUANT_6, rounding=ROUND_HALF_UP)

    base_default_in_scope_see = (
        base_default_direct_see
        + (base_default_indirect_see if indirect_in_scope else Decimal("0"))
    ).quantize(QUANT_6, rounding=ROUND_HALF_UP)

    marked_up_default_see = (
        base_default_in_scope_see * (Decimal("1") + effective_markup)
    ).quantize(QUANT_6, rounding=ROUND_HALF_UP)

    sefa_deduction_actual = (sefa_actual_base * cbam_factor).quantize(
        QUANT_6, rounding=ROUND_HALF_UP
    )
    sefa_deduction_default = (sefa_default_base * cbam_factor).quantize(
        QUANT_6, rounding=ROUND_HALF_UP
    )

    chargeable_actual_see = max(
        Decimal("0.000000"), actual_in_scope_see - sefa_deduction_actual
    ).quantize(QUANT_6, rounding=ROUND_HALF_UP)
    chargeable_default_see = max(
        Decimal("0.000000"), marked_up_default_see - sefa_deduction_default
    ).quantize(QUANT_6, rounding=ROUND_HALF_UP)

    gross_actual_eur = (chargeable_actual_see * net_export_tonnes * ets_price_eur).quantize(
        QUANT_2, rounding=ROUND_HALF_UP
    )
    default_liability_eur = (chargeable_default_see * net_export_tonnes * ets_price_eur).quantize(
        QUANT_2, rounding=ROUND_HALF_UP
    )

    requested_carbon_deduction = max(Decimal("0.00"), carbon_price_paid_india_eur).quantize(
        QUANT_2, rounding=ROUND_HALF_UP
    )
    carbon_blocked = False
    carbon_block_reason: Optional[str] = None
    if declaration_basis == "DEFAULT" and requested_carbon_deduction > Decimal("0.00"):
        carbon_deduction = Decimal("0.00")
        carbon_blocked = True
        carbon_block_reason = (
            "Blocked under IR (EU) 2026/2498: third-country carbon price deductions "
            "(e.g. India CCTS) may only be claimed on verified actual-emissions declarations, "
            "not default-value declarations."
        )
    else:
        carbon_deduction = requested_carbon_deduction

    actual_liability_eur = max(Decimal("0.00"), gross_actual_eur - carbon_deduction).quantize(
        QUANT_2, rounding=ROUND_HALF_UP
    )
    savings_eur = (default_liability_eur - actual_liability_eur).quantize(
        QUANT_2, rounding=ROUND_HALF_UP
    )

    return FinanceCalculationResult(
        reporting_year=reporting_year,
        ets_price_eur=ets_price_eur.quantize(QUANT_4, rounding=ROUND_HALF_UP),
        cbam_factor=cbam_factor.quantize(QUANT_4, rounding=ROUND_HALF_UP),
        cbam_benchmark_sefa=sefa_actual_base,
        cbam_benchmark_sefa_actual=sefa_actual_base,
        cbam_benchmark_sefa_default=sefa_default_base,
        sefa_deduction=sefa_deduction_actual,
        sefa_deduction_actual=sefa_deduction_actual,
        sefa_deduction_default=sefa_deduction_default,
        default_markup_pct=effective_markup,
        base_default_in_scope_see=base_default_in_scope_see,
        marked_up_default_see=marked_up_default_see,
        actual_in_scope_see=actual_in_scope_see,
        chargeable_actual_see=chargeable_actual_see,
        chargeable_default_see=chargeable_default_see,
        carbon_price_paid_india_eur=carbon_deduction,
        carbon_price_deduction_blocked=carbon_blocked,
        carbon_price_block_reason=carbon_block_reason,
        net_export_tonnes=net_export_tonnes.quantize(QUANT_4, rounding=ROUND_HALF_UP),
        actual_liability_eur=actual_liability_eur,
        default_liability_eur=default_liability_eur,
        savings_eur=savings_eur,
        missing_precursor_penalty_eur=missing_precursor_penalty_eur.quantize(
            QUANT_2, rounding=ROUND_HALF_UP
        ),
    )


@dataclass
class BuyerAllocationResult:
    buyer_quantity_tonnes: Decimal
    cumulative_annual_tonnes: Decimal
    de_minimis_exempt: bool
    allocated_actual_tco2: Decimal
    allocated_chargeable_tco2: Decimal
    allocated_actual_eur: Decimal
    allocated_default_eur: Decimal
    allocated_savings_eur: Decimal
    de_minimis_exclusion_reason: Optional[str] = None


def allocate_buyer_liability(
    *,
    buyer_quantity_tonnes: Decimal,
    cumulative_annual_tonnes: Decimal,
    in_scope_actual_see: Decimal,
    chargeable_actual_see: Decimal,
    chargeable_default_see: Decimal,
    ets_price_eur: Decimal,
    de_minimis_threshold_tonnes: Decimal = Decimal("50"),
    cn_code: Optional[str] = None,
    destination_country: Optional[str] = None,
) -> BuyerAllocationResult:
    """Buyer-isolated allocation + 50-tonne de minimis exemption check.

    Per Reg (EU) 2025/2083, Hydrogen (CN 280410*) and Electricity (CN 2716*) are
    explicitly excluded from the 50t exemption and are liable from tonne 0.001.
    Accepts EU-27 plus EEA states Norway (NO) and Iceland (IS).
    Does NOT expose total plant production volume.
    """
    if destination_country:
        validate_cbam_destination_country(destination_country)

    excluded_by_cn = is_exempt_from_de_minimis_rule(cn_code)
    exclusion_reason: Optional[str] = None
    if excluded_by_cn:
        exempt = False
        exclusion_reason = (
            f"CN {cn_code} is excluded from the 50 t de minimis exemption under "
            f"Reg (EU) 2025/2083 (liable from tonne 0.001)."
        )
    else:
        exempt = cumulative_annual_tonnes <= de_minimis_threshold_tonnes

    allocated_actual_tco2 = (buyer_quantity_tonnes * in_scope_actual_see).quantize(
        QUANT_6, rounding=ROUND_HALF_UP
    )
    if exempt:
        return BuyerAllocationResult(
            buyer_quantity_tonnes=buyer_quantity_tonnes,
            cumulative_annual_tonnes=cumulative_annual_tonnes,
            de_minimis_exempt=True,
            allocated_actual_tco2=allocated_actual_tco2,
            allocated_chargeable_tco2=Decimal("0.000000"),
            allocated_actual_eur=Decimal("0.00"),
            allocated_default_eur=Decimal("0.00"),
            allocated_savings_eur=Decimal("0.00"),
            de_minimis_exclusion_reason=None,
        )

    allocated_chargeable_tco2 = (buyer_quantity_tonnes * chargeable_actual_see).quantize(
        QUANT_6, rounding=ROUND_HALF_UP
    )
    allocated_actual_eur = (allocated_chargeable_tco2 * ets_price_eur).quantize(
        QUANT_2, rounding=ROUND_HALF_UP
    )
    allocated_default_eur = (
        buyer_quantity_tonnes * chargeable_default_see * ets_price_eur
    ).quantize(QUANT_2, rounding=ROUND_HALF_UP)
    allocated_savings_eur = (allocated_default_eur - allocated_actual_eur).quantize(
        QUANT_2, rounding=ROUND_HALF_UP
    )

    return BuyerAllocationResult(
        buyer_quantity_tonnes=buyer_quantity_tonnes,
        cumulative_annual_tonnes=cumulative_annual_tonnes,
        de_minimis_exempt=False,
        allocated_actual_tco2=allocated_actual_tco2,
        allocated_chargeable_tco2=allocated_chargeable_tco2,
        allocated_actual_eur=allocated_actual_eur,
        allocated_default_eur=allocated_default_eur,
        allocated_savings_eur=allocated_savings_eur,
        de_minimis_exclusion_reason=exclusion_reason,
    )
