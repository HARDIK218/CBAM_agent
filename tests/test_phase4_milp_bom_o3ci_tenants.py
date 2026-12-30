from __future__ import annotations

import json
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from backend.app.engines.bom_dag import (
    BOMCycleError,
    BOMEdge,
    BOMNode,
    default_fastener_bom_preset,
    rollup_bom_dag,
)
from backend.app.engines.optimizer import (
    CandidateSupplier,
    compute_export_quote,
    optimize_landed_cost,
)
from backend.app.exporters.o3ci_exporter import build_o3ci_operator_submission
from backend.app.main import app


def test_milp_optimizer_decimal_verified_and_pareto():
    cands = [
        CandidateSupplier("SUP-A", "High-Carbon Cheap", Decimal("390.00"), Decimal("0"), Decimal("900"), Decimal("4.62"), False, Decimal("500")),
        CandidateSupplier("SUP-B", "Mid-Carbon Verified", Decimal("430.00"), Decimal("100"), Decimal("900"), Decimal("1.92"), True, Decimal("500")),
        CandidateSupplier("SUP-C", "Green HBI Option", Decimal("465.00"), Decimal("0"), Decimal("800"), Decimal("1.40"), True, Decimal("0")),
    ]
    res = optimize_landed_cost(
        regime="EU",
        demand_tonnes=Decimal("1000"),
        suppliers=cands,
        electricity_mwh=Decimal("500"),
        grid_ef_tco2_per_mwh=Decimal("0.716000"),
        grid_tariff_eur_per_mwh=Decimal("95.00"),
        ppa_tariff_eur_per_mwh=Decimal("60.00"),
        max_ppa_share_pct=Decimal("60"),
        min_scrap_share_pct=Decimal("10"),
        max_scrap_share_pct=Decimal("35"),
        scrap_price_eur_per_t=Decimal("320.00"),
        carbon_price_eur_per_tco2=Decimal("75.00"),
        indirect_in_scope=False,
        sefa_deduction_per_t=Decimal("1.189500"),
        baseline_scrap_share_pct=Decimal("10"),
    )
    assert res.feasible is True
    assert res.constraints_verified_decimal is True
    assert res.optimal_total_landed_eur <= res.baseline_total_landed_eur
    assert res.optimal_scrap_share_pct == Decimal("35.00")  # cheapest + 0 upstream emissions
    assert res.optimal_ppa_share_pct == Decimal("60.00")    # cheaper tariff (€60 vs €95)
    assert len(res.pareto_frontier) >= 1


def test_export_quote_margin_preservation_and_ets_sensitivity():
    q = compute_export_quote(
        destination="DE",
        delivery_year=2027,
        cn_code="72081000",
        shipment_tonnes=Decimal("250"),
        base_fob_eur_per_t=Decimal("680.00"),
        target_gross_margin_pct=Decimal("15.0"),
        actual_direct_see=Decimal("2.500000"),
        base_default_direct_see=Decimal("4.280000"),
        cbam_benchmark_sefa_actual=Decimal("1.220000"),
        cbam_benchmark_sefa_default=Decimal("1.180000"),
        cbam_factor=Decimal("0.950"),
        default_markup_pct=Decimal("0.20"),
        ets_price_eur=Decimal("80.00"),
        use_actual_see=True,
    )
    # Chargeable actual SEE = 2.50 - (1.22 * 0.95) = 1.341000 -> * 80 = €107.28/t
    assert q["cbam_exposure_eur_per_t"] == "107.28"
    assert Decimal(q["cbam_exposure_ets_plus_20_eur_per_t"]) > Decimal(q["cbam_exposure_eur_per_t"])
    assert Decimal(q["min_fob_margin_preserved_eur_per_t"]) > Decimal(q["min_fob_break_even_eur_per_t"])


def test_bom_dag_rollup_scrap_distinction_and_cycle_detection():
    nodes, edges, root_id = default_fastener_bom_preset()
    res = rollup_bom_dag(nodes, edges, root_id)
    assert res.topological_order[-1] == "FASTENER"
    # Post-consumer scrap must contribute ZERO upstream tCO2e/t
    assert res.post_consumer_scrap_tco2_per_t == Decimal("0.000000")
    assert res.pre_consumer_scrap_tco2_per_t > Decimal("0")
    # HRC = 0.28 + 0.55*2.45 + 0.20*1.85 + 0.30*0 = 1.9975 -> FASTENER = 0.145 + 1.08*1.9975 = 2.3023
    assert res.root_total_see_tco2_per_t == Decimal("2.302300")

    # Cycle detection MUST raise BOMCycleError containing ERR_BOM_CYCLE
    cyc_nodes = [
        BOMNode("A", "Part A", "72081000", "SUB_ASSEMBLY", "NONE", Decimal("0.2")),
        BOMNode("B", "Part B", "73181500", "FINISHED_GOOD", "NONE", Decimal("0.1")),
    ]
    cyc_edges = [
        BOMEdge("A", "B", Decimal("1.0")),
        BOMEdge("B", "A", Decimal("1.0")),
    ]
    with pytest.raises(BOMCycleError, match="ERR_BOM_CYCLE"):
        rollup_bom_dag(cyc_nodes, cyc_edges, "B")


