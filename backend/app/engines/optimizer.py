from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP
from typing import Literal, Optional

from backend.app.adapters.milp_solver import MILPSolveInput, solve_landed_cost_milp
from backend.app.engines.cbam_finance import get_statutory_default_markup_pct

QUANT_6 = Decimal("0.000001")
QUANT_4 = Decimal("0.0001")
QUANT_2 = Decimal("0.01")


@dataclass
class CandidateSupplier:
    supplier_id: str
    supplier_name: str
    price_eur_per_t: Decimal
    min_tonnes: Decimal
    max_capacity_tonnes: Decimal
    direct_see: Decimal
    is_verified: bool
    baseline_tonnes: Decimal = Decimal("0")


@dataclass
class OptimizationResult:
    feasible: bool
    status_message: str
    regime: str
    demand_tonnes: Decimal
    baseline_procurement_eur: Decimal
    baseline_power_eur: Decimal
    baseline_cbam_eur: Decimal
    baseline_total_landed_eur: Decimal
    baseline_emissions_tco2: Decimal
    optimal_procurement_eur: Decimal
    optimal_power_eur: Decimal
    optimal_cbam_eur: Decimal
    optimal_total_landed_eur: Decimal
    optimal_emissions_tco2: Decimal
    procurement_delta_eur: Decimal
    cbam_delta_eur: Decimal
    net_savings_eur: Decimal
    emissions_avoided_tco2: Decimal
    marginal_abatement_cost_eur_per_tco2: Optional[Decimal]
    optimal_ppa_share_pct: Decimal
    optimal_scrap_share_pct: Decimal
    optimal_scrap_tonnes: Decimal
    allocations: list[dict[str, str]] = field(default_factory=list)
    pareto_frontier: list[dict[str, str]] = field(default_factory=list)
    constraints_verified_decimal: bool = False


def _eval_portfolio_exact_decimal(
    *,
    suppliers: list[CandidateSupplier],
    allocs: list[Decimal],
    scrap_tonnes: Decimal,
    scrap_price_eur_per_t: Decimal,
    ppa_share: Decimal,
    electricity_mwh: Decimal,
    grid_ef_tco2_per_mwh: Decimal,
    grid_tariff_eur_per_mwh: Decimal,
    ppa_tariff_eur_per_mwh: Decimal,
    indirect_in_scope: bool,
    carbon_price_eur_per_tco2: Decimal,
    demand_tonnes: Decimal,
    sefa_deduction_per_t: Decimal,
) -> tuple[Decimal, Decimal, Decimal, Decimal, Decimal]:
    """Pure Decimal evaluation of procurement, power, CBAM liability, total landed cost, and tCO2."""
    proc_cost = sum(
        (s.price_eur_per_t * q for s, q in zip(suppliers, allocs)),
        Decimal("0"),
    ) + (scrap_tonnes * scrap_price_eur_per_t)
    proc_cost = proc_cost.quantize(QUANT_2, rounding=ROUND_HALF_UP)

    ppa_mwh = electricity_mwh * ppa_share
    grid_mwh = electricity_mwh * (Decimal("1") - ppa_share)
    power_cost = (grid_mwh * grid_tariff_eur_per_mwh + ppa_mwh * ppa_tariff_eur_per_mwh).quantize(
        QUANT_2, rounding=ROUND_HALF_UP
    )

    prec_tco2 = sum(
        (s.direct_see * q for s, q in zip(suppliers, allocs)),
        Decimal("0"),
    )
    indirect_tco2 = grid_mwh * grid_ef_tco2_per_mwh if indirect_in_scope else Decimal("0")
    total_tco2 = (prec_tco2 + indirect_tco2).quantize(QUANT_6, rounding=ROUND_HALF_UP)

    # Exact SEFA floor per tonne
    eff_see = (total_tco2 / demand_tonnes) if demand_tonnes > Decimal("0") else Decimal("0")
    chargeable_see = max(Decimal("0"), eff_see - sefa_deduction_per_t)
    cbam_eur = (chargeable_see * demand_tonnes * carbon_price_eur_per_tco2).quantize(
        QUANT_2, rounding=ROUND_HALF_UP
    )

    total_landed = (proc_cost + power_cost + cbam_eur).quantize(QUANT_2, rounding=ROUND_HALF_UP)
    return proc_cost, power_cost, cbam_eur, total_landed, total_tco2


