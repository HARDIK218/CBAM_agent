from __future__ import annotations

import hashlib
import io
import json
import re
import zipfile
from decimal import Decimal

import openpyxl
from fastapi.testclient import TestClient
from pypdf import PdfReader

from backend.app.adapters.ec_excel_exporter import (
    REQUIRED_TABS,
    BuyerIsolatedExportData,
)
from backend.app.adapters.packet_packager import (
    EvidenceBundleItem,
    build_verifier_evidence_zip,
)
from backend.app.db.models import AnomalyFlag, ComplianceRun
from backend.app.db.session import SyncSessionLocal
from backend.app.main import app


def _sample_buyer_a() -> BuyerIsolatedExportData:
    return BuyerIsolatedExportData(
        installation_name="BharatForge Chakan Works",
        operator_legal_name="BharatForge Exports Pvt. Ltd.",
        un_locode="INPNQ",
        city="Pune",
        state="Maharashtra",
        country_code="IN",
        reporting_period="2026-Q4",
        reporting_year=2026,
        cn_code="72081000",
        product_name="Hot-Rolled Flat Steel Coils (HRC)",
        production_route="DRI-EAF",
        system_boundary_ref="Annex II / Section 5d",
        indirect_in_scope=False,
        buyer_name="RheinMetallbau GmbH",
        buyer_eori="DE123456789012",
        buyer_country="DE",
        buyer_shipping_bill_nos=["SB-JNPT-2026-88410"],
        buyer_quantity_tonnes=Decimal("650.00"),
        buyer_de_minimis_exempt=False,
        allocation_ratio=Decimal("0.65"),
        activities=[
            {
                "input_category": "FUEL",
                "material_code": "INDIAN_STEAM_COAL",
                "normalized_quantity": "40.00",
                "normalized_unit": "t",
                "ncv_gj_per_tonne": "19.20",
                "emission_factor": "0.0961",
                "oxidation_factor": "0.98",
                "is_ppa_qualified": False,
                "evidence_sha256": "a" * 64,
            }
        ],
        precursors=[
            {
                "precursor_cn_code": "72011000",
                "precursor_name": "Pig Iron",
                "supplier_name": "Kalinga Pig Iron Ltd.",
                "supplier_un_locode": "INBBI",
                "stock_type": "CURRENT_PERIOD",
                "quantity_tonnes": "350.00",
                "applied_see": "1.9200",
                "used_default_fallback": False,
                "evidence_sha256": "b" * 64,
            }
        ],
        actual_direct_see=Decimal("2.905109"),
        actual_indirect_see=Decimal("0.443920"),
        actual_total_see=Decimal("3.349029"),
        sefa_deduction=Decimal("1.189500"),
        cbam_factor=Decimal("0.975"),
        cbam_benchmark_sefa=Decimal("1.2200"),
        default_markup_pct=Decimal("0.10"),
        marked_up_default_see=Decimal("4.708000"),
        chargeable_actual_see=Decimal("1.715609"),
        chargeable_default_see=Decimal("3.518500"),
        ets_price_eur=Decimal("75.00"),
        buyer_actual_liability_eur=Decimal("83635.94"),
        buyer_default_liability_eur=Decimal("171526.88"),
        buyer_savings_eur=Decimal("87890.94"),
    )


def test_ec_excel_live_formulas_present():
    _, excel_bytes, _ = build_verifier_evidence_zip(_sample_buyer_a(), [])
    wb = openpyxl.load_workbook(io.BytesIO(excel_bytes), data_only=False)
    assert wb.sheetnames == REQUIRED_TABS

    ws_c = wb["C_Emissions&Energy"]
    assert str(ws_c["F5"].value).startswith("=")
    assert str(ws_c["I5"].value).startswith("=")
    assert str(ws_c["I6"].value).startswith("=SUM(")

    ws_d = wb["D_Processes"]
    assert str(ws_d["H4"].value).startswith("=F4*G4")

    ws_i = wb["I_Processes&Products"]
    assert str(ws_i["B7"].value).startswith("='C_Emissions&Energy'!")
    assert str(ws_i["B9"].value).startswith("='D_Processes'!")
    assert str(ws_i["B10"].value) == "=(B7+B9)/B6"
    assert str(ws_i["B16"].value) == "=MAX(0,B12-B15)"

    ws_s = wb["Summary_Communication"]
    assert str(ws_s["B14"].value) == "='I_Processes&Products'!B10"
    assert str(ws_s["B19"].value) == "=ROUND(B12*B16*B18,2)"
    assert str(ws_s["B21"].value) == "=ROUND(B20-B19,2)"


