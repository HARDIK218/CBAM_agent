from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Optional

from langgraph.graph import END, START, StateGraph

from backend.app.graph.state import CBAMState


@dataclass
class ParsedSupplierWAReply:
    raw_text: str
    actual_direct_see: Optional[Decimal] = None
    actual_indirect_see: Optional[Decimal] = None
    precursor_cn_code: Optional[str] = None
    supplier_un_locode: Optional[str] = None
    reporting_period: Optional[str] = None
    has_evidence_attached: bool = False
    detected_language: str = "EN"  # EN | HINGLISH
    missing_fields: list[str] = field(default_factory=list)


_HINGLISH_HINTS = ("hamara", "bhej", "diya", "hai", "sir", "ji", "kripya", "attach kar", "kar diya", "mera")
_EVIDENCE_HINTS = ("attached", "attachment", "lab cert", "cert attached", "pdf", "bhej diya", "report sent", "sheet sent", "uploaded")


def parse_supplier_whatsapp_reply(
    text: str,
    *,
    has_media_payload: bool = False,
    fallback_cn_code: Optional[str] = None,
    fallback_period: str = "2026-Q4",
) -> ParsedSupplierWAReply:
    """Parse inbound English or Hinglish Tier-2 supplier WhatsApp replies deterministically."""
    raw = text.strip()
    lower = raw.lower()
    lang = "HINGLISH" if any(h in lower for h in _HINGLISH_HINTS) else "EN"

    # Extract SEE (handles "SEE 2.45 tCO2/t", "actual direct see: 2.45", "SEE=2.45")
    direct_see: Optional[Decimal] = None
    m_see = re.search(r"(?:direct\s*)?see[\s:=]+([0-9]+(?:\.[0-9]+)?)", raw, re.I)
    if m_see:
        try:
            direct_see = Decimal(m_see.group(1))
        except InvalidOperation:
            direct_see = None

    indirect_see: Optional[Decimal] = None
    m_ind = re.search(r"indirect\s*(?:see)?[\s:=]+([0-9]+(?:\.[0-9]+)?)", raw, re.I)
    if m_ind:
        try:
            indirect_see = Decimal(m_ind.group(1))
        except InvalidOperation:
            indirect_see = None

    # Extract 8-digit CN code
    cn_match = re.search(r"\b(72\d{6}|73\d{6}|76\d{6}|2523\d{4}|3102\d{4}|28041000)\b", raw)
    cn_code = cn_match.group(1) if cn_match else fallback_cn_code

    # Extract UN/LOCODE (normalizes "UNLOCODE IN RPR" -> "INRPR")
    un_locode: Optional[str] = None
    m_un = re.search(r"un/?locode[\s:=]+([A-Z]{2})\s*([A-Z0-9]{3})\b", raw, re.I)
    if m_un:
        un_locode = (m_un.group(1) + m_un.group(2)).upper()
    else:
        m_un2 = re.search(r"\b(IN[A-Z]{3})\b", raw)
        if m_un2:
            un_locode = m_un2.group(1).upper()

    # Extract period (e.g. "2026-Q4" or "Q4 2026" or "Q4")
    period: Optional[str] = None
    m_p1 = re.search(r"\b(20\d{2})[\-\s]?(Q[1-4])\b", raw, re.I)
    m_p2 = re.search(r"\b(Q[1-4])[\-\s]?(20\d{2})\b", raw, re.I)
    m_p3 = re.search(r"\b(Q[1-4])\b", raw, re.I)
    if m_p1:
        period = f"{m_p1.group(1)}-{m_p1.group(2).upper()}"
    elif m_p2:
        period = f"{m_p2.group(2)}-{m_p2.group(1).upper()}"
    elif m_p3:
        period = f"{fallback_period[:4]}-{m_p3.group(1).upper()}"

    has_evidence = has_media_payload or any(k in lower for k in _EVIDENCE_HINTS)

    missing: list[str] = []
    if direct_see is None:
        missing.append("ACTUAL_DIRECT_SEE")
    if not un_locode:
        missing.append("UN_LOCODE")
    if not cn_code:
        missing.append("CN_CODE")
    if not period:
        missing.append("REPORTING_PERIOD")
    if not has_evidence:
        missing.append("EVIDENCE_FILE")

    return ParsedSupplierWAReply(
        raw_text=raw,
        actual_direct_see=direct_see,
        actual_indirect_see=indirect_see,
        precursor_cn_code=cn_code,
        supplier_un_locode=un_locode,
        reporting_period=period,
        has_evidence_attached=has_evidence,
        detected_language=lang,
        missing_fields=missing,
    )