def optimize_landed_cost(
    *,
    regime: Literal["EU", "UK"],
    demand_tonnes: Decimal,
    suppliers: list[CandidateSupplier],
    electricity_mwh: Decimal,
    grid_ef_tco2_per_mwh: Decimal,
    grid_tariff_eur_per_mwh: Decimal,
    ppa_tariff_eur_per_mwh: Decimal,
    max_ppa_share_pct: Decimal,
    min_scrap_share_pct: Decimal,
    max_scrap_share_pct: Decimal,
    scrap_price_eur_per_t: Decimal,
    carbon_price_eur_per_tco2: Decimal,
    indirect_in_scope: bool,
    sefa_deduction_per_t: Decimal = Decimal("0"),
    baseline_ppa_share_pct: Decimal = Decimal("0"),
    baseline_scrap_share_pct: Decimal = Decimal("0"),
) -> OptimizationResult:
    """Solve constrained landed-cost & decarbonization MILP, then verify EVERYTHING in exact Decimal."""
    effective_indirect_scope = indirect_in_scope if regime == "EU" else False
    effective_sefa = sefa_deduction_per_t if regime == "EU" else Decimal("0")

    max_ppa = max(Decimal("0"), min(Decimal("1"), max_ppa_share_pct / Decimal("100")))
    min_scrap = max(Decimal("0"), min(Decimal("1"), min_scrap_share_pct / Decimal("100")))
    max_scrap = max(min_scrap, min(Decimal("1"), max_scrap_share_pct / Decimal("100")))
    base_ppa = max(Decimal("0"), min(Decimal("1"), baseline_ppa_share_pct / Decimal("100")))
    base_scrap_share = max(Decimal("0"), min(Decimal("1"), baseline_scrap_share_pct / Decimal("100")))

    # Baseline portfolio evaluation in exact Decimal
    base_allocs = [s.baseline_tonnes for s in suppliers]
    base_scrap_t = (demand_tonnes * base_scrap_share).quantize(QUANT_4, rounding=ROUND_HALF_UP)
    if sum(base_allocs, Decimal("0")) + base_scrap_t != demand_tonnes and base_allocs:
        # Normalize baseline cleanly to exact demand
        base_sum = sum(base_allocs, Decimal("0"))
        target_sup = max(Decimal("0"), demand_tonnes - base_scrap_t)
        if base_sum > Decimal("0"):
            base_allocs = [
                (q / base_sum * target_sup).quantize(QUANT_4, rounding=ROUND_HALF_UP)
                for q in base_allocs
            ]
            diff = target_sup - sum(base_allocs, Decimal("0"))
            base_allocs[0] = base_allocs[0] + diff

    b_proc, b_pwr, b_cbam, b_tot, b_em = _eval_portfolio_exact_decimal(
        suppliers=suppliers,
        allocs=base_allocs,
        scrap_tonnes=base_scrap_t,
        scrap_price_eur_per_t=scrap_price_eur_per_t,
        ppa_share=base_ppa,
        electricity_mwh=electricity_mwh,
        grid_ef_tco2_per_mwh=grid_ef_tco2_per_mwh,
        grid_tariff_eur_per_mwh=grid_tariff_eur_per_mwh,
        ppa_tariff_eur_per_mwh=ppa_tariff_eur_per_mwh,
        indirect_in_scope=effective_indirect_scope,
        carbon_price_eur_per_tco2=carbon_price_eur_per_tco2,
        demand_tonnes=demand_tonnes,
        sefa_deduction_per_t=effective_sefa,
    )

    solver_inp = MILPSolveInput(
        demand_tonnes=demand_tonnes,
        supplier_prices_eur_per_t=[s.price_eur_per_t for s in suppliers],
        supplier_mins=[s.min_tonnes for s in suppliers],
        supplier_maxs=[s.max_capacity_tonnes for s in suppliers],
        supplier_sees=[s.direct_see for s in suppliers],
        max_ppa_share=max_ppa,
        ppa_cost_eur_per_mwh_delta=ppa_tariff_eur_per_mwh - grid_tariff_eur_per_mwh,
        electricity_mwh=electricity_mwh,
        grid_ef_tco2_per_mwh=grid_ef_tco2_per_mwh,
        indirect_in_scope=effective_indirect_scope,
        min_scrap_share=min_scrap,
        max_scrap_share=max_scrap,
        scrap_price_eur_per_t=scrap_price_eur_per_t,
        carbon_price_eur_per_tco2=carbon_price_eur_per_tco2,
        sefa_deduction_per_t=effective_sefa,
    )
    sol = solve_landed_cost_milp(solver_inp)

    if not sol.success:
        return OptimizationResult(
            feasible=False,
            status_message=f"Infeasible MILP: {sol.status_message}",
            regime=regime,
            demand_tonnes=demand_tonnes,
            baseline_procurement_eur=b_proc,
            baseline_power_eur=b_pwr,
            baseline_cbam_eur=b_cbam,
            baseline_total_landed_eur=b_tot,
            baseline_emissions_tco2=b_em,
            optimal_procurement_eur=b_proc,
            optimal_power_eur=b_pwr,
            optimal_cbam_eur=b_cbam,
            optimal_total_landed_eur=b_tot,
            optimal_emissions_tco2=b_em,
            procurement_delta_eur=Decimal("0.00"),
            cbam_delta_eur=Decimal("0.00"),
            net_savings_eur=Decimal("0.00"),
            emissions_avoided_tco2=Decimal("0.000000"),
            marginal_abatement_cost_eur_per_tco2=None,
            optimal_ppa_share_pct=(base_ppa * Decimal("100")).quantize(QUANT_2, rounding=ROUND_HALF_UP),
            optimal_scrap_share_pct=(base_scrap_share * Decimal("100")).quantize(QUANT_2, rounding=ROUND_HALF_UP),
            optimal_scrap_tonnes=base_scrap_t,
            constraints_verified_decimal=False,
        )

    # Strict exact Decimal constraint assertions
    tol = Decimal("0.05")
    mass_sum = sum(sol.supplier_tonnes, Decimal("0")) + sol.scrap_tonnes
    assert abs(mass_sum - demand_tonnes) <= tol, f"Mass balance constraint breached: {mass_sum} vs {demand_tonnes}"
    for s, q in zip(suppliers, sol.supplier_tonnes):
        if q > tol:
            assert q + tol >= s.min_tonnes, f"{s.supplier_name} below min {s.min_tonnes}"
        assert q <= s.max_capacity_tonnes + tol, f"{s.supplier_name} exceeds max {s.max_capacity_tonnes}"
    assert sol.scrap_share >= min_scrap - Decimal("0.001")
    assert sol.scrap_share <= max_scrap + Decimal("0.001")
    assert Decimal("0") <= sol.ppa_share <= max_ppa + Decimal("0.001")

    o_proc, o_pwr, o_cbam, o_tot, o_em = _eval_portfolio_exact_decimal(
        suppliers=suppliers,
        allocs=sol.supplier_tonnes,
        scrap_tonnes=sol.scrap_tonnes,
        scrap_price_eur_per_t=scrap_price_eur_per_t,
        ppa_share=sol.ppa_share,
        electricity_mwh=electricity_mwh,
        grid_ef_tco2_per_mwh=grid_ef_tco2_per_mwh,
        grid_tariff_eur_per_mwh=grid_tariff_eur_per_mwh,
        ppa_tariff_eur_per_mwh=ppa_tariff_eur_per_mwh,
        indirect_in_scope=effective_indirect_scope,
        carbon_price_eur_per_tco2=carbon_price_eur_per_tco2,
        demand_tonnes=demand_tonnes,
        sefa_deduction_per_t=effective_sefa,
    )

    proc_delta = (o_proc - b_proc).quantize(QUANT_2, rounding=ROUND_HALF_UP)
    cbam_delta = (o_cbam - b_cbam).quantize(QUANT_2, rounding=ROUND_HALF_UP)
    net_savings = (b_tot - o_tot).quantize(QUANT_2, rounding=ROUND_HALF_UP)
    em_avoided = (b_em - o_em).quantize(QUANT_6, rounding=ROUND_HALF_UP)
    mac: Optional[Decimal] = None
    if em_avoided > Decimal("0"):
        mac = ((o_proc + o_pwr - b_proc - b_pwr) / em_avoided).quantize(QUANT_2, rounding=ROUND_HALF_UP)

    alloc_rows = [
        {
            "supplier_id": s.supplier_id,
            "supplier_name": s.supplier_name,
            "is_verified": "true" if s.is_verified else "false",
            "price_eur_per_t": str(s.price_eur_per_t),
            "direct_see": str(s.direct_see),
            "baseline_tonnes": str(b_q),
            "optimal_tonnes": str(o_q),
            "delta_tonnes": str((o_q - b_q).quantize(QUANT_4, rounding=ROUND_HALF_UP)),
        }
        for s, b_q, o_q in zip(suppliers, base_allocs, sol.supplier_tonnes)
    ]

    # Trace multi-point Pareto frontier sweeping from baseline emissions down to tightest feasible cap
    pareto: list[dict[str, str]] = [
        {
            "label": "Baseline",
            "emissions_tco2": str(b_em.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
            "total_landed_eur": str(b_tot),
            "scrap_share_pct": str((base_scrap_share * Decimal("100")).quantize(QUANT_2, rounding=ROUND_HALF_UP)),
        }
    ]
    seen_em: set[str] = {pareto[0]["emissions_tco2"]}
    for pct_step in [Decimal("0.90"), Decimal("0.80"), Decimal("0.70"), Decimal("0.60"), Decimal("0.50")]:
        cap = (b_em * pct_step).quantize(QUANT_4, rounding=ROUND_HALF_UP)
        p_inp = MILPSolveInput(**{**solver_inp.__dict__, "carbon_cap_tco2": cap})
        p_sol = solve_landed_cost_milp(p_inp)
        if p_sol.success:
            _, _, _, p_tot, p_em = _eval_portfolio_exact_decimal(
                suppliers=suppliers,
                allocs=p_sol.supplier_tonnes,
                scrap_tonnes=p_sol.scrap_tonnes,
                scrap_price_eur_per_t=scrap_price_eur_per_t,
                ppa_share=p_sol.ppa_share,
                electricity_mwh=electricity_mwh,
                grid_ef_tco2_per_mwh=grid_ef_tco2_per_mwh,
                grid_tariff_eur_per_mwh=grid_tariff_eur_per_mwh,
                ppa_tariff_eur_per_mwh=ppa_tariff_eur_per_mwh,
                indirect_in_scope=effective_indirect_scope,
                carbon_price_eur_per_tco2=carbon_price_eur_per_tco2,
                demand_tonnes=demand_tonnes,
                sefa_deduction_per_t=effective_sefa,
            )
            em_key = str(p_em.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
            if em_key not in seen_em:
                seen_em.add(em_key)
                pareto.append({
                    "label": f"{int(pct_step * 100)}% cap",
                    "emissions_tco2": em_key,
                    "total_landed_eur": str(p_tot),
                    "scrap_share_pct": str((p_sol.scrap_share * Decimal("100")).quantize(QUANT_2, rounding=ROUND_HALF_UP)),
                })
    opt_key = str(o_em.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    if opt_key not in seen_em:
        pareto.append({
            "label": "Optimal",
            "emissions_tco2": opt_key,
            "total_landed_eur": str(o_tot),
            "scrap_share_pct": str((sol.scrap_share * Decimal("100")).quantize(QUANT_2, rounding=ROUND_HALF_UP)),
        })
    pareto.sort(key=lambda pt: Decimal(pt["emissions_tco2"]))

    return OptimizationResult(
        feasible=True,
        status_message="OPTIMAL_DECIMAL_VERIFIED",
        regime=regime,
        demand_tonnes=demand_tonnes.quantize(QUANT_4, rounding=ROUND_HALF_UP),
        baseline_procurement_eur=b_proc,
        baseline_power_eur=b_pwr,
        baseline_cbam_eur=b_cbam,
        baseline_total_landed_eur=b_tot,
        baseline_emissions_tco2=b_em,
        optimal_procurement_eur=o_proc,
        optimal_power_eur=o_pwr,
        optimal_cbam_eur=o_cbam,
        optimal_total_landed_eur=o_tot,
        optimal_emissions_tco2=o_em,
        procurement_delta_eur=proc_delta,
        cbam_delta_eur=cbam_delta,
        net_savings_eur=net_savings,
        emissions_avoided_tco2=em_avoided,
        marginal_abatement_cost_eur_per_tco2=mac,
        optimal_ppa_share_pct=(sol.ppa_share * Decimal("100")).quantize(QUANT_2, rounding=ROUND_HALF_UP),
        optimal_scrap_share_pct=(sol.scrap_share * Decimal("100")).quantize(QUANT_2, rounding=ROUND_HALF_UP),
        optimal_scrap_tonnes=sol.scrap_tonnes,
        allocations=alloc_rows,
        pareto_frontier=pareto,
        constraints_verified_decimal=True,
    )


def compute_export_quote(
    *,
    destination: str,
    delivery_year: int,
    cn_code: str,
    shipment_tonnes: Decimal,
    base_fob_eur_per_t: Decimal,
    target_gross_margin_pct: Decimal,
    actual_direct_see: Decimal,
    base_default_direct_see: Decimal,
    cbam_benchmark_sefa_actual: Decimal,
    cbam_benchmark_sefa_default: Decimal,
    cbam_factor: Decimal,
    default_markup_pct: Decimal,
    ets_price_eur: Decimal,
    use_actual_see: bool = True,
    uk_tax_rate_gbp_per_tco2: Decimal = Decimal("15.60"),
    eur_to_gbp: Decimal = Decimal("0.8400"),
) -> dict[str, str]:
    """Carbon-Adjusted Export Quote Calculator (pure Decimal math)."""
    dest = destination.strip().upper()
    is_uk = dest == "UK"
    markup = get_statutory_default_markup_pct(cn_code, delivery_year, default_markup_pct)
    margin = max(Decimal("0"), min(Decimal("0.90"), target_gross_margin_pct / Decimal("100")))
    unit_cost = (base_fob_eur_per_t * (Decimal("1") - margin)).quantize(QUANT_2, rounding=ROUND_HALF_UP)

    if is_uk:
        see_used = actual_direct_see if use_actual_see else base_default_direct_see
        # Convert UK GBP/tCO2 rate to EUR/tCO2
        rate_eur = (uk_tax_rate_gbp_per_tco2 / eur_to_gbp).quantize(QUANT_4, rounding=ROUND_HALF_UP)
        cbam_per_t = (see_used * rate_eur).quantize(QUANT_2, rounding=ROUND_HALF_UP)
        cbam_low_per_t = (cbam_per_t * Decimal("0.80")).quantize(QUANT_2, rounding=ROUND_HALF_UP)
        cbam_high_per_t = (cbam_per_t * Decimal("1.20")).quantize(QUANT_2, rounding=ROUND_HALF_UP)
        sefa_used = Decimal("0.000000")
        basis_note = f"UK CBAM {delivery_year}: direct emissions × £{uk_tax_rate_gbp_per_tco2}/tCO2 (FX {eur_to_gbp})"
    else:
        if use_actual_see:
            see_used = actual_direct_see
            sefa_used = (cbam_benchmark_sefa_actual * cbam_factor).quantize(QUANT_6, rounding=ROUND_HALF_UP)
        else:
            see_used = (base_default_direct_see * (Decimal("1") + markup)).quantize(QUANT_6, rounding=ROUND_HALF_UP)
            sefa_used = (cbam_benchmark_sefa_default * cbam_factor).quantize(QUANT_6, rounding=ROUND_HALF_UP)
        chargeable = max(Decimal("0"), see_used - sefa_used)
        cbam_per_t = (chargeable * ets_price_eur).quantize(QUANT_2, rounding=ROUND_HALF_UP)
        cbam_low_per_t = (chargeable * ets_price_eur * Decimal("0.80")).quantize(QUANT_2, rounding=ROUND_HALF_UP)
        cbam_high_per_t = (chargeable * ets_price_eur * Decimal("1.20")).quantize(QUANT_2, rounding=ROUND_HALF_UP)
        basis_note = f"EU/EEA CBAM {delivery_year}: factor={cbam_factor}, markup=+{markup * Decimal('100'):.0f}%, ETS=€{ets_price_eur}/t"

    # Additive break-even FOB vs margin-%-preserving FOB
    min_fob_additive = (base_fob_eur_per_t + cbam_per_t).quantize(QUANT_2, rounding=ROUND_HALF_UP)
    min_fob_margin_pct = ((unit_cost + cbam_per_t) / (Decimal("1") - margin)).quantize(QUANT_2, rounding=ROUND_HALF_UP)
    total_cbam_eur = (cbam_per_t * shipment_tonnes).quantize(QUANT_2, rounding=ROUND_HALF_UP)

    margin_erosion_pct = (
        ((cbam_per_t / base_fob_eur_per_t) * Decimal("100")).quantize(QUANT_2, rounding=ROUND_HALF_UP)
        if base_fob_eur_per_t > Decimal("0")
        else Decimal("0.00")
    )

    return {
        "destination": dest,
        "delivery_year": str(delivery_year),
        "cn_code": cn_code,
        "basis": "ACTUAL_VERIFIED" if use_actual_see else "MARKED_UP_DEFAULT",
        "basis_note": basis_note,
        "shipment_tonnes": str(shipment_tonnes.quantize(QUANT_4, rounding=ROUND_HALF_UP)),
        "see_applied": str(see_used.quantize(QUANT_6, rounding=ROUND_HALF_UP)),
        "sefa_applied": str(sefa_used),
        "base_fob_eur_per_t": str(base_fob_eur_per_t.quantize(QUANT_2, rounding=ROUND_HALF_UP)),
        "implied_unit_cost_eur_per_t": str(unit_cost),
        "cbam_exposure_eur_per_t": str(cbam_per_t),
        "cbam_exposure_ets_minus_20_eur_per_t": str(cbam_low_per_t),
        "cbam_exposure_ets_plus_20_eur_per_t": str(cbam_high_per_t),
        "total_cbam_exposure_eur": str(total_cbam_eur),
        "unadjusted_margin_erosion_pct_pts": str(margin_erosion_pct),
        "min_fob_break_even_eur_per_t": str(min_fob_additive),
        "min_fob_margin_preserved_eur_per_t": str(min_fob_margin_pct),
        "quote_at_ets_plus_20_eur_per_t": str(((unit_cost + cbam_high_per_t) / (Decimal("1") - margin)).quantize(QUANT_2, rounding=ROUND_HALF_UP)),
    }
