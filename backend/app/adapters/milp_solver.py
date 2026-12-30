from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp

QUANT_4 = Decimal("0.0001")


@dataclass
class MILPSolveInput:
    demand_tonnes: Decimal
    supplier_prices_eur_per_t: list[Decimal]
    supplier_mins: list[Decimal]
    supplier_maxs: list[Decimal]
    supplier_sees: list[Decimal]
    max_ppa_share: Decimal
    ppa_cost_eur_per_mwh_delta: Decimal
    electricity_mwh: Decimal
    grid_ef_tco2_per_mwh: Decimal
    indirect_in_scope: bool
    min_scrap_share: Decimal
    max_scrap_share: Decimal
    scrap_price_eur_per_t: Decimal
    carbon_price_eur_per_tco2: Decimal
    sefa_deduction_per_t: Decimal
    carbon_cap_tco2: Optional[Decimal] = None


@dataclass
class MILPSolveOutput:
    success: bool
    status_message: str
    supplier_tonnes: list[Decimal]
    ppa_share: Decimal
    scrap_share: Decimal
    scrap_tonnes: Decimal


def solve_landed_cost_milp(inp: MILPSolveInput) -> MILPSolveOutput:
    """Isolated SciPy MILP numerical solver wrapper.

    Accepts pure Decimal inputs and converts outputs back to Decimal immediately;
    backend/app/engines/optimizer.py re-computes and asserts every cost, emission,
    and constraint in exact decimal.Decimal.
    """
    demand_f = float(inp.demand_tonnes)
    prices_f = [float(x) for x in inp.supplier_prices_eur_per_t]
    mins_f = [float(x) for x in inp.supplier_mins]
    maxs_f = [float(x) for x in inp.supplier_maxs]
    sees_f = [float(x) for x in inp.supplier_sees]
    max_ppa_f = float(inp.max_ppa_share)
    ppa_delta_f = float(inp.ppa_cost_eur_per_mwh_delta)
    elec_f = float(inp.electricity_mwh)
    grid_ef_f = float(inp.grid_ef_tco2_per_mwh)
    min_scrap_f = float(inp.min_scrap_share)
    max_scrap_f = float(inp.max_scrap_share)
    scrap_price_f = float(inp.scrap_price_eur_per_t)
    carbon_price_f = float(inp.carbon_price_eur_per_tco2)
    cap_f = float(inp.carbon_cap_tco2) if inp.carbon_cap_tco2 is not None else None

    n = len(prices_f)
    # Decision vector:
    # [x_0..x_{n-1}, scrap_tonnes, ppa_share, y_0..y_{n-1}]
    # y_i in {0, 1} activates supplier i so min_tonnes applies only when selected (genuine MILP!)
    num_vars = 2 * n + 2
    idx_scrap = n
    idx_ppa = n + 1
    idx_y = n + 2

    c = np.zeros(num_vars, dtype=np.float64)
    for i in range(n):
        c[i] = prices_f[i] + sees_f[i] * carbon_price_f
    # Post-consumer scrap carries ZERO upstream embedded emissions
    c[idx_scrap] = scrap_price_f
    # Captive solar PPA delta + indirect carbon benefit only when Annex I (indirect_in_scope)
    indirect_carbon_benefit = (
        elec_f * grid_ef_f * carbon_price_f
        if inp.indirect_in_scope
        else 0.0
    )
    c[idx_ppa] = ppa_delta_f * elec_f - indirect_carbon_benefit

    integrality = np.zeros(num_vars, dtype=np.int8)
    lb = np.zeros(num_vars, dtype=np.float64)
    ub = np.zeros(num_vars, dtype=np.float64)

    for i in range(n):
        lb[i] = 0.0
        ub[i] = maxs_f[i]
        lb[idx_y + i] = 0.0
        ub[idx_y + i] = 1.0
        integrality[idx_y + i] = 1

    lb[idx_scrap] = min_scrap_f * demand_f
    ub[idx_scrap] = max_scrap_f * demand_f
    lb[idx_ppa] = 0.0
    ub[idx_ppa] = max_ppa_f

    rows = []
    clb = []
    cub = []

    # 1. Exact metallic demand closure: sum(x_i) + scrap_tonnes == demand_tonnes
    r_dem = np.zeros(num_vars, dtype=np.float64)
    r_dem[:n] = 1.0
    r_dem[idx_scrap] = 1.0
    rows.append(r_dem)
    clb.append(demand_f)
    cub.append(demand_f)

    # 2. Semi-continuous min/max supplier capacity constraints linked to binary y_i
    for i in range(n):
        r_min = np.zeros(num_vars, dtype=np.float64)
        r_min[i] = 1.0
        r_min[idx_y + i] = -mins_f[i]
        rows.append(r_min)
        clb.append(0.0)
        cub.append(np.inf)

        r_max = np.zeros(num_vars, dtype=np.float64)
        r_max[i] = 1.0
        r_max[idx_y + i] = -maxs_f[i]
        rows.append(r_max)
        clb.append(-np.inf)
        cub.append(0.0)

    # 3. Optional Pareto carbon cap (for tracing lowest-cost vs lowest-carbon frontier)
    if cap_f is not None:
        r_cap = np.zeros(num_vars, dtype=np.float64)
        for i in range(n):
            r_cap[i] = sees_f[i]
        if inp.indirect_in_scope:
            r_cap[idx_ppa] = -elec_f * grid_ef_f
        rhs_cap = cap_f - (elec_f * grid_ef_f if inp.indirect_in_scope else 0.0)
        rows.append(r_cap)
        clb.append(-np.inf)
        cub.append(rhs_cap)

    constraints = LinearConstraint(np.vstack(rows), np.array(clb), np.array(cub))
    res = milp(c=c, integrality=integrality, bounds=Bounds(lb, ub), constraints=constraints)

    if not res.success or res.x is None:
        return MILPSolveOutput(
            success=False,
            status_message=str(res.message),
            supplier_tonnes=[Decimal("0.0000")] * n,
            ppa_share=Decimal("0.0000"),
            scrap_share=Decimal("0.0000"),
            scrap_tonnes=Decimal("0.0000"),
        )

    x_vals = [Decimal(str(round(float(res.x[i]), 4))).quantize(QUANT_4, rounding=ROUND_HALF_UP) for i in range(n)]
    scrap_t = Decimal(str(round(float(res.x[idx_scrap]), 4))).quantize(QUANT_4, rounding=ROUND_HALF_UP)
    ppa_s = Decimal(str(round(float(res.x[idx_ppa]), 4))).quantize(QUANT_4, rounding=ROUND_HALF_UP)
    demand_dec = inp.demand_tonnes.quantize(QUANT_4, rounding=ROUND_HALF_UP)
    scrap_s = (scrap_t / demand_dec).quantize(QUANT_4, rounding=ROUND_HALF_UP) if demand_dec > 0 else Decimal("0.0000")

    # Adjust tiny rounding residual (<=0.01t) onto largest positive supplier/scrap var
    residual = demand_dec - (sum(x_vals, Decimal("0")) + scrap_t)
    if abs(residual) > Decimal("0") and abs(residual) <= Decimal("0.05"):
        max_i = max(range(n), key=lambda k: x_vals[k]) if n else -1
        if max_i >= 0 and x_vals[max_i] + residual >= Decimal("0"):
            x_vals[max_i] = (x_vals[max_i] + residual).quantize(QUANT_4, rounding=ROUND_HALF_UP)
        else:
            scrap_t = (scrap_t + residual).quantize(QUANT_4, rounding=ROUND_HALF_UP)

    return MILPSolveOutput(
        success=True,
        status_message="OPTIMAL",
        supplier_tonnes=x_vals,
        ppa_share=ppa_s,
        scrap_share=scrap_s,
        scrap_tonnes=scrap_t,
    )