def build_targeted_bilingual_reply(
    *,
    supplier_name: str,
    parsed: ParsedSupplierWAReply,
    thermo_min: Decimal,
    thermo_max: Decimal,
) -> tuple[str, str]:
    """Return (outcome, concise_bilingual_message)."""
    if parsed.actual_direct_see is not None and not (thermo_min <= parsed.actual_direct_see <= thermo_max):
        msg = (
            f"Thank you {supplier_name}. The reported SEE ({parsed.actual_direct_see} tCO2/t) is outside "
            f"the physical envelope [{thermo_min}, {thermo_max}] tCO2/t for CN {parsed.precursor_cn_code}. "
            f"Please re-check and resend only the verified direct SEE value. / "
            f"Dhanyavaad — yeh SEE value valid physical range se bahar hai; kripya sahi direct SEE bhejein."
        )
        return "REJECTED_OUT_OF_BOUNDS", msg

    if parsed.missing_fields:
        labels = {
            "ACTUAL_DIRECT_SEE": "verified direct SEE (tCO2/t)",
            "UN_LOCODE": "5-character UN/LOCODE (e.g. INRPR)",
            "CN_CODE": "8-digit CN code",
            "REPORTING_PERIOD": "reporting quarter (e.g. 2026-Q4)",
            "EVIDENCE_FILE": "lab cert / verified SEE sheet attachment",
        }
        needed = ", ".join(labels.get(k, k) for k in parsed.missing_fields)
        msg = (
            f"Thanks {supplier_name}! Please share only the missing item(s): {needed}. / "
            f"Kripya sirf yeh missing details bhej dijiye: {needed}."
        )
        return "FOLLOW_UP_NEEDED", msg

    msg = (
        f"Received {supplier_name}: CN {parsed.precursor_cn_code}, {parsed.reporting_period}, "
        f"Direct SEE {parsed.actual_direct_see} tCO2/t, UN/LOCODE {parsed.supplier_un_locode}. "
        f"Staged for compliance verification (PENDING_VERIFICATION_APPROVAL). / "
        f"Shukriya — aapka data receive ho gaya hai aur verification ke liye stage kar diya hai."
    )
    return "STAGED_PENDING_APPROVAL", msg


def detect_precursors_node(state: CBAMState) -> dict:
    items = state.get("precursor_items", [])
    pending: list[str] = []
    penalty_total = Decimal("0.00")

    for p in items:
        if p.get("used_default_fallback") or p.get("chase_status") in {
            "PENDING", "REMINDED", "OVERDUE_FALLBACK", "PENDING_VERIFICATION_APPROVAL"
        }:
            pending.append(f"{p['supplier_name']} (CN {p['precursor_cn_code']})")
            penalty_total += Decimal(str(p.get("fallback_penalty_eur", "0.00")))

    trace = list(state.get("agent_trace", []))
    trace.append(
        f"precursor.detect: {len(items)} BOM items inspected, {len(pending)} pending actuals (penalty €{penalty_total:.2f})"
    )
    return {
        "pending_suppliers": pending,
        "missing_precursor_penalty_eur": str(penalty_total),
        "agent_trace": trace,
    }


def evaluate_chase_node(state: CBAMState) -> dict:
    items = state.get("precursor_items", [])
    actions = list(state.get("chase_actions_taken", []))
    for p in items:
        if p.get("chase_status") in {"PENDING", "REMINDED"}:
            actions.append(
                {
                    "supplier": p["supplier_name"],
                    "cn_code": p["precursor_cn_code"],
                    "action": "QUEUE_CHASE_REMINDER_IST",
                    "status": p["chase_status"],
                    "penalty_eur": str(p.get("fallback_penalty_eur", "0.00")),
                }
            )
    trace = list(state.get("agent_trace", []))
    trace.append(f"precursor.chase_eval: queued {len(actions)} Tier-2 chase action(s)")
    return {
        "chase_actions_taken": actions,
        "agent_trace": trace,
    }


def build_precursor_subgraph():
    sg = StateGraph(CBAMState)
    sg.add_node("detect_precursors", detect_precursors_node)
    sg.add_node("evaluate_chase", evaluate_chase_node)
    sg.add_edge(START, "detect_precursors")
    sg.add_edge("detect_precursors", "evaluate_chase")
    sg.add_edge("evaluate_chase", END)
    return sg.compile()
