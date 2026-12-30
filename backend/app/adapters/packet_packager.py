from __future__ import annotations

import hashlib
import io
import json
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from backend.app.adapters.ec_excel_exporter import (
    BuyerIsolatedExportData,
    generate_ec_cbam_workbook,
)


@dataclass
class EvidenceBundleItem:
    filename: str
    doc_type: str
    sha256_hash: str
    content: bytes
    linked_entities: list[str]


def build_euro_savings_pdf(payload: BuyerIsolatedExportData) -> bytes:
    """Generate a buyer-isolated ReportLab Euro-Savings Certificate PDF.

    NEVER includes total plant volume or other buyers' names/EORIs/tonnages.
    """
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        rightMargin=18 * mm,
        leftMargin=18 * mm,
        topMargin=18 * mm,
        bottomMargin=18 * mm,
        title=f"CBAM Euro-Savings Statement — {payload.buyer_eori}",
    )

    styles = getSampleStyleSheet()
    navy = colors.HexColor("#0F2942")
    emerald = colors.HexColor("#0B5D51")
    slate = colors.HexColor("#475569")
    light_bg = colors.HexColor("#F8FAFC")

    title_style = ParagraphStyle(
        "CBAMTitle",
        parent=styles["Heading1"],
        fontSize=15.5,
        leading=19,
        textColor=navy,
        spaceAfter=3,
    )
    subtitle_style = ParagraphStyle(
        "CBAMSubtitle",
        parent=styles["Normal"],
        fontSize=9,
        leading=12,
        textColor=slate,
        spaceAfter=8,
    )
    section_style = ParagraphStyle(
        "CBAMSection",
        parent=styles["Heading2"],
        fontSize=11,
        leading=14,
        textColor=navy,
        spaceBefore=8,
        spaceAfter=4,
    )
    cell_style = ParagraphStyle(
        "CBAMCell",
        parent=styles["Normal"],
        fontSize=8.5,
        leading=11,
        textColor=colors.HexColor("#101828"),
    )
    banner_style = ParagraphStyle(
        "CBAMBanner",
        parent=styles["Normal"],
        fontSize=7.8,
        leading=10.5,
        textColor=emerald,
    )
    note_style = ParagraphStyle(
        "CBAMNote",
        parent=styles["Normal"],
        fontSize=7.5,
        textColor=slate,
        leading=10,
    )

    story = []
    story.append(Paragraph("EU CBAM Definitive Regime (2026+) — Buyer Savings Statement", title_style))
    story.append(
        Paragraph(
            f"Prepared exclusively for <b>{payload.buyer_name}</b> ({payload.buyer_eori}) &nbsp;|&nbsp; "
            f"Period: <b>{payload.reporting_period}</b> &nbsp;|&nbsp; "
            f"Origin UN/LOCODE: <b>{payload.un_locode}</b>",
            subtitle_style,
        )
    )

    # Isolation banner (wrapped Paragraph — zero overflow!)
    banner_data = [
        [
            Paragraph(
                "<b>MULTI-BUYER ISOLATION ATTESTATION:</b> This statement reflects solely the shipment(s) "
                f"declared for {payload.buyer_name} ({payload.buyer_eori}). No third-party buyer identities, "
                "unrelated EORIs, or total plant production figures are disclosed.",
                banner_style,
            )
        ]
    ]
    banner = Table(banner_data, colWidths=[174 * mm])
    banner.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#ECFDF5")),
                ("BOX", (0, 0), (-1, -1), 0.75, emerald),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
            ]
        )
    )
    story.append(banner)
    story.append(Spacer(1, 6))

    # Shipment Summary Table
    story.append(Paragraph("1. Importer Shipment &amp; Scope Summary", section_style))
    ship_rows = [
        ["Field", "Declared Value"],
        ["EU Importer", Paragraph(f"{payload.buyer_name} ({payload.buyer_country})", cell_style)],
        ["EORI Number", payload.buyer_eori],
        ["Shipping Bill Ref(s)", Paragraph(", ".join(payload.buyer_shipping_bill_nos), cell_style)],
        ["Covered Product / CN Code", Paragraph(f"{payload.cn_code} — {payload.product_name}", cell_style)],
        ["Production Route", Paragraph(f"{payload.production_route} ({payload.system_boundary_ref})", cell_style)],
        ["Shipment Net Mass", f"{payload.buyer_quantity_tonnes:.4f} t"],
        [
            "50t De Minimis Status",
            "DE_MINIMIS_EXEMPT (€0.00 Chargeable)" if payload.buyer_de_minimis_exempt else "CBAM_LIABLE",
        ],
        [
            "Indirect Electricity Scope",
            "Included (Annex I)" if payload.indirect_in_scope else "Excluded (Annex II)",
        ],
    ]
    t1 = Table(ship_rows, colWidths=[60 * mm, 114 * mm])
    t1.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), navy),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, light_bg]),
                ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#CBD5E1")),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    story.append(t1)

    # Financial Comparison Table
    story.append(Paragraph("2. Actual Verified Emissions vs. Marked-Up Default Liability", section_style))
    act_eur = Decimal("0.00") if payload.buyer_de_minimis_exempt else payload.buyer_actual_liability_eur
    def_eur = Decimal("0.00") if payload.buyer_de_minimis_exempt else payload.buyer_default_liability_eur
    sav_eur = Decimal("0.00") if payload.buyer_de_minimis_exempt else payload.buyer_savings_eur

    fin_rows = [
        ["Metric", "Actual Verified", f"Marked-Up Default (+{int(payload.default_markup_pct * 100)}%)"],
        ["Specific Embedded Emissions (tCO2e/t)", f"{payload.actual_direct_see:.4f}", f"{payload.marked_up_default_see:.4f}"],
        ["SEFA Free Allocation Deduction (tCO2e/t)", f"{payload.sefa_deduction:.4f}", f"{payload.sefa_deduction:.4f}"],
        ["Chargeable SEE (tCO2e/t)", f"{payload.chargeable_actual_see:.4f}", f"{payload.chargeable_default_see:.4f}"],
        ["EU ETS Reference Price (EUR/tCO2)", f"€{payload.ets_price_eur:,.2f}", f"€{payload.ets_price_eur:,.2f}"],
        ["Estimated CBAM Liability (EUR)", f"€{act_eur:,.2f}", f"€{def_eur:,.2f}"],
    ]
    t2 = Table(fin_rows, colWidths=[80 * mm, 47 * mm, 47 * mm])
    t2.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), navy),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                ("ALIGN", (1, 1), (-1, -1), "RIGHT"),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, light_bg]),
                ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
                ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#CBD5E1")),
                ("TOPPADDING", (0, 0), (-1, -1), 4.5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4.5),
            ]
        )
    )
    story.append(t2)
    story.append(Spacer(1, 6))

    savings_box = Table(
        [[
            "NET ESTIMATED CBAM CERTIFICATE SAVINGS (VS. DEFAULT)",
            f"€{sav_eur:,.2f}",
        ]],
        colWidths=[124 * mm, 50 * mm],
    )
    savings_box.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), emerald),
                ("TEXTCOLOR", (0, 0), (-1, -1), colors.white),
                ("FONTNAME", (0, 0), (-1, -1), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (0, 0), 9.5),
                ("FONTSIZE", (1, 0), (1, 0), 13),
                ("ALIGN", (1, 0), (1, 0), "RIGHT"),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 7),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
                ("LEFTPADDING", (0, 0), (-1, -1), 10),
                ("RIGHTPADDING", (0, 0), (-1, -1), 10),
            ]
        )
    )
    story.append(savings_box)
    story.append(Spacer(1, 8))

    # Evidence SHA-256 Lineage Table (short hash preview)
    story.append(Paragraph("3. Verifier Evidence Integrity (Immutable SHA-256 Lineage)", section_style))
    ev_rows = [["Category", "Stream", "Evidence SHA-256 (Prefix)"]]
    for act in payload.activities:
        h = act.get("evidence_sha256") or "PENDING"
        ev_rows.append([act["input_category"], act["material_code"], f"{h[:28]}..."])
    t3 = Table(ev_rows, colWidths=[45 * mm, 62 * mm, 67 * mm])
    t3.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#334155")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 7.8),
                ("FONTNAME", (2, 1), (2, -1), "Courier"),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, light_bg]),
                ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#CBD5E1")),
                ("TOPPADDING", (0, 0), (-1, -1), 3.2),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3.2),
            ]
        )
    )
    story.append(t3)
    story.append(Spacer(1, 8))

    story.append(
        Paragraph(
            "Regulatory Basis: Regulation (EU) 2023/956 (Annex II & Art. 2a 50t de minimis), "
            "Implementing Regulations (EU) 2025/2620, 2025/2621 (CBAM Factors: 0.975 in 2026, "
            "0.950 in 2027, 0.900 in 2028), and 2026/1740. All calculations performed deterministically "
            "in Python using exact Decimal arithmetic (zero LLM computation). "
            f"Generated at {datetime.now(timezone.utc).isoformat()}.",
            note_style,
        )
    )

    doc.build(story)
    return buf.getvalue()


