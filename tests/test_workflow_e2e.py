from __future__ import annotations

from fastapi.testclient import TestClient

from backend.app.main import app


def test_health_and_overview_kpis():
    with TestClient(app) as client:
        h = client.get("/health")
        assert h.status_code == 200
        assert h.json()["zero_llm_math"] is True

        ov = client.get("/api/overview").json()
        assert ov["runs_count"] >= 2
        assert ov["de_minimis_exempt_count"] >= 1
        assert float(ov["total_savings_eur"]) > 100000


def test_live_evidence_sha256_verification():
    with TestClient(app) as client:
        ov = client.get("/api/overview").json()
        steel_run = next(r for r in ov["runs"] if r["run_code"] == "RUN-2026Q4-STEEL-7208")
        det = client.get(f"/api/runs/{steel_run['id']}").json()
        assert len(det["graph_trace"]) >= 4
        doc_id = det["evidence_docs"][0]["id"]
        ver = client.get(f"/api/evidence/{doc_id}/verify").json()
        assert ver["integrity_verified"] is True
        assert ver["computed_sha256"] == ver["expected_sha256"]


def test_rag_citations_distinct_topics_and_numeric_guardrail():
    with TestClient(app) as client:
        r_annex = client.post(
            "/api/regulatory/query",
            json={"question": "Are indirect electricity emissions excluded under Annex II?", "cn_code": "72081000"},
        ).json()
        assert "Annex II" in r_annex["answer"]
        assert "cbam_regulatory_tables" in r_annex["numeric_disclaimer"]

        r_dm = client.post(
            "/api/regulatory/query",
            json={"question": "Explain the 50-tonne de minimis mass exemption rule."},
        ).json()
        assert any("DE-MINIMIS" in c["chunk_id"] for c in r_dm["citations"])

        r_ppa = client.post(
            "/api/regulatory/query",
            json={"question": "What physical-link PPA criteria apply to renewable electricity?"},
        ).json()
        assert any("PPA" in c["chunk_id"] for c in r_ppa["citations"])


def test_simulator_2026_2027_2028_and_carbon_price():
    with TestClient(app) as client:
        ov = client.get("/api/overview").json()
        steel_run = next(r for r in ov["runs"] if r["run_code"] == "RUN-2026Q4-STEEL-7208")
        sim28 = client.post(
            f"/api/runs/{steel_run['id']}/simulate",
            json={
                "run_id": steel_run["id"],
                "ppa_renewable_share_pct": 50,
                "dri_actual_see_override": 2.45,
                "carbon_price_paid_india_eur": 5000,
                "reporting_year_override": 2028,
            },
        ).json()
        assert sim28["default_markup_pct"] == "0.3000"
        assert sim28["cbam_factor"] == "0.9000"
        assert float(sim28["simulated_savings_eur"]) > float(sim28["baseline_savings_eur"])


def test_buyer_safe_vs_verifier_nda_download_headers():
    with TestClient(app) as client:
        ov = client.get("/api/overview").json()
        steel_run = next(r for r in ov["runs"] if r["run_code"] == "RUN-2026Q4-STEEL-7208")
        det = client.get(f"/api/runs/{steel_run['id']}").json()
        buyer_a_id = det["shipments"][0]["id"]

        xl = client.get(f"/api/shipments/{buyer_a_id}/download/excel")
        assert xl.status_code == 200
        assert xl.headers["X-CBAM-Classification"] == "BUYER_SAFE"
        assert "Summary_Communication_" in xl.headers["Content-Disposition"]

        pdf = client.get(f"/api/shipments/{buyer_a_id}/download/pdf")
        assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
        assert pdf.headers["X-CBAM-Classification"] == "BUYER_SAFE"

        zp = client.get(f"/api/shipments/{buyer_a_id}/download/zip")
        assert zp.status_code == 200
        assert zp.headers["X-CBAM-Classification"] == "ISO_14065_VERIFIER_NDA_ONLY"
        assert "Verifier_NDA_AuditPack_" in zp.headers["Content-Disposition"]


def test_activity_edit_rejects_unverified_ppa_and_recomputes_physics():
    with TestClient(app) as client:
        ov = client.get("/api/overview").json()
        steel_run = next(r for r in ov["runs"] if r["run_code"] == "RUN-2026Q4-STEEL-7208")
        det = client.get(f"/api/runs/{steel_run['id']}").json()
        grid_act = next(a for a in det["activity_inputs"] if a["material_code"] == "GRID_ELECTRICITY")

        # Trying to claim zero-EF PPA on MSEDCL grid electricity (no PPA_CONTRACT) MUST force CEA 0.716 fallback!
        patched = client.patch(
            f"/api/activities/{grid_act['id']}",
            json={"is_ppa_qualified": True},
        )
        assert patched.status_code == 200
        body = patched.json()
        assert body["is_ppa_qualified"] is False
        assert float(body["computed_tco2"]) > 0