def test_o3ci_exporter_blocks_buyer_pii():
    raw_bytes, _ = build_o3ci_operator_submission(
        run_code="RUN-TEST",
        reporting_period="2026-Q4",
        reporting_year=2026,
        installation={"operator_legal_name": "Acme Exports", "un_locode": "INPNQ"},
        cn_code="72081000",
        product_name="HRC Coil",
        production_route="DRI-EAF",
        system_boundary_ref="Section 5d",
        indirect_in_scope=False,
        monitoring_plan_version="v1.0",
        actual_direct_see="2.500000",
        actual_indirect_see="0.400000",
        cbam_benchmark_sefa_actual="1.220000",
        cbam_benchmark_sefa_default="1.180000",
        signoff_sha256="a" * 64,
        evidence_hashes=["b" * 64],
        forbidden_buyer_tokens=["RheinMetallbau GmbH", "DE123456789012"],
    )
    parsed = json.loads(raw_bytes.decode("utf-8"))
    assert parsed["buyer_identities_included"] is False
    assert "RheinMetallbau" not in raw_bytes.decode("utf-8")

    with pytest.raises(ValueError, match="buyer-isolation breach"):
        build_o3ci_operator_submission(
            run_code="RUN-TEST",
            reporting_period="2026-Q4",
            reporting_year=2026,
            installation={"operator_legal_name": "RheinMetallbau GmbH"},
            cn_code="72081000",
            product_name="HRC",
            production_route="DRI-EAF",
            system_boundary_ref="Section 5d",
            indirect_in_scope=False,
            monitoring_plan_version="v1.0",
            actual_direct_see="2.50",
            actual_indirect_see="0.40",
            cbam_benchmark_sefa_actual="1.22",
            cbam_benchmark_sefa_default="1.18",
            signoff_sha256=None,
            evidence_hashes=[],
            forbidden_buyer_tokens=["RheinMetallbau GmbH"],
        )


def test_phase4_endpoints_and_multi_tenant_isolation():
    with TestClient(app) as client:
        orgs = client.get("/api/organizations").json()
        assert len(orgs) >= 2
        apex = next(o for o in orgs if o["org_code"] == "ORG-APEX-PUNE")
        rajkot = next(o for o in orgs if o["org_code"] == "ORG-SAURASHTRA-02")

        # Apex sees its runs; Rajkot sees zero Pune runs
        ov_apex = client.get(f"/api/overview?organization_id={apex['id']}").json()
        assert ov_apex["runs_count"] >= 2
        ov_rajkot = client.get("/api/overview", headers={"X-Organization-Id": rajkot["id"]}).json()
        assert ov_rajkot["runs_count"] == 0

        steel_run = next(r for r in ov_apex["runs"] if r["run_code"] == "RUN-2026Q4-STEEL-7208")
        rid = steel_run["id"]

        # Cross-tenant access blocked (404)
        cross = client.get(f"/api/runs/{rid}", headers={"X-Organization-Id": rajkot["id"]})
        assert cross.status_code == 404

        # MILP optimize endpoint
        opt = client.post(f"/api/runs/{rid}/optimize", json={"regime": "EU", "max_ppa_share_pct": 50})
        assert opt.status_code == 200
        assert opt.json()["constraints_verified_decimal"] is True

        # Quote pricing endpoint
        qt = client.post(f"/api/runs/{rid}/quote-pricing", json={"destination": "NO", "delivery_year": 2027, "base_fob_eur_per_t": 700})
        assert qt.status_code == 200
        assert Decimal(qt.json()["min_fob_margin_preserved_eur_per_t"]) > Decimal("700")

        # BOM rollup preset + cycle rejection
        bom_ok = client.post(f"/api/runs/{rid}/bom-rollup", json={"use_preset": True})
        assert bom_ok.status_code == 200
        assert bom_ok.json()["root_total_see_tco2_per_t"] == "2.302300"

        bom_cyc = client.post(
            f"/api/runs/{rid}/bom-rollup",
            json={
                "use_preset": False,
                "root_node_id": "B",
                "nodes": [
                    {"node_id": "A", "name": "A", "cn_code": "72081000", "node_type": "SUB_ASSEMBLY"},
                    {"node_id": "B", "name": "B", "cn_code": "73181500", "node_type": "FINISHED_GOOD"},
                ],
                "edges": [
                    {"parent_id": "A", "child_id": "B", "mass_ratio_per_parent_t": 1},
                    {"parent_id": "B", "child_id": "A", "mass_ratio_per_parent_t": 1},
                ],
            },
        )
        assert bom_cyc.status_code == 422
        assert "ERR_BOM_CYCLE" in bom_cyc.json()["detail"]

        # O3CI operator submission download (zero buyer PII)
        o3ci = client.get(f"/api/runs/{rid}/export/o3ci")
        assert o3ci.status_code == 200
        assert o3ci.headers["X-CBAM-Classification"] == "O3CI_OPERATOR_PORTAL_NO_BUYER_PII"
        text = o3ci.content.decode("utf-8")
        assert "RheinMetallbau" not in text
        assert "DE123456789012" not in text