def build_verifier_evidence_zip(
    payload: BuyerIsolatedExportData,
    evidence_items: list[EvidenceBundleItem],
    official_template_path: Optional[object] = None,
    extra_verifier_artifacts: Optional[list[tuple[str, bytes, str]]] = None,
) -> tuple[bytes, bytes, bytes]:
    """Build strictly buyer-isolated (zip_bytes, excel_bytes, pdf_bytes).

    Contains:
    - EC_CBAM_Report_<EORI>_<CN>_<PERIOD>.xlsx
    - CBAM_Euro_Savings_<EORI>_<CN>_<PERIOD>.pdf
    - evidence/<filename> for every substantiated source file
    - EVIDENCE_SHA256_MANIFEST.json
    - README_VERIFIER.txt
    """
    excel_bytes = generate_ec_cbam_workbook(payload)
    pdf_bytes = build_euro_savings_pdf(payload)

    safe_eori = payload.buyer_eori.replace("/", "_")
    excel_name = f"Summary_Communication_{safe_eori}_{payload.cn_code}_{payload.reporting_period}.xlsx"
    pdf_name = f"CBAM_Euro_Savings_{safe_eori}_{payload.cn_code}_{payload.reporting_period}.pdf"

    manifest_entries = [
        {
            "file": excel_name,
            "role": "BUYER_SAFE_SUMMARY_COMMUNICATION_XLSX",
            "classification": "BUYER_SAFE",
            "sha256": hashlib.sha256(excel_bytes).hexdigest(),
            "byte_size": len(excel_bytes),
        },
        {
            "file": pdf_name,
            "role": "BUYER_SAFE_EURO_SAVINGS_PDF",
            "classification": "BUYER_SAFE",
            "sha256": hashlib.sha256(pdf_bytes).hexdigest(),
            "byte_size": len(pdf_bytes),
        },
    ]

    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(excel_name, excel_bytes)
        zf.writestr(pdf_name, pdf_bytes)

        seen_files: set[str] = set()
        for item in evidence_items:
            if item.filename in seen_files:
                continue
            # Hard guardrail: never pack multi-buyer shipping bills CSV into any packet
            if "shipping_bills" in item.filename.lower() or item.doc_type == "SHIPPING_BILLS":
                continue
            seen_files.add(item.filename)
            arc_name = f"evidence/{item.filename}"
            zf.writestr(arc_name, item.content)
            actual_hash = hashlib.sha256(item.content).hexdigest()
            manifest_entries.append(
                {
                    "file": arc_name,
                    "role": item.doc_type,
                    "classification": "ISO_14065_VERIFIER_NDA_ONLY",
                    "sha256": actual_hash,
                    "expected_vault_sha256": item.sha256_hash,
                    "integrity_verified": actual_hash == item.sha256_hash,
                    "byte_size": len(item.content),
                    "linked_entities": item.linked_entities,
                }
            )

        for art_name, art_bytes, art_role in (extra_verifier_artifacts or []):
            zf.writestr(art_name, art_bytes)
            manifest_entries.append(
                {
                    "file": art_name,
                    "role": art_role,
                    "classification": "ISO_14065_VERIFIER_NDA_ONLY",
                    "sha256": hashlib.sha256(art_bytes).hexdigest(),
                    "byte_size": len(art_bytes),
                }
            )

        manifest = {
            "schema_version": "1.2",
            "packet_classification": "ISO_14065_VERIFIER_NDA_ONLY",
            "do_not_forward_to_eu_buyer": True,
            "buyer_safe_files": [excel_name, pdf_name],
            "combined_shipping_bills_excluded": True,
            "generated_at_utc": datetime.now(timezone.utc).isoformat(),
            "buyer_name": payload.buyer_name,
            "buyer_eori": payload.buyer_eori,
            "origin_un_locode": payload.un_locode,
            "reporting_period": payload.reporting_period,
            "cn_code": payload.cn_code,
            "buyer_shipment_tonnes": str(payload.buyer_quantity_tonnes),
            "multi_buyer_isolation": True,
            "files": manifest_entries,
        }
        zf.writestr("EVIDENCE_SHA256_MANIFEST.json", json.dumps(manifest, indent=2))

        readme = (
            f"ISO 14065 VERIFIER NDA ONLY — DO NOT EMAIL DIRECTLY TO EU BUYER\n"
            f"=================================================================\n"
            f"EU CBAM Accredited Verifier Evidence Packet\n"
            f"Importer Scoped: {payload.buyer_name} ({payload.buyer_eori})\n"
            f"Origin Installation: {payload.installation_name} (UN/LOCODE: {payload.un_locode})\n"
            f"Period: {payload.reporting_period} | CN Code: {payload.cn_code}\n"
            f"Declared Shipment Tonnage: {payload.buyer_quantity_tonnes} t\n"
            f"De Minimis Exempt: {payload.buyer_de_minimis_exempt}\n\n"
            f"DISTRIBUTION POLICY:\n"
            f"- Buyer-Safe (OK to email EU Importer): {excel_name}, {pdf_name}\n"
            f"- Verifier-NDA Only: evidence/* raw plant logs (production Excel, weighbridge,\n"
            f"  utility/NCV bills, supplier SEE sheets) for ISO 14065 accredited verification.\n"
            f"- Multi-buyer combined export_shipping_bills CSV is STRICTLY EXCLUDED.\n"
            f"All SHA-256 digests are recorded in EVIDENCE_SHA256_MANIFEST.json.\n"
        )
        zf.writestr("README_VERIFIER.txt", readme)

    return zip_buf.getvalue(), excel_bytes, pdf_bytes