def test_whatsapp_webhook_challenge_and_inbound_log():
    with TestClient(app) as client:
        ch = client.get(
            "/webhooks/whatsapp",
            params={
                "hub.mode": "subscribe",
                "hub.verify_token": "cbam_india_verify_token",
                "hub.challenge": "987654",
            },
        )
        assert ch.status_code == 200 and ch.text == "987654"

        inbound = client.post(
            "/webhooks/whatsapp",
            json={
                "entry": [{
                    "changes": [{
                        "value": {
                            "messages": [{
                                "from": "+919826100991",
                                "id": "wamid.test.inbound.1",
                                "text": {"body": "Uploading Q4 DRI SEE sheet today."},
                            }]
                        }
                    }]
                }]
            },
        )
        assert inbound.status_code == 200
        assert inbound.json()["recorded_messages"] == 1


def test_precursor_chase_endpoint_and_force_override():
    with TestClient(app) as client:
        ov = client.get("/api/overview").json()
        steel_run = next(r for r in ov["runs"] if r["run_code"] == "RUN-2026Q4-STEEL-7208")
        det = client.get(f"/api/runs/{steel_run['id']}").json()
        pending = [p for p in det["precursor_items"] if p["used_default_fallback"]]
        target = pending[0] if pending else det["precursor_items"][0]

        res = client.post(
            f"/api/precursors/{target['id']}/chase",
            json={"channel": "BOTH", "force_outside_business_hours": True},
        )
        assert res.status_code == 200
        assert res.json()["dispatched"] is True
        assert res.json()["reminder_count"] >= 1


def test_upload_evidence_pdf_and_add_diesel_bill_entry():
    from pathlib import Path
    from backend.app.db.models import ActivityInput, EvidenceDocument
    from backend.app.db.session import SyncSessionLocal

    with TestClient(app) as client:
        ov = client.get("/api/overview").json()
        alu_run = next(r for r in ov["runs"] if r["run_code"] == "RUN-2026Q4-ALUM-7604")
        run_id = alu_run["id"]
        created_doc_ids = []
        created_act_ids = []

        try:
            # 1. Real multipart PDF upload into immutable SHA-256 vault
            pdf_path = Path("data/synthetic/msedcl_electricity_bill_q4_2026.pdf")
            with pdf_path.open("rb") as f:
                up = client.post(
                    f"/api/runs/{run_id}/upload",
                    data={"doc_type": "UTILITY_BILL"},
                    files={"file": (pdf_path.name, f, "application/pdf")},
                )
            assert up.status_code == 200
            body = up.json()
            assert len(body["sha256_hash"]) == 64
            assert body["extracted_fields"].get("consumption_kwh") == "620000"
            created_doc_ids.append(body["doc_id"])

            # Verify live vault hash check passes on uploaded file
            ver = client.get(f"/api/evidence/{body['doc_id']}/verify").json()
            assert ver["integrity_verified"] is True

            # 2. Manual diesel bill entry with attached receipt (1000 Ltrs -> 0.84 t)
            add = client.post(
                f"/api/runs/{run_id}/activities",
                data={
                    "material_code": "DIESEL",
                    "quantity": "1000",
                    "unit": "Ltrs",
                    "description": "HPCL DG Diesel Inv #991",
                },
                files={"file": ("hpcl_inv_991.txt", b"HPCL Invoice 991 - 1000 Ltrs HSD", "text/plain")},
            )
            assert add.status_code == 200
            ab = add.json()
            assert ab["normalized_quantity"] == "0.840000"
            assert ab["normalized_unit"] == "t"
            assert len(ab["evidence_sha256"]) == 64
            created_act_ids.append(ab["activity_id"])
        finally:
            # Clean up synthetic test entries so live demo DB stays pristine
            with SyncSessionLocal() as session:
                for aid in created_act_ids:
                    a = session.get(ActivityInput, aid)
                    if a:
                        if a.evidence_doc_id:
                            created_doc_ids.append(a.evidence_doc_id)
                        session.delete(a)
                session.flush()
                for did in created_doc_ids:
                    d = session.get(EvidenceDocument, did)
                    if d:
                        session.delete(d)
                session.commit()
            client.post(f"/api/runs/{run_id}/recalculate")

