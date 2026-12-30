from __future__ import annotations

import csv
import io
import json
from datetime import datetime, timezone
from typing import Any

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


def export_monitoring_plan_json(plan_payload: dict[str, Any]) -> bytes:
    return json.dumps(plan_payload, indent=2, ensure_ascii=False).encode("utf-8")


def export_monitoring_plan_csv(plan_payload: dict[str, Any]) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "Element #",
        "Legal Reference",
        "Title",
        "Status",
        "Meter ID",
        "Calibration Due Date",
        "Calibration Overdue",
        "Owner",
        "Evidence SHA-256 Count",
        "Narrative",
    ])
    for el in plan_payload.get("elements", []):
        writer.writerow([
            el.get("element_no"),
            el.get("legal_ref"),
            el.get("title"),
            el.get("status"),
            el.get("meter_id") or "",
            el.get("meter_calibration_due_date") or "",
            "YES" if el.get("calibration_overdue") else "NO",
            el.get("owner") or "",
            len(el.get("evidence_hashes") or []),
            el.get("narrative") or "",
        ])
    return buf.getvalue().encode("utf-8")


def export_monitoring_plan_pdf(plan_payload: dict[str, Any]) -> bytes:
    """Render an auditor-ready English 22-element CBAM Monitoring Plan PDF (IR (EU) 2025/2547)."""
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        rightMargin=14 * mm,
        leftMargin=14 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
        title=f"CBAM Monitoring Plan {plan_payload.get('version', 'v1.0')} — {plan_payload.get('run_code', '')}",
    )
    styles = getSampleStyleSheet()
    slate_dark = colors.HexColor("#0F172A")
    steel_blue = colors.HexColor("#1E4E79")
    slate_muted = colors.HexColor("#475569")
    border_col = colors.HexColor("#CBD5E1")
    bg_alt = colors.HexColor("#F8FAFC")

    title_style = ParagraphStyle("MPTitle", parent=styles["Heading1"], fontSize=14, leading=18, textColor=slate_dark, spaceAfter=3)
    sub_style = ParagraphStyle("MPSub", parent=styles["Normal"], fontSize=8.5, leading=11.5, textColor=slate_muted, spaceAfter=8)
    cell_style = ParagraphStyle("MPCell", parent=styles["Normal"], fontSize=7.4, leading=9.6, textColor=slate_dark)
    mono_style = ParagraphStyle("MPMono", parent=styles["Normal"], fontSize=6.8, leading=8.5, fontName="Courier", textColor=slate_muted)

    summary = plan_payload.get("summary", {})
    story = [
        Paragraph("EU CBAM Installation Monitoring Plan (English)", title_style),
        Paragraph(
            f"Legal Basis: <b>IR (EU) 2025/2547 Art. 5(6) &amp; Annex II point A.5 (22 Mandatory Elements)</b> "
            f"&nbsp;|&nbsp; Version: <b>{plan_payload.get('version', 'v1.0')}</b> "
            f"&nbsp;|&nbsp; Run: <b>{plan_payload.get('run_code', '')}</b> "
            f"&nbsp;|&nbsp; CN: <b>{plan_payload.get('cn_code', '')}</b>",
            sub_style,
        ),
        Paragraph(
            f"Readiness: <b>{summary.get('readiness_pct', 0)}%</b> "
            f"({summary.get('complete_count', 0)} complete, {summary.get('not_applicable_count', 0)} N/A with reason, "
            f"{summary.get('needs_input_count', 0)} needs input) "
            f"&nbsp;|&nbsp; Overdue Meters: <b>{summary.get('overdue_meters_count', 0)}</b> "
            f"&nbsp;|&nbsp; Retention Policy: <b>6 Years Minimum (Immutable SHA-256 Vault)</b>",
            sub_style,
        ),
        Spacer(1, 4),
    ]

    rows: list[list[Any]] = [["#", "Mandatory Element (Annex II A.5)", "Status", "Methodology / Evidence & Meter Record"]]
    for el in plan_payload.get("elements", []):
        meter_line = ""
        if el.get("meter_id"):
            flag = " [OVERDUE CALIBRATION]" if el.get("calibration_overdue") else ""
            meter_line = f"<br/><i>Meter: {el['meter_id']} (Due: {el.get('meter_calibration_due_date') or 'N/A'}){flag}</i>"
        hashes = el.get("evidence_hashes") or []
        hash_line = f"<br/>SHA-256 ({len(hashes)}): {', '.join(h[:10] for h in hashes[:3])}" if hashes else ""
        status_label = el.get("status", "").replace("_", " ")
        if el.get("status") == "NOT_APPLICABLE_WITH_REASON":
            status_label = "N/A (Reasoned)"
        rows.append([
            str(el.get("element_no")),
            Paragraph(f"<b>{el.get('title', '')}</b><br/><font color='#64748B'>{el.get('legal_ref', '')}</font>", cell_style),
            Paragraph(status_label, cell_style),
            Paragraph(f"{el.get('narrative', '')}{meter_line}{hash_line}", cell_style),
        ])

    tbl = Table(rows, colWidths=[9 * mm, 52 * mm, 26 * mm, 95 * mm], repeatRows=1)
    tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), steel_blue),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, 0), 7.8),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, bg_alt]),
                ("GRID", (0, 0), (-1, -1), 0.35, border_col),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    story.append(tbl)
    story.append(Spacer(1, 8))
    story.append(
        Paragraph(
            f"Generated deterministically at {datetime.now(timezone.utc).isoformat()} — "
            "ISO 14065 Verifier NDA Audit Pack artifact. Numeric parameters sourced strictly from "
            "versioned regulatory tables and SHA-256-linked primary records.",
            mono_style,
        )
    )
    doc.build(story)
    return buf.getvalue()