def test_strict_buyer_safe_isolation_in_excel_and_pdf():
    raw_cert = b"SGS-ISO-17025-NCV-CERTIFICATE-CONTENT"
    ev = EvidenceBundleItem(
        filename="sgs_cert.txt",
        doc_type="NCV_LAB_CERT",
        sha256_hash=hashlib.sha256(raw_cert).hexdigest(),
        content=raw_cert,
        linked_entities=["INDIAN_STEAM_COAL"],
    )
    _, excel_bytes, pdf_bytes = build_verifier_evidence_zip(_sample_buyer_a(), [ev])

    wb = openpyxl.load_workbook(io.BytesIO(excel_bytes), data_only=False)
    joined_xl = " ".join(
        str(val) for name in wb.sheetnames for row in wb[name].iter_rows(values_only=True) for val in row if val is not None
    )
    pdf_text = "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(pdf_bytes)).pages)

    forbidden_strings = ["Rotterdam", "NL987654321098", "Nordic Extrusion", "SE556677889900", "Alpine", "AT1122334455", "1,000"]
    for token in forbidden_strings:
        assert token not in joined_xl, f"Excel leaked {token}"
        assert token not in pdf_text, f"PDF leaked {token}"
    assert not re.search(r"(?<!\d)1000(?:\.0+)?(?!\d)", joined_xl)
    assert not re.search(r"(?<!\d)1000(?:\.0+)?(?!\d)", pdf_text)


def test_verifier_nda_zip_excludes_combined_shipping_bills_and_verifies_sha256():
    raw_cert = b"SGS-CERT-BYTES"
    raw_sb = b"Rotterdam,NL987654321098,350"
    ev_cert = EvidenceBundleItem("sgs_cert.pdf", "NCV_LAB_CERT", hashlib.sha256(raw_cert).hexdigest(), raw_cert, ["COAL"])
    ev_sb = EvidenceBundleItem("export_shipping_bills_q4_2026.csv", "SHIPPING_BILLS", hashlib.sha256(raw_sb).hexdigest(), raw_sb, ["ALL"])

    zip_bytes, _, _ = build_verifier_evidence_zip(_sample_buyer_a(), [ev_cert, ev_sb])
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        names = zf.namelist()
        assert not any("shipping_bills" in n for n in names)
        assert "evidence/sgs_cert.pdf" in names
        assert any(n.startswith("Summary_Communication_") and n.endswith(".xlsx") for n in names)

        manifest = json.loads(zf.read("EVIDENCE_SHA256_MANIFEST.json").decode("utf-8"))
        assert manifest["packet_classification"] == "ISO_14065_VERIFIER_NDA_ONLY"
        assert manifest["do_not_forward_to_eu_buyer"] is True
        assert manifest["combined_shipping_bills_excluded"] is True
        for entry in manifest["files"]:
            actual = hashlib.sha256(zf.read(entry["file"])).hexdigest()
            assert actual == entry["sha256"]

        readme = zf.read("README_VERIFIER.txt").decode("utf-8")
        assert "ISO 14065 VERIFIER NDA ONLY" in readme


def test_signoff_blocked_by_calc_error_and_records_sha256_on_success():
    with TestClient(app) as client:
        ov = client.get("/api/overview").json()
        steel_run = next(r for r in ov["runs"] if r["run_code"] == "RUN-2026Q4-STEEL-7208")
        run_id = steel_run["id"]

        # Inject a hard CALC_ERROR blocker directly into DB and confirm HTTP 409 blocks sign-off
        with SyncSessionLocal() as session:
            ce = AnomalyFlag(
                run_id=run_id,
                code="CALC_ERROR",
                severity="BLOCKER",
                title="Synthetic Hard CALC_ERROR",
                description="Test blocker preventing sign-off",
                regulatory_citation="IR (EU) 2025/2620",
                status="OPEN",
            )
            session.add(ce)
            session.commit()
            ce_id = ce.id

        try:
            res_blocked = client.post(
                f"/api/runs/{run_id}/signoff",
                json={"verifier_name": "Test Reviewer", "override_warnings": True},
            )
            assert res_blocked.status_code == 409
            assert "BLOCKER" in res_blocked.json()["detail"]
        finally:
            with SyncSessionLocal() as session:
                flag = session.get(AnomalyFlag, ce_id)
                if flag:
                    session.delete(flag)
                    session.commit()

        # Verify cryptographic signoff_sha256 works cleanly on approved Aluminum run
        alu_run = next(r for r in ov["runs"] if r["run_code"] == "RUN-2026Q4-ALUM-7604")
        res_ok = client.post(
            f"/api/runs/{alu_run['id']}/signoff",
            json={"verifier_name": "Ananya Kulkarni", "override_warnings": True},
        )
        assert res_ok.status_code == 200
        digest = res_ok.json()["signoff_sha256"]
        assert digest and len(digest) == 64
