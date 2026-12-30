from __future__ import annotations

from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse
from sqlalchemy import select

from backend.app.adapters.storage import compute_sha256, get_storage_provider
from backend.app.adapters.whatsapp import get_whatsapp_provider
from backend.app.config import get_settings
from backend.app.db.models import (
    CBAMRegulatoryTable,
    CommunicationLog,
    ComplianceRun,
    EvidenceDocument,
    Installation,
    Organization,
    PrecursorBOMItem,
)
from backend.app.db.session import SyncSessionLocal, init_db_sync
from backend.app.graph.subgraph_precursor import (
    build_targeted_bilingual_reply,
    parse_supplier_whatsapp_reply,
)
from backend.app.routers.dashboard import router as dashboard_router
from backend.app.scheduler.tasks import is_ist_business_hours
from scripts.seed_demo_data import seed_all_demo_data

settings = get_settings()


def ensure_organizations_seeded(session) -> None:
    """Idempotently seed multi-tenant consultant workspaces & assign existing installations."""
    apex = session.execute(select(Organization).where(Organization.org_code == "ORG-APEX-PUNE")).scalar_one_or_none()
    if not apex:
        apex = Organization(
            org_code="ORG-APEX-PUNE",
            name="Apex Carbon Advisory — Pune & NCR",
            org_type="CONSULTANCY",
            city="Pune",
        )
        session.add(apex)
        session.flush()

    rajkot = session.execute(select(Organization).where(Organization.org_code == "ORG-SAURASHTRA-02")).scalar_one_or_none()
    if not rajkot:
        rajkot = Organization(
            org_code="ORG-SAURASHTRA-02",
            name="Saurashtra Metals Advisory — Rajkot",
            org_type="CONSULTANCY",
            city="Rajkot",
        )
        session.add(rajkot)
        session.flush()

    for inst in session.execute(select(Installation)).scalars().all():
        if not inst.organization_id:
            inst.organization_id = apex.id
    session.commit()


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db_sync()
    with SyncSessionLocal() as session:
        has_run = session.execute(select(ComplianceRun)).scalars().first()
        if not has_run:
            seed_all_demo_data(session)
        ensure_organizations_seeded(session)
    yield


