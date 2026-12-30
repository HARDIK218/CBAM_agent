from __future__ import annotations

from decimal import Decimal
from pathlib import Path

from fastapi.testclient import TestClient

from backend.app.adapters.parser_base import (
    DeterministicLocalParser,
    ExtractedField,
    run_post_extraction_crosschecks,
)
from backend.app.adapters.tally_importer import parse_tally_csv, parse_tally_prime_xml
from backend.app.db.models import ActivityInput, AnomalyFlag, EvidenceDocument, PrecursorBOMItem
from backend.app.db.session import SyncSessionLocal
from backend.app.graph.subgraph_precursor import (
    build_targeted_bilingual_reply,
    parse_supplier_whatsapp_reply,
)
from backend.app.main import app


def test_ocr_confidence_gating_and_meter_math_crosscheck():
    # Low confidence triggers WARNING
    checks_low = run_post_extraction_crosschecks(
        {"consumption_kwh": "50000"},
        [ExtractedField("consumption_kwh", "50000", "kWh", confidence=0.72)],
        reporting_period="2026-Q4",
    )
    assert any(c.check_name == "OCR_CONFIDENCE_THRESHOLD" and c.severity == "WARNING" for c in checks_low)

    # Meter reading mismatch (closing - opening != billed) triggers BLOCKER
    checks_bad = run_post_extraction_crosschecks(
        {"opening_reading": "1000", "closing_reading": "2500", "consumption_kwh": "9999", "bill_date": "15/05/2026"},
        [ExtractedField("consumption_kwh", "9999", "kWh", confidence=0.95)],
        reporting_period="2026-Q4",
    )
    assert any(c.check_name == "METER_READING_RECONCILIATION" and c.severity == "BLOCKER" and not c.passed for c in checks_bad)
    assert any(c.check_name == "BILL_DATE_IN_QUARTER" and c.severity == "WARNING" and not c.passed for c in checks_bad)

    # Offline scanned image fallback sets needs_ocr_review=True & low confidence
    parser = DeterministicLocalParser()
    img_res = parser.parse_evidence_pdf(b"\x89PNG\r\n\x1a\nFAKE", "meter_scan.png", reporting_period="2026-Q4")
    assert img_res.extraction_mode == "OFFLINE_IMAGE_FALLBACK"
    assert img_res.needs_ocr_review is True

    # Digital text bill with valid meter math passes
    txt_bill = b"Meter ID: MSEDCL-HT-01\nOpening Reading: 10000\nClosing Reading: 25000\nConsumption: 15000 kWh\nBill Date: 15/11/2026"
    ok_res = parser.parse_evidence_pdf(txt_bill, "msedcl_nov_2026.txt", reporting_period="2026-Q4")
    assert ok_res.extraction_mode == "DIGITAL_NATIVE"
    assert all(c.passed for c in ok_res.cross_checks)


def test_upload_low_confidence_image_creates_ocr_review_anomaly():
    with TestClient(app) as client:
        ov = client.get("/api/overview").json()
        alu_run = next(r for r in ov["runs"] if r["run_code"] == "RUN-2026Q4-ALUM-7604")
        rid = alu_run["id"]
        doc_id = None
        try:
            up = client.post(
                f"/api/runs/{rid}/upload",
                data={"doc_type": "OTHER"},
                files={"file": ("blurry_bill.png", b"\x89PNG\r\n\x1a\nMOCK", "image/png")},
            )
            assert up.status_code == 200
            body = up.json()
            doc_id = body["doc_id"]
            assert body["ocr_flags_created"] >= 1
            det = client.get(f"/api/runs/{rid}").json()
            assert any(a["code"] == "FLAG_OCR_REVIEW_REQUIRED" for a in det["anomalies"])
        finally:
            if doc_id:
                with SyncSessionLocal() as session:
                    for fl in session.query(AnomalyFlag).filter(AnomalyFlag.affected_entity_id == doc_id).all():
                        session.delete(fl)
                    d = session.get(EvidenceDocument, doc_id)
                    if d:
                        session.delete(d)
                    session.commit()


def test_two_way_bilingual_whatsapp_parser_and_bounds():
    # Complete English reply (with space inside UN/LOCODE)
    p_en = parse_supplier_whatsapp_reply(
        "Raipur DRI Q4 2026 actual SEE 2.45 tCO2/t, UNLOCODE IN RPR, lab cert attached",
        fallback_cn_code="72031000",
    )
    assert p_en.actual_direct_see == Decimal("2.45")
    assert p_en.supplier_un_locode == "INRPR"
    assert p_en.reporting_period == "2026-Q4"
    assert p_en.has_evidence_attached is True
    assert p_en.missing_fields == []
    outcome, msg = build_targeted_bilingual_reply(
        supplier_name="Raipur Sponge", parsed=p_en, thermo_min=Decimal("0.85"), thermo_max=Decimal("5.20")
    )
    assert outcome == "STAGED_PENDING_APPROVAL"
    assert "PENDING_VERIFICATION_APPROVAL" in msg

    # Hinglish reply missing UN/LOCODE & evidence
    p_hi = parse_supplier_whatsapp_reply("Sir hamara Q4 SEE 2.60 tCO2 hai", fallback_cn_code="72031000")
    assert p_hi.detected_language == "HINGLISH"
    assert "UN_LOCODE" in p_hi.missing_fields
    assert "EVIDENCE_FILE" in p_hi.missing_fields
    o_hi, msg_hi = build_targeted_bilingual_reply(
        supplier_name="Raipur Sponge", parsed=p_hi, thermo_min=Decimal("0.85"), thermo_max=Decimal("5.20")
    )
    assert o_hi == "FOLLOW_UP_NEEDED"
    assert "Kripya" in msg_hi

    # Out-of-bounds physical SEE rejected
    p_bad = parse_supplier_whatsapp_reply(
        "Q4 2026 SEE 14.90 tCO2/t, UNLOCODE INRPR, pdf attached", fallback_cn_code="72031000"
    )
    o_bad, _ = build_targeted_bilingual_reply(
        supplier_name="Raipur Sponge", parsed=p_bad, thermo_min=Decimal("0.85"), thermo_max=Decimal("5.20")
    )
    assert o_bad == "REJECTED_OUT_OF_BOUNDS"


