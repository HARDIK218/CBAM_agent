from __future__ import annotations

import io
import zipfile
from decimal import Decimal

from fastapi.testclient import TestClient

from backend.app.db.schemas import NormalizedActivityRecord
from backend.app.engines.cbam_physics import EvaluatedPrecursorResult
from backend.app.engines.materiality import compute_materiality_risk
from backend.app.engines.monitoring_plan import build_default_22_elements, summarize_monitoring_plan
from backend.app.exporters.monitoring_plan_exporter import (
    export_monitoring_plan_csv,
    export_monitoring_plan_pdf,
)
from backend.app.main import app


def test_materiality_5pct_rss_vs_linear_and_evidence_tiers():
    acts = [
        NormalizedActivityRecord(
            input_category="FUEL",
            material_code="INDIAN_STEAM_COAL",
            raw_header="Coal Cert",
            raw_value="100",
            raw_unit="t",
            normalized_quantity=Decimal("100"),
            normalized_unit="t",
            emission_factor=Decimal("0.0961"),
            computed_tco2=Decimal("180.000000"),
            evidence_sha256="h1",
            ncv_cert_sha256="lab1",
        ),
        NormalizedActivityRecord(
            input_category="FUEL",
            material_code="INDIAN_STEAM_COAL",
            raw_header="Coal Uncert",
            raw_value="100",
            raw_unit="t",
            normalized_quantity=Decimal("100"),
            normalized_unit="t",
            emission_factor=Decimal("0.0961"),
            computed_tco2=Decimal("180.000000"),
            evidence_sha256="h2",
            ncv_cert_sha256=None,
        ),
        NormalizedActivityRecord(
            input_category="ELECTRICITY",
            material_code="GRID_ELECTRICITY",
            raw_header="Grid MSEDCL",
            raw_value="500",
            raw_unit="MWh",
            normalized_quantity=Decimal("500"),
            normalized_unit="MWh",
            emission_factor=Decimal("0.7160"),
            computed_tco2=Decimal("358.000000"),
            evidence_sha256="h3",
        ),
    ]
    precs = [
        EvaluatedPrecursorResult(
            precursor_cn_code="72031000",
            supplier_name="Raipur Sponge",
            stock_type="CURRENT_PERIOD",
            quantity_tonnes=Decimal("450"),
            applied_direct_see=Decimal("4.620000"),
            applied_indirect_see=Decimal("0"),
            applied_see=Decimal("4.620000"),
            used_default_fallback=True,
            default_reason="MISSING_ACTUALS_MARKED_UP_DEFAULT",
            base_default_in_scope_see=Decimal("4.200000"),
            marked_up_default_in_scope_see=Decimal("4.620000"),
            emissions_direct_tco2=Decimal("2079.000000"),
            emissions_indirect_tco2=Decimal("0"),
            fallback_penalty_eur=Decimal("14175.00"),
        )
    ]
    mat = compute_materiality_risk(
        cn_code="72081000",
        reporting_year=2026,
        net_output_tonnes=Decimal("1000"),
        indirect_in_scope=False,
        actual_in_scope_see=Decimal("2.500000"),
        sefa_deduction=Decimal("1.189500"),
        activities=acts,
        precursors=precs,
        has_open_warnings=True,
    )
    assert mat.see_materiality_ceiling == Decimal("0.125000")  # 5% of 2.50
    assert mat.sefa_materiality_ceiling == Decimal("0.059475")  # 5% of 1.1895
    # Worst-case linear sum must strictly exceed RSS
    assert mat.linear_worst_case_delta_see >= mat.rss_combined_delta_see
    # Annex II electricity must have zero direct SEE delta
    grid_item = next(i for i in mat.items if i.material_code == "GRID_ELECTRICITY")
    assert grid_item.delta_see_tco2_per_t == Decimal("0.000000")
    # Unverified Tier-2 precursor ranked #1
    assert mat.items[0].stream_type == "PRECURSOR"
    assert mat.items[0].delta_see_tco2_per_t == Decimal("0.189000")  # 0.45 * (4.62 - 4.20)
    assert mat.predicted_verifier_opinion == "UNSATISFACTORY_MATERIAL_RISK"
    assert len(mat.top_corrective_actions) == 2