app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    description=(
        "6-layer multi-agent EU CBAM Compliance & Emissions Packet Generator "
        "for the India-to-EU Corridor (2026+ Definitive Regime)."
    ),
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list + ["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(dashboard_router)


@app.get("/health")
def health() -> dict:
    return {
        "status": "ok",
        "service": settings.app_name,
        "environment": settings.app_env,
        "zero_llm_math": True,
    }


@app.get("/webhooks/whatsapp", response_class=PlainTextResponse)
def verify_whatsapp_webhook(
    hub_mode: str = Query(default="", alias="hub.mode"),
    hub_verify_token: str = Query(default="", alias="hub.verify_token"),
    hub_challenge: str = Query(default="", alias="hub.challenge"),
):
    if hub_mode == "subscribe" and hub_verify_token == settings.meta_wa_verify_token:
        return hub_challenge
    raise HTTPException(status_code=403, detail="Invalid WhatsApp webhook verification token")


def process_inbound_whatsapp_reply(
    session,
    *,
    sender_phone: str,
    text_body: str,
    provider_message_id: str | None = None,
    has_media_payload: bool = False,
    precursor_item_id: str | None = None,
) -> dict:
    """Active stateful two-way English/Hinglish WhatsApp Tier-2 supplier workflow."""
    from datetime import datetime, timezone
    from decimal import Decimal
    from sqlalchemy import case

    # Match Tier-2 supplier record by explicit ID or phone number
    item = session.get(PrecursorBOMItem, precursor_item_id) if precursor_item_id else None
    if not item:
        norm_phone = sender_phone.replace(" ", "").replace("-", "")
        all_items = list(session.execute(select(PrecursorBOMItem)).scalars().all())
        item = next(
            (p for p in all_items if p.supplier_whatsapp.replace(" ", "").replace("-", "") == norm_phone),
            None,
        )

    run = session.get(ComplianceRun, item.run_id) if item else None
    inbound_log = CommunicationLog(
        run_id=run.id if run else None,
        precursor_item_id=item.id if item else None,
        channel="WHATSAPP",
        direction="INBOUND",
        recipient=sender_phone,
        message_body=text_body,
        provider_message_id=provider_message_id,
        status="RECEIVED",
    )
    session.add(inbound_log)
    session.flush()

    if not item or not run:
        session.commit()
        return {"outcome": "LOGGED_UNMATCHED_SUPPLIER", "sender": sender_phone, "reply_sent": False}

    parsed = parse_supplier_whatsapp_reply(
        text_body,
        has_media_payload=has_media_payload,
        fallback_cn_code=item.precursor_cn_code,
        fallback_period=run.reporting_period,
    )

    # Thermodynamic bounds from cbam_regulatory_tables (NEVER from LLM/RAG!)
    source_rank = case((CBAMRegulatoryTable.source_type == "OFFICIAL", 0), else_=1)
    p_reg = session.execute(
        select(CBAMRegulatoryTable)
        .where(
            CBAMRegulatoryTable.cn_code == (parsed.precursor_cn_code or item.precursor_cn_code),
            CBAMRegulatoryTable.country_code == "IN",
            CBAMRegulatoryTable.reporting_year == run.reporting_year,
        )
        .order_by(source_rank, CBAMRegulatoryTable.version_tag.desc())
    ).scalars().first()
    thermo_min = p_reg.thermodynamic_min_see if p_reg else Decimal("0.1000")
    thermo_max = p_reg.thermodynamic_max_see if p_reg else Decimal("8.0000")

    outcome, reply_msg = build_targeted_bilingual_reply(
        supplier_name=item.supplier_name,
        parsed=parsed,
        thermo_min=thermo_min,
        thermo_max=thermo_max,
    )

    staged_sha256: str | None = None
    if outcome == "STAGED_PENDING_APPROVAL" and parsed.actual_direct_see is not None:
        raw_payload = (
            f"WHATSAPP INBOUND SUBMISSION (STAGED)\n"
            f"Supplier: {item.supplier_name}\n"
            f"Phone: {sender_phone}\n"
            f"UN/LOCODE: {parsed.supplier_un_locode}\n"
            f"CN Code: {parsed.precursor_cn_code}\n"
            f"Period: {parsed.reporting_period}\n"
            f"Actual Direct SEE: {parsed.actual_direct_see} tCO2/t\n"
            f"Actual Indirect SEE: {parsed.actual_indirect_see or Decimal('0')} tCO2/t\n"
            f"Message ID: {provider_message_id or 'N/A'}\n"
            f"Raw Body: {text_body}\n"
            f"Received At: {datetime.now(timezone.utc).isoformat()}\n"
        ).encode("utf-8")
        storage = get_storage_provider()
        key = f"evidence/{run.installation_id}/whatsapp_{item.id}_{compute_sha256(raw_payload)[:8]}.txt"
        stored = storage.put_bytes(key, raw_payload, mime_type="text/plain")
        doc = EvidenceDocument(
            installation_id=run.installation_id,
            run_id=run.id,
            doc_type="SUPPLIER_SEE_SHEET",
            filename=key.split("/")[-1],
            mime_type="text/plain",
            storage_key=stored.storage_key,
            storage_bucket=stored.storage_bucket,
            sha256_hash=stored.sha256_hash,
            byte_size=stored.byte_size,
            metadata_json={
                "source": "WHATSAPP_INBOUND_STAGED",
                "detected_language": parsed.detected_language,
                "provider_message_id": provider_message_id,
                "staged_actual_direct_see": str(parsed.actual_direct_see),
                "staged_un_locode": parsed.supplier_un_locode,
            },
        )
        session.add(doc)
        session.flush()
        staged_sha256 = doc.sha256_hash

        # Keep existing live UN/LOCODE and live applied SEE untouched until manager verifies/approves!
        item.chase_status = "PENDING_VERIFICATION_APPROVAL"
        item.evidence_doc_id = doc.id
        item.evidence_sha256 = doc.sha256_hash

    # Replies to user-initiated inbound WhatsApp messages operate inside the active 24h Meta session window
    wa = get_whatsapp_provider()
    now_utc = datetime.now(timezone.utc)
    can_reply_now = True  # active user-initiated 24h session window
    wa_res = None
    if can_reply_now or is_ist_business_hours(now_utc):
        wa_res = wa.send_precursor_chase(
            to_phone=sender_phone,
            supplier_name=item.supplier_name,
            precursor_cn_code=item.precursor_cn_code,
            reporting_period=run.reporting_period,
            message_body=reply_msg,
            last_inbound_at=now_utc,  # Active session window!
        )
        session.add(
            CommunicationLog(
                run_id=run.id,
                precursor_item_id=item.id,
                channel="WHATSAPP",
                direction="OUTBOUND",
                recipient=sender_phone,
                template_name=wa_res.template_name,
                message_body=reply_msg,
                provider_message_id=wa_res.provider_message_id,
                status=wa_res.status,
            )
        )

    session.commit()
    return {
        "outcome": outcome,
        "precursor_item_id": item.id,
        "supplier_name": item.supplier_name,
        "chase_status": item.chase_status,
        "detected_language": parsed.detected_language,
        "extracted": {
            "actual_direct_see": str(parsed.actual_direct_see) if parsed.actual_direct_see is not None else None,
            "precursor_cn_code": parsed.precursor_cn_code,
            "supplier_un_locode": parsed.supplier_un_locode,
            "reporting_period": parsed.reporting_period,
            "has_evidence_attached": parsed.has_evidence_attached,
        },
        "missing_fields": parsed.missing_fields,
        "thermodynamic_bounds": [str(thermo_min), str(thermo_max)],
        "staged_evidence_sha256": staged_sha256,
        "reply_sent": wa_res is not None,
        "reply_mode": wa_res.mode if wa_res else None,
        "reply_message": reply_msg,
    }


@app.post("/webhooks/whatsapp")
async def receive_whatsapp_webhook(request: Request) -> dict:
    payload = await request.json()
    entries = payload.get("entry", [])
    recorded = 0
    outcomes: list[dict] = []
    with SyncSessionLocal() as session:
        for entry in entries:
            for change in entry.get("changes", []):
                value = change.get("value", {})
                for msg in value.get("messages", []):
                    sender = msg.get("from", "unknown")
                    has_media = msg.get("type") in {"document", "image"} or bool(msg.get("document") or msg.get("image"))
                    text_body = (
                        msg.get("text", {}).get("body")
                        or msg.get("document", {}).get("caption")
                        or msg.get("image", {}).get("caption")
                        or str(msg.get("type", "media"))
                    )
                    res = process_inbound_whatsapp_reply(
                        session,
                        sender_phone=sender,
                        text_body=text_body,
                        provider_message_id=msg.get("id"),
                        has_media_payload=has_media,
                    )
                    outcomes.append(res)
                    recorded += 1
    return {"status": "accepted", "recorded_messages": recorded, "outcomes": outcomes}