def test_whatsapp_sandbox_simulator_endpoint():
    with TestClient(app) as client:
        ov = client.get("/api/overview").json()
        steel_run = next(r for r in ov["runs"] if r["run_code"] == "RUN-2026Q4-STEEL-7208")
        det = client.get(f"/api/runs/{steel_run['id']}").json()
        prec = next(p for p in det["precursor_items"] if p["precursor_cn_code"] == "72031000")

        # Snapshot original state so live DB stays clean
        with SyncSessionLocal() as session:
            orig = session.get(PrecursorBOMItem, prec["id"])
            orig_state = (orig.chase_status, orig.actual_direct_see, orig.evidence_doc_id, orig.evidence_sha256)

        try:
            res = client.post(
                f"/api/precursors/{prec['id']}/simulate-whatsapp-reply",
                json={"message_body": "Raipur DRI Q4 2026 actual SEE 2.55 tCO2/t, UNLOCODE IN RPR, lab cert attached"},
            )
            assert res.status_code == 200
            body = res.json()
            assert body["outcome"] == "STAGED_PENDING_APPROVAL"
            assert body["reply_mode"] == "SESSION"
            assert body["sandbox_mode"] is True
            assert len(body["staged_evidence_sha256"]) == 64
        finally:
            with SyncSessionLocal() as session:
                p = session.get(PrecursorBOMItem, prec["id"])
                if p:
                    if p.evidence_doc_id and p.evidence_doc_id != orig_state[2]:
                        old_doc = session.get(EvidenceDocument, p.evidence_doc_id)
                        p.evidence_doc_id = orig_state[2]
                        if old_doc:
                            session.delete(old_doc)
                    p.chase_status = orig_state[0]
                    p.actual_direct_see = orig_state[1]
                    p.evidence_sha256 = orig_state[3]
                    session.commit()


def test_tally_prime_xml_and_csv_parsers_and_import_endpoint():
    xml_path = Path("data/synthetic/pune_steel_q4_2026_tally_vouchers.xml")
    parsed_xml = parse_tally_prime_xml(xml_path.read_bytes())
    assert parsed_xml.total_vouchers_scanned == 5
    assert parsed_xml.ignored_vouchers == 1
    assert len(parsed_xml.mapped_entries) == 4
    codes = {e.material_code for e in parsed_xml.mapped_entries}
    assert {"INDIAN_STEAM_COAL", "DIESEL", "GRID_ELECTRICITY", "EXPORT_SALES"}.issubset(codes)

    csv_data = b"Date,Voucher No,Particulars,Quantity,Unit,Amount,Narration\n2026-11-10,PUR-1,Steam Coal,5,MT,35000,Coal lot"
    parsed_csv = parse_tally_csv(csv_data)
    assert len(parsed_csv.mapped_entries) == 1
    assert parsed_csv.mapped_entries[0].material_code == "INDIAN_STEAM_COAL"

    with TestClient(app) as client:
        ov = client.get("/api/overview").json()
        alu_run = next(r for r in ov["runs"] if r["run_code"] == "RUN-2026Q4-ALUM-7604")
        rid = alu_run["id"]
        created_doc_id = None
        created_act_ids: list[str] = []
        try:
            imp = client.post(f"/api/runs/{rid}/import-tally", data={"use_fixture": "true"})
            assert imp.status_code == 200
            body = imp.json()
            created_doc_id = body["doc_id"]
            created_act_ids = [r["activity_id"] for r in body["imported_activity_rows"]]
            assert len(body["sha256_hash"]) == 64
            assert len(created_act_ids) == 3  # Coal, Diesel, MSEDCL electricity
            assert len(body["export_dispatches_detected"]) == 1
        finally:
            with SyncSessionLocal() as session:
                for aid in created_act_ids:
                    a = session.get(ActivityInput, aid)
                    if a:
                        session.delete(a)
                session.flush()
                if created_doc_id:
                    d = session.get(EvidenceDocument, created_doc_id)
                    if d:
                        session.delete(d)
                session.commit()
            client.post(f"/api/runs/{rid}/recalculate")
