from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select

from backend.app.adapters.email import get_email_provider
from backend.app.adapters.whatsapp import get_whatsapp_provider
from backend.app.config import get_settings
from backend.app.db.models import CommunicationLog, ComplianceRun, PrecursorBOMItem
from backend.app.db.session import SyncSessionLocal
from backend.app.scheduler.celery_app import celery_app

IST = ZoneInfo("Asia/Kolkata")


def is_ist_business_hours(now_utc: datetime | None = None) -> bool:
    """Enforce India (Asia/Kolkata) outreach window: Mon-Sat, 09:30-19:30 IST."""
    settings = get_settings()
    dt = (now_utc or datetime.now(timezone.utc)).astimezone(IST)
    if dt.weekday() == 6:  # Sunday only (Mon=0 .. Sat=5 allowed)
        return False
    current_minutes = dt.hour * 60 + dt.minute
    start_minutes = settings.ist_business_start_hour * 60 + settings.ist_business_start_minute
    end_minutes = settings.ist_business_end_hour * 60 + settings.ist_business_end_minute
    return start_minutes <= current_minutes < end_minutes


def _get_last_inbound_whatsapp_at(session, phone: str) -> datetime | None:
    row = session.execute(
        select(CommunicationLog)
        .where(
            CommunicationLog.channel == "WHATSAPP",
            CommunicationLog.direction == "INBOUND",
            CommunicationLog.recipient == phone,
        )
        .order_by(CommunicationLog.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    return row.created_at if row else None


def dispatch_single_precursor_chase(
    session,
    item: PrecursorBOMItem,
    run: ComplianceRun,
    channel: str = "BOTH",
    force_outside_business_hours: bool = False,
) -> dict:
    if not force_outside_business_hours and not is_ist_business_hours():
        return {
            "precursor_item_id": item.id,
            "supplier": item.supplier_name,
            "status": "DEFERRED_OUTSIDE_IST_BUSINESS_HOURS",
            "dispatched": False,
        }

    msg_body = (
        f"Dear {item.supplier_name} (UN/LOCODE {item.supplier_un_locode}),\n\n"
        f"Please share your verified CBAM {run.reporting_period} Specific Embedded Emissions (SEE) "
        f"sheet for CN {item.precursor_cn_code} ({item.quantity_tonnes} t supplied for {run.run_code}).\n"
        f"Without verified actuals, a marked-up default penalty of €{item.fallback_penalty_eur} applies "
        f"under IR (EU) 2025/2620.\n\nRegards,\nCBAM Compliance Team"
    )
    dispatched_channels: list[str] = []

    if channel in {"WHATSAPP", "BOTH"}:
        wa = get_whatsapp_provider()
        last_inbound = _get_last_inbound_whatsapp_at(session, item.supplier_whatsapp)
        res = wa.send_precursor_chase(
            to_phone=item.supplier_whatsapp,
            supplier_name=item.supplier_name,
            precursor_cn_code=item.precursor_cn_code,
            reporting_period=run.reporting_period,
            message_body=msg_body,
            last_inbound_at=last_inbound,  # Dynamically switches 24h session vs Meta Template
        )
        session.add(
            CommunicationLog(
                run_id=run.id,
                precursor_item_id=item.id,
                channel="WHATSAPP",
                direction="OUTBOUND",
                recipient=item.supplier_whatsapp,
                template_name=res.template_name,
                message_body=msg_body,
                provider_message_id=res.provider_message_id,
                status=res.status,
            )
        )
        dispatched_channels.append(f"WHATSAPP:{res.mode}")

    if channel in {"EMAIL", "BOTH"}:
        em = get_email_provider()
        res = em.send_email(
            to_email=item.supplier_email,
            subject=f"Action Required: CBAM {run.reporting_period} Actual SEE — CN {item.precursor_cn_code}",
            body=msg_body,
        )
        session.add(
            CommunicationLog(
                run_id=run.id,
                precursor_item_id=item.id,
                channel="EMAIL",
                direction="OUTBOUND",
                recipient=item.supplier_email,
                template_name="cbam_tier2_email_v1",
                message_body=msg_body,
                provider_message_id=res.provider_message_id,
                status=res.status,
            )
        )
        dispatched_channels.append("EMAIL")

    item.reminder_count = (item.reminder_count or 0) + 1
    item.last_chased_at = datetime.now(timezone.utc)
    if item.chase_status == "PENDING":
        item.chase_status = "REMINDED"
    session.commit()

    return {
        "precursor_item_id": item.id,
        "supplier": item.supplier_name,
        "channels": dispatched_channels,
        "reminder_count": item.reminder_count,
        "chase_status": item.chase_status,
        "dispatched": True,
    }


@celery_app.task(name="cbam.chase_pending_precursors")
def chase_pending_precursors_task(force: bool = False) -> dict:
    if not force and not is_ist_business_hours():
        return {"skipped": True, "reason": "Outside IST business hours (09:30-19:30 Mon-Sat)"}

    results = []
    with SyncSessionLocal() as session:
        items = list(
            session.execute(
                select(PrecursorBOMItem).where(
                    PrecursorBOMItem.chase_status.in_(["PENDING", "REMINDED"])
                )
            ).scalars().all()
        )
        for item in items:
            run = session.get(ComplianceRun, item.run_id)
            if run:
                results.append(
                    dispatch_single_precursor_chase(
                        session, item, run, channel="BOTH", force_outside_business_hours=force
                    )
                )
    return {"skipped": False, "chased_count": len(results), "results": results}