def test_monitoring_plan_22_elements_and_pdf_export():
    elements = build_default_22_elements(
        run_code="RUN-TEST-01",
        reporting_period="2026-Q4",
        reporting_year=2026,
        cn_code="72081000",
        product_name="HRC Steel",
        sector="IRON_STEEL",
        production_route="DRI-EAF",
        system_boundary_ref="Section 5d",
        indirect_in_scope=False,
        cbam_benchmark_sefa_actual=Decimal("1.2200"),
        cbam_benchmark_sefa_default=Decimal("1.1800"),
        cbam_factor=Decimal("0.975"),
        installation={
            "operator_legal_name": "Test Exports",
            "name": "Pune Plant",
            "address": "MIDC Chakan",
            "un_locode": "INPNQ",
            "latitude": "18.76",
            "longitude": "73.86",
            "contact_name": "Rajesh",
        },
        activities=[
            {"input_category": "FUEL", "material_code": "INDIAN_STEAM_COAL", "evidence_sha256": "a" * 64, "ncv_cert_sha256": None},
            {"input_category": "ELECTRICITY", "material_code": "GRID_ELECTRICITY", "evidence_sha256": "b" * 64, "is_ppa_qualified": False},
        ],
        precursors=[{"used_default_fallback": True, "evidence_sha256": None}],
        evidence_docs=[{"doc_type": "UTILITY_BILL", "sha256_hash": "b" * 64, "metadata_json": {"meter_id": "M-123"}}],
    )
    assert len(elements) == 22
    assert [e["element_no"] for e in elements] == list(range(1, 23))
    summary = summarize_monitoring_plan(elements)
    assert summary["total_elements"] == 22
    assert summary["needs_input_count"] >= 2
    assert summary["overdue_meters_count"] >= 1  # Steel meter calibration due 2026-11-15

    payload = {"run_code": "RUN-TEST-01", "cn_code": "72081000", "version": "v1.0", "summary": summary, "elements": elements}
    pdf = export_monitoring_plan_pdf(payload)
    assert pdf.startswith(b"%PDF")
    csv_bytes = export_monitoring_plan_csv(payload)
    assert b"Annex II A.5(22)" in csv_bytes


def test_phase2_endpoints_and_nda_zip_includes_monitoring_plan():
    with TestClient(app) as client:
        ov = client.get("/api/overview").json()
        steel_run = next(r for r in ov["runs"] if r["run_code"] == "RUN-2026Q4-STEEL-7208")
        rid = steel_run["id"]

        mat = client.get(f"/api/runs/{rid}/materiality")
        assert mat.status_code == 200
        mb = mat.json()
        assert Decimal(mb["see_materiality_ceiling"]) > Decimal("0")
        assert len(mb["items"]) >= 5

        mp = client.get(f"/api/runs/{rid}/monitoring-plan")
        assert mp.status_code == 200
        mpb = mp.json()
        assert len(mpb["elements"]) == 22

        # Patch element #5 and verify version bump
        v_before = mpb["version"]
        patched = client.patch(
            f"/api/runs/{rid}/monitoring-plan/elements/5",
            json={"narrative": "Confirmed no non-CBAM co-products.", "owner": "Ananya", "draft_with_llm": True},
        )
        assert patched.status_code == 200
        assert patched.json()["version"] != v_before

        # Export PDF, JSON, CSV
        pdf_res = client.get(f"/api/runs/{rid}/monitoring-plan/export/pdf")
        assert pdf_res.status_code == 200 and pdf_res.content.startswith(b"%PDF")
        json_res = client.get(f"/api/runs/{rid}/monitoring-plan/export/json")
        assert json_res.status_code == 200
        csv_res = client.get(f"/api/runs/{rid}/monitoring-plan/export/csv")
        assert csv_res.status_code == 200

        # Confirm Verifier NDA ZIP contains Monitoring_Plan_*.pdf & .json
        det = client.get(f"/api/runs/{rid}").json()
        sh_id = det["shipments"][0]["id"]
        zp = client.get(f"/api/shipments/{sh_id}/download/zip")
        assert zp.status_code == 200
        with zipfile.ZipFile(io.BytesIO(zp.content)) as zf:
            names = zf.namelist()
            assert any(n.startswith("Monitoring_Plan_") and n.endswith(".pdf") for n in names)
            assert any(n.startswith("Monitoring_Plan_") and n.endswith(".json") for n in names)
